from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent
# Local development dashboard only. Never expose this development server to the internet.
SECRET_KEY = "local-development-only-not-for-public-hosting"
DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
ROOT_URLCONF = "urls"
INSTALLED_APPS = ["webapp"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "django.middleware.common.CommonMiddleware"]
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates",
              "DIRS": [BASE_DIR / "webapp" / "templates"], "APP_DIRS": True}]
