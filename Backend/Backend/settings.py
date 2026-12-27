from pathlib import Path
import os
import ssl
import environ
import dj_database_url
from dotenv import load_dotenv

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# Read the active .env or staging .env file
env_file = os.getenv("ENV_FILE", ".env")
env_path = os.path.join(BASE_DIR.parent, env_file)
# Deployment variables take precedence over local file defaults.
load_dotenv(env_path, override=False)

env = environ.Env(
    DEBUG=(bool, False)
)
environ.Env.read_env(env_path)

# Quick-start development settings - unsuitable for production

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = env('SECRET_KEY')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = env('DEBUG')

ALLOWED_HOSTS = env.list('ALLOWED_HOSTS', default=['127.0.0.1', 'localhost', '.onrender.com', '*'])


# Application definition

INSTALLED_APPS = [
    'daphne',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'corsheaders',
    'auctions',
    'channels',
]

LIVEBID_PGLATER = env.bool("LIVEBID_PGLATER", default=False)
if LIVEBID_PGLATER:
    INSTALLED_APPS.append("pglater.django")

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'Backend.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'Backend.wsgi.application'
ASGI_APPLICATION = 'Backend.asgi.application'


# Database
# https://docs.djangoproject.com/en/4.2/ref/settings/#databases

DATABASES = {
    "default": dj_database_url.config(
        default=os.environ.get("DATABASE_URL"),
        conn_max_age=0,  # Required for Neon / PgBouncer transaction pooling
        ssl_require=True,
    )
}

# Neon transaction pooling can switch database sessions between transactions.
db_host = DATABASES["default"].get("HOST", "")
if db_host.endswith(".neon.tech") and "-pooler." in db_host:
    DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True

REDIS_URL = os.getenv("REDIS_URL")
if REDIS_URL:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {
                "hosts": [
                    {
                        "address": REDIS_URL,
                        "health_check_interval": 30,
                        "socket_timeout": 10,  # Reduced from 30s to fail fast
                        "socket_connect_timeout": 5,
                        "retry_on_timeout": True,
                    }
                ],
                "capacity": 3000,  # Increased from 1500 for higher concurrency
                "expiry": 60,
            },
        },
    }
else:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {
                "hosts": [
                    {
                        "host": "127.0.0.1",
                        "port": 6379,
                        "socket_timeout": 5,
                        "socket_connect_timeout": 2,
                    }
                ],
                "capacity": 3000,
                "expiry": 60,
            },
        },
    }


if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django_redis.cache.RedisCache",
            "LOCATION": REDIS_URL,
            "OPTIONS": {
                "CLIENT_CLASS": "django_redis.client.DefaultClient",
            },
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        }
    }
# CORS & CSRF Configuration for Vercel (Frontend) <-> Render (Backend)
CORS_ALLOW_CREDENTIALS = True

CORS_ALLOWED_ORIGINS = env.list(
    "CORS_ALLOWED_ORIGINS",
    default=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "https://live-bid-seven.vercel.app",
        "https://live-bid-parth-django-devs-projects.vercel.app",
    ],
)

CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^https:\/\/.*\.vercel\.app$",
    r"^https:\/\/.*\.onrender\.com$",
]

CSRF_TRUSTED_ORIGINS = env.list(
    "CSRF_TRUSTED_ORIGINS",
    default=[
        "http://localhost:5173",
        "http://localhost:8000",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:8000",
        "https://*.vercel.app",
        "https://*.onrender.com",
        "https://live-bid-seven.vercel.app",
        "https://live-bid-parth-django-devs-projects.vercel.app",
    ],
)

# Cross-Site Cookie Handling (Ensures sessionid & csrftoken work across vercel.app and onrender.com)
is_production = not DEBUG or bool(os.getenv("RENDER"))
if is_production:
    SESSION_COOKIE_SAMESITE = 'None'
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SAMESITE = 'None'
    CSRF_COOKIE_SECURE = True


