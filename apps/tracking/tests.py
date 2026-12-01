from django.test import TestCase, RequestFactory
from django.conf import settings
from django.contrib.sessions.middleware import SessionMiddleware
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse

from .middleware import VisitorMiddleware, PageVisitMiddleware
from .models import Visitor, PageVisit

class TrackingMiddlewareTests(TestCase):

    def setUp(self):
        self.factory = RequestFactory()
        # Временно переопределим исключенные пути, чтобы протестировать исключение API
        self.original_prefixes = getattr(settings, 'TRACKING_EXCLUDED_PATH_PREFIXES', [])

    def tearDown(self):
        settings.TRACKING_EXCLUDED_PATH_PREFIXES = self.original_prefixes

    def _get_request(self, path):
        request = self.factory.get(path)
        # Имитируем сессию и пользователя
        middleware = SessionMiddleware(lambda r: HttpResponse())
        middleware.process_request(request)
        request.session.save()
        request.user = AnonymousUser()
        return request

    def _apply_middleware(self, request):
        # Имитируем реальный ответ, у которого есть метод set_cookie
        visitor_mw = VisitorMiddleware(lambda r: HttpResponse("OK"))
        page_mw = PageVisitMiddleware(visitor_mw)
        return page_mw(request)

    def test_visitor_created(self):
        request = self._get_request('/some-page/')
        self._apply_middleware(request)
        self.assertTrue(hasattr(request, 'visitor'))
        self.assertIsNotNone(request.visitor)
        self.assertEqual(Visitor.objects.count(), 1)

    def test_api_path_excluded(self):
        # Устанавливаем исключенные пути
        settings.TRACKING_EXCLUDED_PATH_PREFIXES = ['/api/']
        request = self._get_request('/api/v1/products/')
        self._apply_middleware(request)
        # visitor не должен создаваться, т.к. middleware пропускает
        # Проверим, что PageVisit не записан
        self.assertEqual(PageVisit.objects.count(), 0)

    def test_static_files_excluded(self):
        settings.TRACKING_EXCLUDED_PATH_PREFIXES = ['/static/']
        request = self._get_request('/static/css/style.css')
        self._apply_middleware(request)
        self.assertEqual(PageVisit.objects.count(), 0)


class TrackingHardeningTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def _request(self, path, **meta):
        request = self.factory.get(path, **meta)
        SessionMiddleware(lambda r: HttpResponse()).process_request(request)
        request.user = AnonymousUser()
        return request

    def _run(self, request, response=None):
        visitor_mw = VisitorMiddleware(lambda r: response or HttpResponse("OK"))
        return PageVisitMiddleware(visitor_mw)(request)

    def test_bots_get_no_visitor_cookie_or_page_visit(self):
        request = self._request("/catalog/", HTTP_USER_AGENT="Mozilla/5.0 (compatible; Googlebot/2.1)")
        response = self._run(request)
        self.assertFalse(hasattr(request, "visitor"))
        self.assertEqual(Visitor.objects.count(), 0)
        self.assertEqual(PageVisit.objects.count(), 0)
        self.assertNotIn(settings.TRACKING_VISITOR_COOKIE_NAME, response.cookies)

    def test_client_errors_are_not_recorded_as_visits(self):
        request = self._request("/wp-login.php", HTTP_USER_AGENT="Mozilla/5.0")
        self._run(request, HttpResponse("missing", status=404, content_type="text/html"))
        self.assertEqual(PageVisit.objects.count(), 0)

    def test_sensitive_query_parameters_are_masked(self):
        request = self._request("/catalog/?utm_source=ads&email=a%40b.ru&token=secret", HTTP_USER_AGENT="Mozilla/5.0")
        self._run(request, HttpResponse("OK", content_type="text/html"))
        visit = PageVisit.objects.get()
        self.assertEqual(visit.utm_source, "ads")
        self.assertNotIn("a%40b.ru", visit.query_string + visit.full_path)
        self.assertNotIn("secret", visit.query_string + visit.full_path)
        self.assertIn("utm_source=ads", visit.query_string)

    def test_visitor_has_no_session_key_field(self):
        self.assertFalse(any(field.name == "session_key" for field in Visitor._meta.get_fields()))
