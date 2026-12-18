"""Owner requests and administrator review. Publication is a separate action."""
from io import BytesIO

from flask import (
    Blueprint, abort, current_app, flash, g, redirect, render_template, request, send_file, url_for,
)
from flask_wtf import FlaskForm
from flask_wtf.file import FileField, FileRequired
from sqlalchemy.exc import IntegrityError
from wtforms import TextAreaField
from wtforms.validators import DataRequired, Length

from .auth import admin_required, current_admin, get_login_limiter
from .extensions import db
from .forms import PlaceForm
from .models import (
    BranchManager, BranchStaff, BusinessOwner, PetOwner, Place, ReviewEvent, ReviewRequest,
    Service, Species, Suspension,
)
from .owners import owner_required
from .services.places import public_places
from .services.availability import invalidate
from .services.reviews import (
    can_edit, conflicting_reviewer, decide, duplicate_location, eligible_claim, event,
    managed_by, pending_key, proposal, snapshot,
)


provider_bp = Blueprint("providers", __name__)
MAX_EVIDENCE = 2 * 1024 * 1024


class ClaimForm(FlaskForm):
    note = TextAreaField("Reason and relationship to the branch", validators=[DataRequired(), Length(max=1000)])
    proof = FileField("Private evidence", validators=[FileRequired()])


class ProposalForm(PlaceForm, ClaimForm):
    business_id = is_active = is_public = None


@provider_bp.before_app_request
def limit_upload():
    # Run before Flask-WTF parses multipart forms.
    if request.blueprint == "providers" and request.method == "POST":
        request.max_content_length = MAX_EVIDENCE + 128 * 1024


@provider_bp.after_request
def private_response(response):
    response.cache_control.no_store = True
    return response


@provider_bp.errorhandler(409)
@provider_bp.errorhandler(413)
def submission_error(error):
    db.session.rollback()
    message = "Upload a document up to 2 MB." if error.code == 413 else error.description
    return render_template("providers/problem.html", message=message), error.code


def _commit():
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        abort(409, "This request conflicts with a record that already exists.")