# Password validation
# https://docs.djangoproject.com/en/4.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {
            'min_length': 6,
        }
    },
]


# Internationalization
# https://docs.djangoproject.com/en/4.2/topics/i18n/

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'UTC'

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/4.2/howto/static-files/

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'

# Default primary key field type
# https://docs.djangoproject.com/en/4.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# Cloudinary Storage (Automatic permanent cloud media storage on Render)
CLOUDINARY_URL = env('CLOUDINARY_URL', default=os.getenv('CLOUDINARY_URL', None))
CLOUDINARY_CLOUD_NAME = env('CLOUDINARY_CLOUD_NAME', default=os.getenv('CLOUDINARY_CLOUD_NAME', None))
CLOUDINARY_API_KEY = env('CLOUDINARY_API_KEY', default=os.getenv('CLOUDINARY_API_KEY', None))
CLOUDINARY_API_SECRET = env('CLOUDINARY_API_SECRET', default=os.getenv('CLOUDINARY_API_SECRET', None))

if CLOUDINARY_URL or (CLOUDINARY_CLOUD_NAME and CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET):
    INSTALLED_APPS += [
        'cloudinary_storage',
        'cloudinary',
    ]
    if CLOUDINARY_URL:
        CLOUDINARY_STORAGE = {
            'CLOUDINARY_URL': CLOUDINARY_URL,
        }
    else:
        CLOUDINARY_STORAGE = {
            'CLOUD_NAME': CLOUDINARY_CLOUD_NAME,
            'API_KEY': CLOUDINARY_API_KEY,
            'API_SECRET': CLOUDINARY_API_SECRET,
        }
    DEFAULT_FILE_STORAGE = 'cloudinary_storage.storage.MediaCloudinaryStorage'
    STORAGES = {
        "default": {
            "BACKEND": "cloudinary_storage.storage.MediaCloudinaryStorage",
        },
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
        },
    }
else:
    DEFAULT_FILE_STORAGE = 'django.core.files.storage.FileSystemStorage'
    STORAGES = {
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
        },
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
        },
    }



# Celery configuration
is_on_render = bool(os.getenv("RENDER"))
_celery_broker = env('CELERY_BROKER_URL', default=os.getenv('REDIS_URL', 'redis://127.0.0.1:6379/0'))
_celery_backend = env('CELERY_RESULT_BACKEND', default=os.getenv('REDIS_URL', 'redis://127.0.0.1:6379/0'))

if is_on_render and os.getenv('REDIS_URL'):
    if '127.0.0.1' in _celery_broker or 'localhost' in _celery_broker:
        _celery_broker = os.getenv('REDIS_URL')
    if '127.0.0.1' in _celery_backend or 'localhost' in _celery_backend:
        _celery_backend = os.getenv('REDIS_URL')

# Fix Celery SSL requirement for Upstash (rediss://)
if _celery_broker.startswith('rediss://') and 'ssl_cert_reqs' not in _celery_broker:
    sep = '&' if '?' in _celery_broker else '?'
    _celery_broker = f"{_celery_broker}{sep}ssl_cert_reqs=CERT_REQUIRED"

if _celery_backend.startswith('rediss://') and 'ssl_cert_reqs' not in _celery_backend:
    sep = '&' if '?' in _celery_backend else '?'
    _celery_backend = f"{_celery_backend}{sep}ssl_cert_reqs=CERT_REQUIRED"

CELERY_BROKER_URL = _celery_broker
CELERY_RESULT_BACKEND = _celery_backend
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = TIME_ZONE

# SSL configuration for Celery when using rediss:// (Upstash)
if _celery_broker.startswith('rediss://'):
    CELERY_BROKER_USE_SSL = {
        'ssl_cert_reqs': ssl.CERT_REQUIRED
    }
    CELERY_REDIS_BACKEND_USE_SSL = {
        'ssl_cert_reqs': ssl.CERT_REQUIRED
    }
