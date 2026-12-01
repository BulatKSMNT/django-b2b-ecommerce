"""Isolated PostgreSQL tests; network contract tests explicitly opt into HTTP."""
import copy
import os

from django.core.exceptions import ImproperlyConfigured
from .base import *

# The Django test runner also imports this module during discovery (its name starts with
# "test"), so never mutate the dicts shared with base.py and only enforce PostgreSQL when
# these settings are actually selected.
if os.environ.get("DJANGO_SETTINGS_MODULE") == __name__ and DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":
    raise ImproperlyConfigured("Set DB_ENGINE=postgres for PostgreSQL tests.")

DATABASES = copy.deepcopy(DATABASES)
DATABASES["default"]["TEST"] = {"NAME": "test_lider_lead_management"}
SCORING_BACKEND = "local"
LOGGING = copy.deepcopy(LOGGING)
LOGGING["loggers"]["apps.analytics.services"]["level"] = "WARNING"
