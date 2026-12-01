from pathlib import Path
import os
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = os.getenv("DJANGO_ENV_FILE", ".env")
load_dotenv(BASE_DIR / ENV_FILE)
load_dotenv(BASE_DIR / ".env.scoring")

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-secret-key-change-me")
DEBUG = os.getenv("DJANGO_DEBUG", "True") == "True"

ALLOWED_HOSTS = [host.strip() for host in os.getenv("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",") if host.strip()]

INSTALLED_APPS = [
    "unfold",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "django_filters",

    "phonenumber_field",
    
    "apps.accounts",
    "apps.pages",
    "apps.catalog",
    "apps.shop",
    "apps.leads",
    "apps.tracking",
    "apps.analytics",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.rate_limits.PublicRateLimitMiddleware",
    "apps.accounts.middleware.ActiveProfileMiddleware",
    "apps.tracking.middleware.VisitorMiddleware",
    "apps.tracking.middleware.PageVisitMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",

]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.shop.context_processors.shop_counters",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DB_ENGINE = os.getenv("DB_ENGINE", "sqlite")

if DB_ENGINE == "postgres":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("POSTGRES_DB", "django_b2b"),
            "USER": os.getenv("POSTGRES_USER", "django_b2b"),
            "PASSWORD": os.getenv("POSTGRES_PASSWORD", "django_b2b_password"),
            "HOST": os.getenv("POSTGRES_HOST", "db"),
            "PORT": os.getenv("POSTGRES_PORT", "5432"),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }


AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "ru"
TIME_ZONE = "Europe/Moscow"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Independent of SLA; copied into the scheduled action when it is set.
CRM_NEXT_ACTION_REMINDER_MINUTES = 30
LEAD_SCORING_LEASE_SECONDS = 300
SCORING_BACKEND = os.getenv("SCORING_BACKEND", "local")
SCORING_API_URL = os.getenv("SCORING_API_URL", "http://scoring-api:8001")
SCORING_API_TOKEN = os.getenv("SCORING_API_TOKEN", "")
SCORING_TIMEOUT_SECONDS = float(os.getenv("SCORING_TIMEOUT_SECONDS", "5"))
SCORING_MAX_ATTEMPTS = int(os.getenv("SCORING_MAX_ATTEMPTS", "3"))
SCORING_RETRY_BASE_SECONDS = int(os.getenv("SCORING_RETRY_BASE_SECONDS", "600"))
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"scoring_console": {"class": "logging.StreamHandler"}},
    "loggers": {"apps.analytics.services": {"handlers": ["scoring_console"], "level": "INFO", "propagate": False}},
}

AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.UsernameOrEmailBackend"]
REGISTRATION_TERMS_VERSION = "2026-11-05"
PUBLIC_REQUEST_LIMITS = {"lead": 10, "login": 10, "signup": 5, "password_reset": 5}
TRUST_PROXY_CLIENT_IP = False
TRACKING_RETENTION_DAYS = int(os.getenv("TRACKING_RETENTION_DAYS", "180"))

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "accounts:dashboard"
LOGOUT_REDIRECT_URL = "pages:home"

TRACKING_VISITOR_COOKIE_NAME = "visitor_id"
TRACKING_VISITOR_COOKIE_AGE = 60 * 60 * 24 * 365

TRACKING_EXCLUDED_PATH_PREFIXES = [
    "/crm/",
    "/admin/",
    "/api/",
    "/static/",
    "/media/",
    "/favicon.ico",
    "/robots.txt",
    "/.well-known/",
    "/health/",
]

# Настройки темы оформления админки (Django Unfold)
UNFOLD = {
    "SITE_TITLE": "LIDER Admin",
    "SITE_HEADER": "LIDER",
    "SITE_URL": "/",
    "COLORS": {
        "primary": {
            "50": "#f4fffa",
            "100": "#8df5de",
            "200": "#70d8c2",
            "300": "#008471",
            "400": "#00725d",
            "500": "#006b58",
            "600": "#006859",
            "700": "#005142",
            "800": "#005045",
            "900": "#002019",
        },
    },
    "SIDEBAR": {
        "show_search": True,
        "show_all_applications": True,
        "navigation":[
            {
                "title": "Аналитика",
                "separator": True,
                "items":[
                    {
                        "title": "Аналитический дашборд",
                        "icon": "analytics",
                        "link": "/admin/analytics/dashboard/",
                    },
                ],
            },
        ],
    },
}

REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    # Session auth only: DRF's default BasicAuthentication would allow password brute force
    # against /api/ and bypass CSRF.
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": os.getenv("API_THROTTLE_ANON", "120/min"),
        "user": os.getenv("API_THROTTLE_USER", "600/min"),
    },
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Django B2B E-commerce API",
    "DESCRIPTION": "REST API for B2B product catalog, leads, analytics and lead scoring.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "ENUM_NAME_OVERRIDES": {
        "LeadPriorityEnum": "apps.analytics.models.LeadScore.Priority",
        "SLADeadlineStateEnum": "apps.leads.api.sla_serializers.SLA_STATES",
        "NextActionReminderStateEnum": "apps.leads.api.sla_serializers.NEXT_ACTION_STATES",
        "LeadStatusEnum": "apps.leads.models.Lead.Status",
        "LeadClosingStatusEnum": ["completed", "canceled"],
    },
}
