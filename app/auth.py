from datetime import datetime, timezone
from functools import wraps

from urllib.parse import urlparse

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from flask_wtf import FlaskForm
from flask_wtf.csrf import CSRFError
from wtforms import PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired, Length

from .extensions import db
from .models import AdminUser
from .security import LoginRateLimiter


auth_bp = Blueprint("auth", __name__, url_prefix="/admin")


class LoginForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired(), Length(max=80)])
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Sign in")


def get_login_limiter():
    limiter = current_app.extensions.get("map_login_limiter")
    if limiter is None:
        limiter = LoginRateLimiter(
            current_app.config["LOGIN_MAX_FAILURES"],
            current_app.config["LOGIN_WINDOW_SECONDS"],
        )
        current_app.extensions["map_login_limiter"] = limiter
    return limiter


def current_admin():
    admin_id = session.get("admin_user_id")
    if not admin_id:
        return None
    admin = db.session.get(AdminUser, admin_id)
    if not admin or not admin.is_active:
        session.pop("admin_user_id", None)
        return None
    return admin


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_admin() is None:
            return redirect(url_for("auth.login", next=request.full_path))
        return view(*args, **kwargs)

    return wrapped


def safe_next_url(value):
    if not value:
        return None
    parsed = urlparse(value)
    if parsed.scheme or parsed.netloc or not value.startswith("/"):
        return None
    return value


@auth_bp.app_context_processor
def inject_current_admin():
    return {"current_admin": current_admin()}


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_admin() is not None:
        return redirect(url_for("admin.places"))

    form = LoginForm()
    key = request.remote_addr or "unknown"
    limiter = get_login_limiter()
    if form.validate_on_submit():
        if not limiter.allowed(key):
            flash("Too many failed attempts. Please try again later.", "error")
            return render_template("auth/login.html", form=form), 429

        admin = AdminUser.query.filter_by(username=form.username.data.strip()).first()
        if admin and admin.is_active and admin.check_password(form.password.data):
            from .owners import revoke_owner_session

            limiter.reset(key)
            revoke_owner_session()
            session.clear()
            session["admin_user_id"] = admin.id
            admin.last_login_at = datetime.now(timezone.utc)
            db.session.commit()
            return redirect(safe_next_url(request.args.get("next")) or url_for("admin.places"))

        limiter.record_failure(key)
        flash("Invalid username or password.", "error")

    return render_template("auth/login.html", form=form)


@auth_bp.post("/logout")
@admin_required
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("auth.login"))


@auth_bp.app_errorhandler(CSRFError)
def csrf_error(error):
    if request.endpoint == "api.interpret_search":
        return {"error": {"code": "csrf", "message": "Reload the map and try again."}}, 400
    if request.blueprint == "community":
        return "This form expired. Reload Lost & Found and try again.", 400
    if request.endpoint == "analytics.events":
        return "", 400
    flash("This page expired, please try again.", "error")
    if request.blueprint == "owners":
        target = url_for("owners.dashboard")
    elif request.endpoint == "auth.logout":
        target = url_for("admin.places")
    elif request.referrer and request.referrer.startswith(request.host_url):
        target = request.referrer
    elif current_admin() is not None:
        target = url_for("admin.places")
    else:
        target = url_for("auth.login")
    return redirect(target)
