"""Personal accounts. All private queries derive owner scope from the session."""
from functools import wraps
from hashlib import sha256
import secrets
from time import time

from flask import (
    Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for,
)
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from .auth import current_admin, get_login_limiter
from .extensions import db
from .forms import OwnerLoginForm, OwnerRegisterForm, PetForm, PreferenceForm
from .models import Favorite, OwnerSession, PetOwner, PetProfile, Place, Species
from .services.places import public_places


owners_bp = Blueprint("owners", __name__, url_prefix="/account")


def _digest(token):
    return sha256(token.encode()).hexdigest()


def revoke_owner_session():
    token = session.pop("owner_token", None)
    if token:
        OwnerSession.query.filter_by(digest=_digest(token)).delete()
    g.owner = None


def current_owner():
    if "owner" not in g:
        token = session.get("owner_token")
        login = db.session.get(OwnerSession, _digest(token)) if token else None
        if login and login.expires_at > time() and login.owner and login.owner.is_active:
            g.owner = login.owner
        else:
            if token:
                revoke_owner_session()
                db.session.commit()
            g.owner = None
    return g.owner


@owners_bp.app_context_processor
def owner_context():
    return {"current_owner": current_owner()}


@owners_bp.after_app_request
def private_pages(response):
    if request.blueprint == "owners" or (request.blueprint == "public" and session.get("owner_token")):
        response.cache_control.no_store = True
    return response


def owner_required(view):
    @wraps(view)
    def protected(*args, **kwargs):
        if current_admin():
            return redirect(url_for("admin.places"))
        if not current_owner():
            return redirect(url_for("owners.login"))
        return view(*args, **kwargs)

    return protected


def _start_session(owner, place_id):
    now = int(time())
    token = secrets.token_urlsafe(32)
    OwnerSession.query.filter(OwnerSession.expires_at <= now).delete()
    db.session.add(OwnerSession(
        digest=_digest(token), owner=owner,
        expires_at=now + current_app.config.get("OWNER_SESSION_SECONDS", 43200),
    ))
    db.session.commit()
    session.clear()
    session["owner_token"] = token
    if place_id:
        return redirect(url_for("public.place_detail", place_id=place_id))
    return redirect(url_for("owners.dashboard"))


def _access(register):
    if current_admin():
        return redirect(url_for("admin.places"))
    if current_owner():
        return redirect(url_for("owners.dashboard"))
    form = OwnerRegisterForm() if register else OwnerLoginForm()
    place_id = request.args.get("place", type=int)
    if place_id is not None and not 0 < place_id < 2**31:
        place_id = None
    status = 200
    if form.validate_on_submit():
        limiter = get_login_limiter()
        key = f"owner:{request.endpoint}:{request.remote_addr}"
        username = form.username.data.lower()
        if not limiter.allowed(key):
            flash("Too many attempts. Please try again later.", "error")
            status = 429
        elif register:
            limiter.record_failure(key)  # Bound account creation attempts, including successful ones.
            owner = PetOwner(username=username, password_hash=generate_password_hash(form.password.data))
            try:
                db.session.add(owner)
                db.session.flush()
            except IntegrityError:
                db.session.rollback()
                form.username.errors.append("This username is unavailable.")
            else:
                return _start_session(owner, place_id)
        else:
            owner = PetOwner.query.filter_by(username=username).first()
            if owner and owner.is_active and check_password_hash(owner.password_hash, form.password.data):
                limiter.reset(key)
                return _start_session(owner, place_id)
            limiter.record_failure(key)
            flash("Invalid username or password.", "error")
    return render_template("owners/access.html", form=form, register=register, place_id=place_id), status


@owners_bp.route("/register", methods=["GET", "POST"])
def register():
    return _access(True)


@owners_bp.route("/login", methods=["GET", "POST"])
def login():
    return _access(False)


@owners_bp.post("/logout")
@owner_required
def logout():
    revoke_owner_session()
    db.session.commit()
    session.clear()
    return redirect(url_for("public.find_care"))


@owners_bp.get("")
@owner_required
def dashboard():
    pets = PetProfile.query.filter_by(owner_id=g.owner.id).order_by(PetProfile.name, PetProfile.id).all()
    saved = public_places(require_pin=False).join(Favorite, Place.id == Favorite.place_id).filter(
        Favorite.owner_id == g.owner.id
    ).order_by(Place.name, Place.id).all()
    unavailable = Favorite.query.filter_by(owner_id=g.owner.id).count() - len(saved)
    animals = {animal.label.casefold(): animal.key for animal in Species.query}
    return render_template(
        "owners/dashboard.html", pets=pets, saved=saved, unavailable=unavailable,
        animals=animals, form=PreferenceForm(obj=g.owner),
    )


@owners_bp.post("/preferences")
@owner_required
def preferences():
    form = PreferenceForm()
    if not form.validate_on_submit():
        abort(400)
    g.owner.radius_km = form.radius_km.data
    g.owner.list_view = form.list_view.data
    db.session.commit()
    flash("Map preferences saved.", "success")
    return redirect(url_for("owners.dashboard", _anchor="preferences"))


def _owned_pet(pet_id):
    return PetProfile.query.filter_by(id=pet_id, owner_id=g.owner.id).first_or_404()


@owners_bp.route("/pets/new", methods=["GET", "POST"])
@owners_bp.route("/pets/<int:pet_id>/edit", methods=["GET", "POST"])
@owner_required
def pet(pet_id=None):
    profile = _owned_pet(pet_id) if pet_id is not None else PetProfile(owner_id=g.owner.id)
    form = PetForm(obj=profile)
    if form.validate_on_submit():
        profile.name = form.name.data.strip()
        profile.animal = form.animal.data.strip()
        profile.breed = (form.breed.data or "").strip() or None
        db.session.add(profile)
        db.session.commit()
        return redirect(url_for("owners.dashboard", _anchor="pets"))
    return render_template("owners/pet.html", form=form, pet=profile, animals=Species.query.order_by(Species.label).all())


@owners_bp.post("/pets/<int:pet_id>/delete")
@owner_required
def delete_pet(pet_id):
    db.session.delete(_owned_pet(pet_id))
    db.session.commit()
    return redirect(url_for("owners.dashboard", _anchor="pets"))


@owners_bp.post("/favorites/<int:place_id>")
@owner_required
def favorite(place_id):
    action = request.form.get("action")
    key = (g.owner.id, place_id)
    if action == "save":
        public_places(require_pin=False).filter(Place.id == place_id).first_or_404()
        if not db.session.get(Favorite, key):
            db.session.add(Favorite(owner_id=g.owner.id, place_id=place_id))
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                if not db.session.get(Favorite, key):
                    raise
    elif action == "remove":
        Favorite.query.filter_by(owner_id=g.owner.id, place_id=place_id).delete()
        db.session.commit()
    else:
        abort(400)
    if request.form.get("return_to") == "dashboard":
        return redirect(url_for("owners.dashboard", _anchor="saved"))
    return redirect(url_for("public.place_detail", place_id=place_id))


@owners_bp.post("/favorites/clear-unavailable")
@owner_required
def clear_unavailable():
    visible = public_places(require_pin=False).with_entities(Place.id)
    Favorite.query.filter(
        Favorite.owner_id == g.owner.id, ~Favorite.place_id.in_(visible)
    ).delete(synchronize_session=False)
    db.session.commit()
    return redirect(url_for("owners.dashboard", _anchor="saved"))
