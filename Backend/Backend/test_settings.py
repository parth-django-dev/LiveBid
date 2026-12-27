"""Isolated services for manage.py test, including the local load fixture."""
import os

os.environ.update(
    ENV_FILE="__no_test_env__",
    SECRET_KEY="local-tests-only",
    DATABASE_URL="sqlite:///:memory:",
    REDIS_URL="",
    CELERY_BROKER_URL="memory://",
    CELERY_RESULT_BACKEND="cache+memory://",
)
from .settings import *  # noqa: E402,F403

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
INSTALLED_APPS = [app for app in INSTALLED_APPS if app != "daphne"]

# Give the threaded live server separate SQLite connections per request.
from tempfile import TemporaryDirectory
_test_dir = TemporaryDirectory()
DATABASES["default"]["TEST"] = {"NAME": str(Path(_test_dir.name) / "test.sqlite3")}
WHITENOISE_AUTOREFRESH = True
