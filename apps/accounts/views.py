from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.utils.http import url_has_allowed_host_and_scheme
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.views.decorators.cache import never_cache

from apps.tracking.models import UserEvent
from apps.tracking.services import record_event

from .forms import ProfileForm, UserRegistrationForm
from .models import Profile
from .order_history import order_counts, profile_leads
from .services import get_available_profiles, make_profile_default, set_active_profile


def _get_safe_next_url(request, fallback_url: str) -> str:
    next_url = request.POST.get("next") or request.GET.get("next")
    if next_url and url_has_allowed_host_and_scheme(
        url=next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return fallback_url


def signup(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")

    form = UserRegistrationForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
        except IntegrityError:
            form.add_error(None, "Логин или email уже занят. Проверьте данные.")
            return render(request, "accounts/signup.html", {"form": form})
        login(request, user)

        record_event(
            request,
            UserEvent.EventType.SIGNUP,
            metadata={"user_id": user.id},
        )

        messages.success(request, "Регистрация прошла успешно.")
        return redirect("accounts:dashboard")

    return render(request, "accounts/signup.html", {"form": form})


@never_cache
@login_required
def dashboard(request):
    context = {
        "profile_count": request.user.profiles.filter(is_active=True).count(),
        "order_counts": order_counts(profile_leads(request)),
        "breadcrumbs":[
            {"title": "Главная", "url": reverse("pages:home")},
            {"title": "Личный кабинет", "url": None},
        ],
    }
    return render(request, "accounts/dashboard.html", context)


@never_cache
@login_required
def profile_list(request):
    profiles = get_available_profiles(request.user).annotate(order_count=Count("leads"))
    return render(
        request,
        "accounts/profile_list.html",
        {
            "profiles": profiles,
            "order_counts": order_counts(profile_leads(request)),
            "breadcrumbs":[
                {"title": "Главная", "url": reverse("pages:home")},
                {"title": "Личный кабинет", "url": reverse("accounts:dashboard")},
                {"title": "Профили", "url": None},
            ],
        },
    )


@login_required
def profile_create(request):
    form = ProfileForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        profile = form.save(commit=False)
        profile.user = request.user
        profile.is_active = True

        has_profiles = request.user.profiles.filter(is_active=True).exists()
        if not has_profiles:
            profile.is_default = True

        profile.save()
        set_active_profile(request, profile)

        messages.success(request, "Профиль создан.")
        return redirect("accounts:profile_list")

    return render(
        request,
        "accounts/profile_form.html",
        {
            "form": form,
            "page_title": "Создать профиль",
            "submit_text": "Создать",
            "breadcrumbs":[
                {"title": "Главная", "url": reverse("pages:home")},
                {"title": "Личный кабинет", "url": reverse("accounts:dashboard")},
                {"title": "Профили", "url": reverse("accounts:profile_list")},
                {"title": "Создать профиль", "url": None},
            ],
        },
    )


@login_required
def profile_update(request, pk):
    profile = get_object_or_404(Profile, pk=pk, user=request.user)

    form = ProfileForm(request.POST or None, instance=profile)

    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Профиль обновлён.")
        return redirect("accounts:profile_list")

    return render(
        request,
        "accounts/profile_form.html",
        {
            "form": form,
            "profile": profile,
            "page_title": "Редактировать профиль",
            "submit_text": "Сохранить",
            "breadcrumbs":[
                {"title": "Главная", "url": reverse("pages:home")},
                {"title": "Личный кабинет", "url": reverse("accounts:dashboard")},
                {"title": "Профили", "url": reverse("accounts:profile_list")},
                {"title": str(profile), "url": None},
            ],
        },
    )


@require_POST
@login_required
def profile_switch(request, pk):
    profile = get_object_or_404(Profile, pk=pk, user=request.user, is_active=True)
    set_active_profile(request, profile)
    messages.success(request, f"Активный профиль: {profile.name}")
    # Используем безопасный редирект
    next_url = _get_safe_next_url(request, reverse("accounts:profile_list"))
    return redirect(next_url)


@require_POST
@login_required
def profile_make_default(request, pk):
    profile = get_object_or_404(Profile, pk=pk, user=request.user, is_active=True)
    make_profile_default(profile)
    messages.success(request, f"Профиль «{profile.name}» назначен основным.")

    next_url = _get_safe_next_url(request, reverse("accounts:profile_list"))
    return redirect(next_url)
