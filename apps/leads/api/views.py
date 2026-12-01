from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Prefetch
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.analytics.api.serializers import LeadScoreSerializer, ScoringOperationErrorSerializer
from apps.analytics.services import ScoringBusy, ScoringUnavailable, score_lead_by_id
from apps.leads.api.serializers import (
    LeadContactCreateSerializer,
    LeadCreateResponseSerializer,
    LeadDetailSerializer,
    LeadListSerializer,
)
from apps.leads.models import Lead, LeadItem
from apps.leads.submissions import SubmissionConflict, submit_lead
from apps.leads.access import visible_leads
from .management_views import IsEmployee, LeadManagementMixin
from apps.tracking.services import resolve_visitor


@extend_schema_view(
    list=extend_schema(summary="List leads", parameters=[
        OpenApiParameter("status", str, enum=Lead.Status.values),
        OpenApiParameter("source", str, enum=Lead.Source.values),
        OpenApiParameter("assignee_id", int, description="ID пользователя, ответственного за заявку"),
    ]),
    retrieve=extend_schema(summary="Retrieve lead details"),
)
class LeadViewSet(LeadManagementMixin, viewsets.ReadOnlyModelViewSet):
    """
    Employee API for leads plus public contact lead creation endpoint.

    Regular list/detail endpoints are protected because leads contain personal data.
    """

    permission_classes = [IsEmployee]
    lookup_value_regex = r"\d+"

    filter_backends = [
        filters.SearchFilter,
        filters.OrderingFilter,
    ]

    search_fields = [
        "fullname",
        "email",
        "phone_number",
        "comment",
    ]

    ordering_fields = [
        "created_at",
        "updated_at",
        "source",
        "status",
    ]

    ordering = [
        "-created_at",
    ]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Lead.objects.none()
        item_prefetch = Prefetch(
            "items",
            queryset=LeadItem.objects.select_related(
                "product",
                "product__category",
            ).order_by("id"),
        )

        queryset = (
            Lead.objects.select_related(
                "profile",
                "visitor",
                "processed_by",
                "score",
                "scoring_state",
                "assignee",
            )
            .prefetch_related(item_prefetch, "cycles")
            .order_by("-created_at")
        )
        queryset = visible_leads(self.request.user, queryset)
        for field in ("status", "source", "assignee_id"):
            value = self.request.query_params.get(field)
            if value:
                if field == "assignee_id":
                    if not value.isdigit() or int(value) > 2**63 - 1:
                        raise ValidationError({field: "Ожидается идентификатор сотрудника."})
                    value = int(value)
                queryset = queryset.filter(**{field: value})
        return queryset

    def get_serializer_class(self):
        if self.action == "list":
            return LeadListSerializer

        if self.action == "contact":
            return LeadContactCreateSerializer

        return LeadDetailSerializer

    @extend_schema(
        summary="Create contact lead",
        request=LeadContactCreateSerializer,
        parameters=[OpenApiParameter("Idempotency-Key", str, location=OpenApiParameter.HEADER,
                                     description="Optional UUID; same key and payload replay the original lead.")],
        responses={201: LeadCreateResponseSerializer, 200: LeadCreateResponseSerializer, 409: ScoringOperationErrorSerializer},
    )
    @action(
        detail=False,
        methods=["post"],
        url_path="contact",
        permission_classes=[AllowAny],
        # PublicRateLimitMiddleware shares a DB-backed quota with HTML intake.
        throttle_classes=[],
    )
    def contact(self, request):
        """
        Public endpoint for creating a contact lead via REST API.

        This reuses the existing LeadForm and create_contact_lead service.
        """
        data = request.data.copy()
        token = request.headers.get("Idempotency-Key")
        if token:
            if data.get("submission_id") and str(data["submission_id"]).lower() != token.lower():
                raise ValidationError({"submission_id": "Ключ в заголовке и форме должен совпадать."})
            data["submission_id"] = token
        serializer = self.get_serializer(data=data)
        serializer.is_valid(raise_exception=True)

        form = serializer.validated_data["_form"]
        # /api/ is excluded from tracking middleware; pick up the visitor cookie explicitly so the
        # lead keeps its behavioural history (and the same score basis as the HTML form).
        resolve_visitor(request)
        try:
            lead, created = submit_lead(request, form, Lead.Source.CONTACT)
        except SubmissionConflict as exc:
            return Response({"code": "submission_conflict", "detail": str(exc)}, status=409)

        response_serializer = LeadCreateResponseSerializer(
            lead,
            context=self.get_serializer_context(),
        )

        return Response(
            response_serializer.data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @extend_schema(
        summary="Get current lead score",
        responses={200: LeadScoreSerializer},
    )
    @action(
        detail=True,
        methods=["get"],
        url_path="score",
        permission_classes=[IsEmployee],
    )
    def score(self, request, pk=None):
        """
        Return existing lead score.

        Does not recalculate the score.
        Use POST /api/v1/leads/{id}/score/recalculate/ for recalculation.
        """
        lead = self.get_object()

        try:
            score_obj = lead.score
        except ObjectDoesNotExist:
            return Response(
                {
                    "detail": "Score has not been calculated yet.",
                    "lead_id": lead.id,
                    "hint": "Use POST /api/v1/leads/{id}/score/recalculate/.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = LeadScoreSerializer(
            score_obj,
            context=self.get_serializer_context(),
        )

        return Response(serializer.data)

    @extend_schema(
        summary="Recalculate lead score",
        request=None,
        responses={200: LeadScoreSerializer, 409: ScoringOperationErrorSerializer, 503: ScoringOperationErrorSerializer},
    )
    @action(
        detail=True,
        methods=["post"],
        url_path="score/recalculate",
        permission_classes=[IsEmployee],
    )
    def recalculate_score(self, request, pk=None):
        """
        Recalculate rule-based lead score using analytics service.
        """
        lead = self.get_object()
        try:
            score_obj = score_lead_by_id(lead.id)
        except ScoringBusy:
            return Response({"code": "scoring_conflict", "detail": "Расчёт заменён другим запросом. Обновите карточку."}, status=409)
        except ScoringUnavailable:
            return Response({"code": "scoring_unavailable", "detail": "Оценка временно недоступна. Обработка заявки доступна."}, status=503)

        if score_obj is None:
            return Response(
                {"detail": "Lead not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = LeadScoreSerializer(
            score_obj,
            context=self.get_serializer_context(),
        )

        return Response(serializer.data)