def _proof(form):
    content = form.proof.data.read(MAX_EVIDENCE + 1)
    if len(content) > MAX_EVIDENCE or not content.startswith((b"%PDF-", b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")):
        form.proof.errors.append("Upload a PDF, JPEG or PNG up to 2 MB.")
        return None
    return content


def _reason():
    reason = request.form.get("reason", "").strip()
    if not reason or len(reason) > 1000:
        abort(400, "Provide a reason of up to 1,000 characters.")
    return reason


@provider_bp.get("/business")
@owner_required
def dashboard():
    uid = g.owner.id
    managers = {row.place_id for row in BranchManager.query.filter_by(owner_id=uid)}
    staff = {row.place_id for row in BranchStaff.query.filter_by(owner_id=uid)}
    branches = Place.query.filter(Place.id.in_(managers | staff)).order_by(Place.name).all()
    requests = ReviewRequest.query.filter_by(owner_id=uid).order_by(ReviewRequest.id.desc()).all()
    return render_template(
        "providers/dashboard.html", branches=branches, managers=managers, submissions=requests,
        businesses=BusinessOwner.query.filter_by(owner_id=uid).all(),
        suspended={row.place_id for row in Suspension.query.filter(Suspension.place_id.in_(managers | staff))},
        resubmitted={r.previous_id for r in requests},
    )


@provider_bp.route("/business/register", methods=["GET", "POST"], defaults={"kind": "register"})
@provider_bp.route("/business/<int:business_id>/branches/new", methods=["GET", "POST"], defaults={"kind": "branch"})
@provider_bp.route("/business/places/<int:place_id>/claim", methods=["GET", "POST"], defaults={"kind": "claim"})
@provider_bp.route("/business/places/<int:place_id>/edit", methods=["GET", "POST"], defaults={"kind": "edit"})
@provider_bp.route("/business/requests/<int:previous_id>/revise", methods=["GET", "POST"], defaults={"kind": "revise"})
@owner_required
def submit(kind, place_id=None, business_id=None, previous_id=None):
    uid = g.owner.id
    previous = None
    if previous_id is not None:
        previous = ReviewRequest.query.filter_by(id=previous_id, owner_id=uid, status="changes").first_or_404()
        if ReviewRequest.query.filter_by(previous_id=previous.id).first():
            abort(409, "This correction has already been resubmitted.")
        kind, place_id, business_id = previous.kind, previous.place_id, previous.business_id
    place = None
    if kind == "branch":
        BusinessOwner.query.filter_by(business_id=business_id, owner_id=uid).first_or_404()
    if kind in ("claim", "edit"):
        if kind == "claim" and not eligible_claim(place_id):
            abort(404)
        if kind == "edit" and not can_edit(place_id, uid):
            abort(404)
        place = db.get_or_404(Place, place_id)
        if db.session.get(Suspension, place.id):
            abort(403)
        business_id = place.business.id if place.business else None

    values = previous.proposal.copy() if previous else snapshot(place) if place else {}
    if previous:
        values["note"] = previous.note
    form = ClaimForm(data=values) if kind == "claim" else ProposalForm(data=values)
    if kind != "claim":
        form.set_type_choices()
    if form.validate_on_submit():
        limiter = current_app.extensions["provider_upload_limiter"]
        key = f"provider-upload:{uid}"
        if not limiter.allowed(key):
            abort(429)
        limiter.record_failure(key)
        proof = _proof(form)
        data = {} if kind == "claim" else proposal(form)
        if kind == "register":
            data["business_name"] = (form.business_name.data or "").strip() or data["name"]
        if data and duplicate_location(data, place_id):
            form.name.errors.append("A matching listing exists. Check the map and claim it instead.")
        if proof and not form.errors:
            item = ReviewRequest(
                kind=kind, owner_id=uid, place_id=place_id, business_id=business_id,
                previous_id=previous_id, note=form.note.data.strip(), evidence=proof,
                original=snapshot(place) if place else None, proposal=data,
                pending_key=pending_key(kind, place_id, data),
            )
            db.session.add(item)
            try:
                db.session.flush()
            except IntegrityError:
                db.session.rollback()
                abort(409, "A request for this location is already pending.")
            event("resubmitted" if previous else "submitted", kind, item=item, owner=g.owner)
            _commit()
            flash("Submitted for review. Public information is unchanged.", "success")
            return redirect(url_for("providers.dashboard"))
    template = "providers/claim.html" if kind == "claim" else "admin/place_form.html"
    return render_template(template, form=form, place=place, provider=kind, previous=previous)


@provider_bp.route("/business/places/<int:place_id>/staff", methods=["GET", "POST"])
@owner_required
def team(place_id):
    if not managed_by(place_id, g.owner.id):
        abort(404)
    place = db.get_or_404(Place, place_id)
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add":
            if db.session.get(Suspension, place_id):
                abort(403)
            name = request.form.get("username", "").strip().lower()
            staff = PetOwner.query.filter_by(username=name, is_active=True).first()
            if not staff or staff.id == g.owner.id:
                abort(400, "Choose a different, active account.")
            db.session.add(BranchStaff(place_id=place_id, owner_id=staff.id))
        elif action == "remove":
            entry = BranchStaff.query.filter_by(place_id=place_id, owner_id=request.form.get("user", type=int)).first_or_404()
            staff = entry.owner
            db.session.delete(entry)
        else:
            abort(400)
        event("staff_" + action, f"Account #{staff.id}", place=place, owner=g.owner)
        _commit()
        return redirect(url_for("providers.team", place_id=place_id))
    return render_template("providers/team.html", place=place, rows=BranchStaff.query.filter_by(place_id=place_id).all())


@provider_bp.post("/places/<int:place_id>/report")
def report(place_id):
    place = public_places(require_pin=False).filter(Place.id == place_id).first_or_404()
    reason = _reason()
    limiter = get_login_limiter()
    key = "report:" + str(request.remote_addr)
    if not limiter.allowed(key):
        abort(429)
    limiter.record_failure(key)
    item = ReviewRequest(kind="report", place_id=place.id, note=reason, proposal={})
    db.session.add(item)
    db.session.flush()
    event("reported", "Public correction report", item=item)
    _commit()
    flash("Thank you. Your report was sent for review.", "success")
    return redirect(url_for("public.place_detail", place_id=place.id))


@provider_bp.get("/admin/reviews")
@admin_required
def queue():
    page = request.args.get("page", 1, type=int)
    history = request.args.get("status") == "history"
    criterion = ReviewRequest.status != "pending" if history else ReviewRequest.status == "pending"
    rows = ReviewRequest.query.filter(criterion).order_by(ReviewRequest.id.desc()).paginate(page=page, per_page=30)
    return render_template("providers/queue.html", rows=rows, history=history)


@provider_bp.post("/admin/reviews/<int:item_id>/evidence")
@admin_required
def evidence(item_id):
    item = db.get_or_404(ReviewRequest, item_id)
    admin = current_admin()
    if conflicting_reviewer(admin, item):
        abort(403)
    if not item.evidence:
        abort(404)
    content = item.evidence
    event("evidence_access", "Private evidence downloaded", item=item, admin=admin)
    _commit()
    suffix = "pdf" if content.startswith(b"%PDF-") else "png" if content.startswith(b"\x89PNG") else "jpg"
    response = send_file(BytesIO(content), mimetype="application/octet-stream", as_attachment=True,
                         download_name=f"request-{item_id}.{suffix}")
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@provider_bp.route("/admin/reviews/<int:item_id>", methods=["GET", "POST"])
@admin_required
def review(item_id):
    item = db.get_or_404(ReviewRequest, item_id)
    admin = current_admin()
    if conflicting_reviewer(admin, item):
        abort(403)
    if request.method == "POST":
        decision = request.form.get("decision")
        if decision == "approved" and request.form.get("attest") != "yes":
            abort(400, "Confirm evidence review and absence of a personal interest.")
        decide(item, decision, _reason(), admin)
        _commit()
        flash("Decision recorded.", "success")
        return redirect(url_for("providers.review", item_id=item.id))
    place = db.session.get(Place, item.place_id) if item.place_id else None
    labels = {str(s.id): s.label for s in Service.query}
    animals = {str(a.id): a.label for a in Species.query}
    return render_template(
        "providers/review.html", item=item, place=place, labels=labels, animals=animals,
        events=ReviewEvent.query.filter_by(request_id=item.id).order_by(ReviewEvent.id).all(),
    )


@provider_bp.route("/admin/places/<int:place_id>/publication", methods=["GET", "POST"])
@admin_required
def publication(place_id):
    admin = current_admin()
    branch_query = Place.query.filter_by(id=place_id)
    if request.method == "POST":
        branch_query = branch_query.with_for_update()
    place = branch_query.first_or_404()
    if conflicting_reviewer(admin, place=place):
        abort(403)
    suspension = db.session.get(Suspension, place.id)
    if request.method == "POST":
        reason = _reason()
        action = request.form.get("action")
        if action == "suspend" and not suspension:
            db.session.add(Suspension(place_id=place.id))
        elif action == "restore" and suspension:
            db.session.delete(suspension)
        elif action == "publish" and not suspension and place.is_active and not place.is_public:
            if place.latitude is None or place.longitude is None or not place.place_type.is_active or (
                place.place_type.category and not place.place_type.category.is_active
            ):
                abort(409, "An active category and a complete location are required.")
            place.is_public = True
        elif action == "unpublish" and place.is_public:
            place.is_public = False
        else:
            abort(409)
        if action in ("suspend", "unpublish"):
            invalidate(place.id)
        event(action, reason, place=place, admin=admin)
        _commit()
        return redirect(url_for("providers.publication", place_id=place_id))
    return render_template(
        "providers/publication.html", place=place, suspended=suspension,
        events=ReviewEvent.query.filter_by(place_id=place.id).order_by(ReviewEvent.id.desc()).all(),
    )
