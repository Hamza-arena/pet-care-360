import os

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def normalize_db_url(url: str | None) -> str | None:
    if not url:
        abs_default = os.path.join(BASE_DIR, 'petcare360.db')
        return 'sqlite:///' + abs_default.replace(os.sep, '/')
    if url.startswith('postgres://'):
        url = url.replace('postgres://', 'postgresql+psycopg://', 1)
    elif url.startswith('postgresql://'):
        url = url.replace('postgresql://', 'postgresql+psycopg://', 1)
    if url.startswith('sqlite:///') and not url.startswith('sqlite:////') and not (len(url) > 11 and url[10] == ':'):
        # Resolve relative SQLite URI into an absolute path based on project BASE_DIR
        rel_path = url[len('sqlite:///'):]
        abs_path = os.path.abspath(os.path.join(BASE_DIR, rel_path))
        return 'sqlite:///' + abs_path.replace(os.sep, '/')
    return url


class BaseConfig:
    SECRET_KEY = os.environ.get('SECRET_KEY')
    SQLALCHEMY_DATABASE_URI = normalize_db_url(os.environ.get('DATABASE_URL', 'sqlite:///petcare360.db'))
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    WTF_CSRF_ENABLED = True
    ITEMS_PER_PAGE = 20

    # Rate Limiting Defaults
    RATELIMIT_STORAGE_URI = os.environ.get('RATELIMIT_STORAGE_URI', 'memory://')
    RATELIMIT_STRATEGY = 'fixed-window'
    RATELIMIT_ENABLED = os.environ.get('RATELIMIT_ENABLED', 'true').lower() in ['true', '1', 'yes']

    # Security Cookies
    SESSION_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'

    # Geocoding (Nominatim) — set a contactable User-Agent in production,
    # e.g. GEOCODER_USER_AGENT="PetCare360/1.0 (ops@yourdomain)".
    GEOCODER_USER_AGENT = os.environ.get('GEOCODER_USER_AGENT', 'PetCare360/1.0')

    # Map pipeline: shared secret for the separate 3D Map project's
    # importer. Unset = the /api/map/clinics feed stays public-safe only.
    MAP_PIPELINE_API_KEY = os.environ.get('MAP_PIPELINE_API_KEY')

    # Notification & Mail Service Defaults
    MAIL_BACKEND = os.environ.get('MAIL_BACKEND', 'console')  # 'console' or 'smtp'
    MAIL_SERVER = os.environ.get('MAIL_SERVER', 'localhost')
    MAIL_PORT = int(os.environ.get('MAIL_PORT', '587'))
    MAIL_USE_TLS = os.environ.get('MAIL_USE_TLS', 'true').lower() in ['true', '1', 'yes']
    MAIL_USERNAME = os.environ.get('MAIL_USERNAME')
    MAIL_PASSWORD = os.environ.get('MAIL_PASSWORD')
    MAIL_DEFAULT_SENDER = os.environ.get('MAIL_DEFAULT_SENDER', 'notifications@petcare360.com')

    @classmethod
    def init_app(cls, app):
        pass


class DevelopmentConfig(BaseConfig):
    DEBUG = True
    TESTING = False
    SECRET_KEY = os.environ.get('SECRET_KEY', 'dev-insecure-secret-key-change-in-prod')
    SQLALCHEMY_DATABASE_URI = normalize_db_url(os.environ.get('DATABASE_URL', 'sqlite:///petcare360.db'))


class TestingConfig(BaseConfig):
    DEBUG = False
    TESTING = True
    SECRET_KEY = 'test-secret-key-12345'
    SQLALCHEMY_DATABASE_URI = normalize_db_url(os.environ.get('TEST_DATABASE_URL', 'sqlite:///:memory:'))
    WTF_CSRF_ENABLED = False
    ITEMS_PER_PAGE = 10
    RATELIMIT_ENABLED = False
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_SECURE = False


class ProductionConfig(BaseConfig):
    DEBUG = False
    TESTING = False
    SESSION_COOKIE_SECURE = os.environ.get('SESSION_COOKIE_SECURE', 'true').lower() in ['true', '1']
    REMEMBER_COOKIE_SECURE = os.environ.get('SESSION_COOKIE_SECURE', 'true').lower() in ['true', '1']

    @classmethod
    def init_app(cls, app):
        super().init_app(app)
        secret = os.environ.get('SECRET_KEY')
        if not secret or secret.strip() == '' or 'dev' in secret.lower() or 'secret-key-change' in secret.lower():
            raise RuntimeError(
                "CRITICAL SECURITY CONFIGURATION ERROR: "
                "The SECRET_KEY environment variable MUST be explicitly set to a secure, "
                "non-default value in Production. The application will not start."
            )
        db_url = os.environ.get('DATABASE_URL')
        if not db_url:
            raise RuntimeError(
                "CRITICAL CONFIGURATION ERROR: "
                "DATABASE_URL environment variable is required in Production."
            )


config_by_name = {
    'development': DevelopmentConfig,
    'testing': TestingConfig,
    'production': ProductionConfig,
    'default': DevelopmentConfig
}

# Alias for backward compatibility
Config = DevelopmentConfig

