import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# ─── SECURITY ────────────────────────────────────────────────────────────────
# Generate a real key at: https://djecrety.ir/
SECRET_KEY = os.environ.get('SECRET_KEY', 'django-insecure-change-this-key-in-production')

DEBUG = False  # Always False in production

ALLOWED_HOSTS = [
    'localhost',
    '127.0.0.1',
    'website120.altostechnologies.in',  # your deployment domain
    '.altostechnologies.in',            # covers all subdomains
    '*',                                # remove this in strict production
]

# ─── APPS ────────────────────────────────────────────────────────────────────
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'resume_app',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'resume_collector.urls'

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

WSGI_APPLICATION = 'resume_collector.wsgi.application'

# ─── DATABASE ────────────────────────────────────────────────────────────────
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

# ─── LOCALISATION ────────────────────────────────────────────────────────────
LANGUAGE_CODE = 'en-us'
TIME_ZONE     = 'Asia/Kolkata'
USE_I18N      = True
USE_TZ        = True

# ─── STATIC & MEDIA ──────────────────────────────────────────────────────────
STATIC_URL    = '/static/'
STATIC_ROOT   = BASE_DIR / 'static_collected'   # for collectstatic
MEDIA_URL     = '/media/'
MEDIA_ROOT    = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ─── IMAP (Webmail) ───────────────────────────────────────────────────────────
IMAP_HOST     = os.environ.get('IMAP_HOST',     'mail.altostechnologies.in')
IMAP_EMAIL    = os.environ.get('IMAP_EMAIL',    'jobs@altostechnologies.in')
IMAP_PASSWORD = os.environ.get('IMAP_PASSWORD', '4)IF5+2sdq[Bl={9')
IMAP_PORT     = 993
IMAP_USE_SSL  = True

# ─── GEMINI AI (Free) ─────────────────────────────────────────────────────────
# Get key at: https://aistudio.google.com/app/apikey
GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY', 'AIzaSyAFAqTd9LAlA7sjDm08E0BxQEJLt1RGttA')

# ─── GOOGLE SHEETS ───────────────────────────────────────────────────────────
# Sheet ID from URL: docs.google.com/spreadsheets/d/SHEET_ID/edit
GOOGLE_SHEET_ID          = os.environ.get('GOOGLE_SHEET_ID', '1tBijw2cMFR2Gd43n8sl_6mSDfpA8yK2NsmSQw9ub2wA')
GOOGLE_CREDENTIALS_FILE  = BASE_DIR / 'credentials.json'
GOOGLE_TOKEN_FILE        = BASE_DIR / 'token.json'
# service_account.json must also be in project root (BASE_DIR)

# ─── MISC ────────────────────────────────────────────────────────────────────
GMAIL_POLL_INTERVAL = 60

# ─── CSRF (required for POST requests in production / behind proxy) ───────────
# Django 4.x checks Origin/Referer on every POST. Without this list, all
# AJAX POSTs from the dashboard return a 403 HTML page, causing the
# "Unexpected token '<'" JSON parse error in the browser.
CSRF_TRUSTED_ORIGINS = [
    'https://website120.altostechnologies.in',
    'http://website120.altostechnologies.in',
    'https://*.altostechnologies.in',
    'http://*.altostechnologies.in',
    'http://localhost:8000',
    'http://127.0.0.1:8000',
]