"""Settings. Everything that differs between machines comes from the environment (.env.example)."""
import os
import tempfile
from pathlib import Path

import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path):
    """Tiny .env reader for local runs; real environment variables always win."""
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split(" #")[0].strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip())


_load_dotenv(BASE_DIR / ".env")


def env(name, default=""):
    return os.environ.get(name, default)


def env_bool(name, default="0"):
    return env(name, default).lower() in ("1", "true", "yes", "on")


DEBUG = env_bool("DEBUG")
SECRET_KEY = env("SECRET_KEY") or ("dev-only-key" if DEBUG else "")
if not SECRET_KEY:
    raise RuntimeError("SECRET_KEY must be set when DEBUG is off")

ALLOWED_HOSTS = [h for h in env("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h]
RENDER_HOST = env("RENDER_EXTERNAL_HOSTNAME")
if RENDER_HOST:
    ALLOWED_HOSTS.append(RENDER_HOST)
CSRF_TRUSTED_ORIGINS = [f"https://{h.lstrip('.')}" for h in ALLOWED_HOSTS if h not in ("*", "localhost", "127.0.0.1")]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rescue",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

DATABASES = {
    # "or", not a default: hosts and CI often set the variable to an empty string
    "default": dj_database_url.parse(env("DATABASE_URL").strip() or f"sqlite:///{BASE_DIR / 'db.sqlite3'}", conn_max_age=60, conn_health_checks=True)
}
if DATABASES["default"]["ENGINE"].endswith("sqlite3"):
    # IMMEDIATE takes the write lock up front, so "count then insert" in the rate limiter is atomic.
    DATABASES["default"]["OPTIONS"] = {
        "transaction_mode": "IMMEDIATE",
        "timeout": 30,
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
    }
    # Tests use a real file: in-memory SQLite cannot run the simultaneous-messages test.
    DATABASES["default"]["TEST"] = {"NAME": str(Path(tempfile.gettempdir()) / f"ndr-rescue-test-{os.getpid()}.sqlite3")}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_TZ = True
USE_I18N = False

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
WHITENOISE_USE_FINDERS = DEBUG

LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/console/"
LOGOUT_REDIRECT_URL = "/"

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
    SECURE_CONTENT_TYPE_NOSNIFF = True

# --- TMS ---
TMS_BASE_URL = env("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net").rstrip("/")
TMS_API_KEY = env("TMS_API_KEY")
TMS_AUTO_TENANT = env_bool("TMS_AUTO_TENANT", "1")
TMS_RATE_PER_MINUTE = 30
TMS_BACKGROUND_RATE = 18  # background jobs may only use this many, so a customer never waits behind the poller

EVAL_HOOKS_ENABLED = env_bool("EVAL_HOOKS_ENABLED")
SITE_URL = env("SITE_URL") or (f"https://{RENDER_HOST}" if RENDER_HOST else "")  # for the TMS webhook

# --- LLM fallback ---
GROQ_API_KEY = env("GROQ_API_KEY")  # free plan; used first when both keys are set
GROQ_MODEL = env("GROQ_MODEL", "openai/gpt-oss-120b")
VOICE_STT = env_bool("VOICE_STT", "1")  # voice calls: Whisper on Groq turns speech into text; needs GROQ_API_KEY
GROQ_STT_MODELS = env("GROQ_STT_MODELS", "whisper-large-v3,whisper-large-v3-turbo").split(",")
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY")
LLM_MODEL = env("LLM_MODEL", "claude-opus-5-6")
# USD per million tokens (input, output). Unknown models are costed at the Opus rate.
LLM_PRICES = {
    "claude-opus-5-6": (4.00, 20.00),
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "openai/gpt-oss-120b": (0, 0),  # Groq's free plan; put the real price here after moving to a paid one
}

# --- Worker ---
REMINDER_AFTER_MINUTES = int(env("REMINDER_AFTER_MINUTES", "45"))
HANDOFF_AFTER_MINUTES = int(env("HANDOFF_AFTER_MINUTES", "45"))
CONTACT_HOURS = tuple(int(h) for h in env("CONTACT_HOURS", "8-21").split("-"))
POLL_SECONDS = int(env("POLL_SECONDS", "120"))
IDLE_SECONDS = int(env("IDLE_SECONDS", "600"))  # how long the worker rests when nothing is going on
MAX_FAILURE_AGE_HOURS = int(env("MAX_FAILURE_AGE_HOURS", "12"))
KEEP_AWAKE = env_bool("KEEP_AWAKE", "1")
MAX_NEW_CONVERSATIONS_PER_TICK = int(env("MAX_NEW_CONVERSATIONS_PER_TICK", "10"))
SEED_DEMO = env_bool("SEED_DEMO")
SEED_DEMO_CONVERSATIONS = 120

# --- Cost model ---
WHATSAPP_INR_PER_MESSAGE = float(env("WHATSAPP_INR_PER_MESSAGE", "0.145"))
USD_INR = float(env("USD_INR", "90"))
RTO_COST_INR = tuple(int(n) for n in env("RTO_COST_INR", "150-200").split("-"))  # what one return costs the brand, from the brief

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"()": "rescue.agent.masking.MaskingFormatter", "format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain"}
    },
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
}
