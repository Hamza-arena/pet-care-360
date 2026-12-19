import datetime as _dt
import os

if not hasattr(_dt, 'UTC'):
    _dt.UTC = _dt.timezone.utc

try:
    from datetime import UTC, datetime
except ImportError:
    from datetime import datetime, timezone
    UTC = timezone.utc

from flask import Flask, jsonify, render_template
from werkzeug.middleware.proxy_fix import ProxyFix

from app import models  # noqa: F401
from app.commands import register_commands
from app.config import config_by_name
from app.extensions import csrf, db, limiter, login_manager, migrate


def create_app(config_name=None):
    if config_name is None:
        config_name = os.environ.get('FLASK_ENV', 'default')

    if isinstance(config_name, str):
        config_class = config_by_name.get(config_name, config_by_name['default'])
    else:
        config_class = config_name

    app = Flask(__name__)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
    app.config.from_object(config_class)

    # Dynamic overrides from environment variables (unless in testing mode)
    if not app.config.get('TESTING'):
        env_db = os.environ.get('DATABASE_URL')
        if env_db:
            from app.config import normalize_db_url
            app.config['SQLALCHEMY_DATABASE_URI'] = normalize_db_url(env_db)

    env_cookie_sec = os.environ.get('SESSION_COOKIE_SECURE')
    if env_cookie_sec is not None:
        is_sec = env_cookie_sec.lower() in ['true', '1', 'yes']
        app.config['SESSION_COOKIE_SECURE'] = is_sec
        app.config['REMEMBER_COOKIE_SECURE'] = is_sec

    env_ratelimit = os.environ.get('RATELIMIT_ENABLED')
    if env_ratelimit is not None:
        app.config['RATELIMIT_ENABLED'] = env_ratelimit.lower() in ['true', '1', 'yes']

    # Initialize configuration hooks
    if hasattr(config_class, 'init_app'):
        config_class.init_app(app)

    # Optional PostgreSQL schema isolation (e.g. DB_SCHEMA=petcare360 when sharing a Postgres instance)
    db_schema = (os.environ.get('DB_SCHEMA') or '').strip()
    if db_schema:
        import re
        if not re.match(r'^[A-Za-z_][A-Za-z0-9_]*$', db_schema):
            raise RuntimeError(f'Invalid DB_SCHEMA name: {db_schema}')
        db_uri = app.config.get('SQLALCHEMY_DATABASE_URI') or ''
        if db_uri.startswith('postgresql'):
            eng_opts = dict(app.config.get('SQLALCHEMY_ENGINE_OPTIONS') or {})
            c_args = dict(eng_opts.get('connect_args') or {})
            c_args['options'] = f'-csearch_path={db_schema},public'
            eng_opts['connect_args'] = c_args
            app.config['SQLALCHEMY_ENGINE_OPTIONS'] = eng_opts

    # Initialize extensions
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)

    if db_schema:
        with app.app_context():
            if db.engine.dialect.name == 'postgresql':
                with db.engine.begin() as conn:
                    conn.execute(db.text(f'CREATE SCHEMA IF NOT EXISTS "{db_schema}"'))

    # Register custom CLI commands
    register_commands(app)

    from app.utils.display import doctor_display_name
    from app.utils.staff import weekday_name
    app.jinja_env.filters['weekday_name'] = weekday_name
    app.jinja_env.filters['doctor_name'] = doctor_display_name

    # User loader required by Flask-Login
    @login_manager.user_loader
    def load_user(user_id):
        from app.models.auth import User
        try:
            user = db.session.get(User, int(user_id))
            if not user or not user.is_active or user.is_deleted:
                return None
            return user
        except (ValueError, TypeError):
            return None

    # Register Blueprints
    from app.routes.admin import admin_bp
    from app.routes.appointments import appointments_bp
    from app.routes.auth import auth_bp
    from app.routes.dashboard import dashboard_bp
    from app.routes.finance import finance_bp
    from app.routes.laboratory import laboratory_bp
    from app.routes.lookup import lookup_bp
    from app.routes.medical import medical_bp
    from app.routes.owners import owners_bp
    from app.routes.patients import patients_bp
    from app.routes.pets import pets_bp
    from app.routes.pharmacy import pharmacy_bp
    from app.routes.reports import reports_bp
    from app.routes.saas import saas_bp
    from app.routes.vaccination import vaccination_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(owners_bp)
    app.register_blueprint(patients_bp)
    app.register_blueprint(pets_bp)
    app.register_blueprint(appointments_bp)
    app.register_blueprint(medical_bp)
    app.register_blueprint(pharmacy_bp)
    app.register_blueprint(laboratory_bp)
    app.register_blueprint(lookup_bp)
    app.register_blueprint(finance_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(vaccination_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(saas_bp)

    # Global Template Context Processor
    @app.context_processor
    def inject_global_data():
        from flask_login import current_user

        from app.models import Appointment, Invoice, Medicine, Owner, Pet
        from app.utils.tenant import get_current_clinic

        deleted_total = 0
        if current_user.is_authenticated and current_user.has_role('Admin'):
            try:
                deleted_total = (
                    Pet.query_deleted().count() +
                    Owner.query_deleted().count() +
                    Appointment.query_deleted().count() +
                    Medicine.query_deleted().count() +
                    Invoice.query_deleted().count()
                )
            except Exception:  # noqa: BLE001
                deleted_total = 0

        clinic = get_current_clinic()
        return {
            'now': datetime.now(UTC),
            'recycle_bin_count': deleted_total,
            'current_clinic': clinic,
            'clinic_name': (clinic.name if clinic and getattr(clinic, 'name', None) else 'PetCare360'),
            'currency': (clinic.currency if clinic and getattr(clinic, 'currency', None) else 'PKR'),
        }

    # Sentry error monitoring integration (if DSN provided in environment)
    sentry_dsn = os.environ.get('SENTRY_DSN')
    if sentry_dsn:
        try:
            import sentry_sdk
            from sentry_sdk.integrations.flask import FlaskIntegration
            sentry_sdk.init(
                dsn=sentry_dsn,
                integrations=[FlaskIntegration()],
                traces_sample_rate=0.2,
            )
        except ImportError:
            pass

    # First-Run Setup Guard: If database has no active users, direct visitors to setup
    @app.before_request
    def check_first_run_setup():
        if app.config.get('TESTING'):
            return None
        from flask import redirect, request, url_for
        endpoint = request.endpoint or ''
        public_endpoints = (
            'auth.setup',
            'health_check',
            'dashboard.index',
            'dashboard.contact_submit',
            'saas.pricing',
            'saas.privacy',
            'saas.terms',
        )
        if endpoint in public_endpoints or endpoint.startswith('static') or '/auth/demo-login' in request.path:
            return None
        try:
            from app.models.auth import User
            if not db.session.query(User.id).filter(User.deleted_at.is_(None)).first():
                return redirect(url_for('auth.setup'))
        except Exception:
            return None
        return None

    # Tenant Subscription Access Guard (Phase 7 SaaS)
    @app.before_request
    def check_tenant_subscription():
        from flask import flash, jsonify, redirect, request, url_for
        from flask_login import current_user

        from app.utils.tenant import get_current_clinic

        if not current_user.is_authenticated:
            return None

        endpoint = request.endpoint or ''
        if endpoint.startswith(('auth.', 'saas.', 'static')) or endpoint == 'health_check':
            return None

        if current_user.has_role('SuperAdmin'):
            return None

        clinic = get_current_clinic()
        if clinic and not clinic.is_subscription_active():
            is_json = request.is_json or 'application/json' in request.headers.get('Accept', '')
            if is_json:
                return jsonify({
                    'error': 'Subscription Expired',
                    'message': 'Your clinic subscription has expired or is suspended.',
                    'status': clinic.subscription_status,
                }), 402
            flash('Your clinic subscription or trial has expired. Please upgrade or renew your plan to continue.', 'warning')
            return redirect(url_for('saas.subscription_status'))

    @app.before_request
    def enforce_must_change_password():
        from flask import flash, redirect, request, url_for
        from flask_login import current_user

        if not current_user.is_authenticated:
            return None
        if not getattr(current_user, 'must_change_password', False):
            return None
        endpoint = request.endpoint or ''
        if endpoint in ('auth.change_password', 'auth.logout', 'health_check') or endpoint.startswith('static'):
            return None
        flash('Please change your temporary password before continuing.', 'warning')
        return redirect(url_for('auth.change_password'))

        return None

    # Public Health Endpoint for load balancers and orchestrators
    @app.route('/healthz')
    def health_check():
        """Comprehensive health check endpoint probing database connectivity."""
        try:
            db.session.execute(db.text('SELECT 1'))
            return jsonify({
                'status': 'healthy',
                'database': 'connected',
                'timestamp': datetime.now(UTC).isoformat(),
            }), 200
        except Exception as e:  # noqa: BLE001
            return jsonify({
                'status': 'unhealthy',
                'database': 'error',
                'error': str(e),
                'timestamp': datetime.now(UTC).isoformat(),
            }), 503

    # Template Currency Filter
    @app.template_filter('currency')
    def currency_filter(val):
        if val is None:
            val = 0.0
        from app.utils.tenant import get_current_clinic
        clinic = get_current_clinic()
        curr = clinic.currency if clinic and getattr(clinic, 'currency', None) else 'PKR'
        return f"{curr} {float(val):,.2f}"

    # Custom Error Handlers
    @app.errorhandler(429)
    def ratelimit_exceeded(e):
        return render_template('errors/429.html', error=e), 429

    @app.errorhandler(403)
    def forbidden(e):
        return render_template('errors/403.html'), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template('errors/404.html'), 404

    # Cache headers: anonymous public discovery/marketing pages are
    # briefly cacheable; everything authenticated or app-internal is
    # no-store. Static assets keep their default caching.
    _PUBLIC_CACHEABLE_ENDPOINTS = {
        'dashboard.index',
        'dashboard.find_a_clinic',
        'dashboard.clinic_profile',
        'saas.for_clinics',
        'saas.pricing',
        'saas.terms',
        'saas.privacy',
    }

    @app.after_request
    def add_cache_headers(response):
        from flask import request
        from flask_login import current_user

        endpoint = request.endpoint or ''
        if endpoint.startswith('static'):
            return response
        if (
            endpoint in _PUBLIC_CACHEABLE_ENDPOINTS
            and request.method == 'GET'
            and response.status_code == 200
            and not current_user.is_authenticated
        ):
            response.headers['Cache-Control'] = 'public, max-age=300'
        else:
            response.headers['Cache-Control'] = 'no-store, private'
        return response

    @app.errorhandler(500)
    def internal_error(e):
        db.session.rollback()
        return render_template('errors/500.html'), 500

    return app
