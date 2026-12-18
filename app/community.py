"""Approximate-area notices with private, account-scoped contact."""
from io import BytesIO
from time import time
from uuid import uuid4

import click
from flask import (
    Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request, url_for,
)
from flask.cli import with_appcontext
from PIL import Image, ImageOps
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from .auth import admin_required, current_admin
from .extensions import db
from .models import NoticeAlert, NoticeFlag, NoticeMessage, NoticeSubscription, PetNotice, PetOwner
from .owners import current_owner, owner_required
from .services.discovery import AREAS


community_bp = Blueprint("community", __name__, url_prefix="/lost-found")
KINDS = ("Lost", "Found")
ANIMALS = ("Cat", "Dog", "Bird", "Rabbit", "Other")
COLORS = ("Black", "White", "Brown", "Ginger", "Grey", "Mixed", "Other")
REASONS = ("Personal information", "Unsafe photo", "Scam or spam", "Other abuse")
LIFETIME = 30 * 86400


@community_bp.before_app_request
def guard_board():
    if request.blueprint == "community":
        if not current_app.config.get("LOST_FOUND_ENABLED"):
            abort(404)
        request.max_content_length = 2200000 if request.endpoint == "community.create" else 16384


@community_bp.after_request
def prevent_caching(response):
    response.cache_control.no_store = True
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def choice(name, allowed):
    value = request.form.get(name)
    if value not in allowed:
        abort(400)
    return value


def save(message):
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        abort(409)
    flash(message, "success")
    return redirect(url_for("community.board"))


def active():
    return PetNotice.query.filter(PetNotice.expires_at > int(time()), PetNotice.state != "closed",
                                  PetNotice.owner_id.in_(db.session.query(PetOwner.id).filter(PetOwner.is_active)))


def locked(notice_id):
    return active().filter(PetNotice.id == notice_id).with_for_update().first_or_404()


@community_bp.get("")
def board():
    owner = current_owner()
    admin = current_admin()
    area = request.args.get("area", "")
    if area and area not in AREAS:
        abort(400)
    query = active()
    if area:
        query = query.filter(PetNotice.area == area)
    subscriptions, alerts, threads, flags = set(), set(), {}, {}
    view = request.args.get("view", "review" if admin else "public")
    if view == "review" and admin:
        query = query.filter(PetNotice.state.in_(("pending", "flagged")))
    elif view == "mine" and owner:
        query = query.filter(PetNotice.owner_id == owner.id)
    elif view == "public":
        query = query.filter(PetNotice.state == "open")
    elif view in ("alerts", "inbox") and owner:
        query = query.filter(PetNotice.state == "open")
        if view == "alerts":
            query = query.filter(PetNotice.id.in_(db.session.query(NoticeAlert.notice_id)
                                                 .filter(NoticeAlert.owner_id == owner.id)))
        else:
            query = query.filter(PetNotice.id.in_(db.session.query(NoticeMessage.notice_id).filter(
                or_(NoticeMessage.recipient_id == owner.id, NoticeMessage.sender_id == owner.id))))
    else:
        abort(404)
    page = query.order_by(PetNotice.expires_at.desc(), PetNotice.id).paginate(per_page=12)
    ids = [item.id for item in page.items]
    if admin:
        for flag in NoticeFlag.query.filter(NoticeFlag.notice_id.in_(ids)):
            flags.setdefault(flag.notice_id, []).append(flag.reason)
    if owner:
        subscriptions = {sub.area for sub in NoticeSubscription.query.filter_by(owner_id=owner.id)}
        alerts = {alert.notice_id for alert in NoticeAlert.query.filter(
            NoticeAlert.owner_id == owner.id, NoticeAlert.notice_id.in_(ids))}
        messages = NoticeMessage.query.filter(NoticeMessage.notice_id.in_(ids), or_(
            NoticeMessage.recipient_id == owner.id, NoticeMessage.sender_id == owner.id))
        for message in messages.order_by(NoticeMessage.id):
            peer = message.sender_id if message.recipient_id == owner.id else message.recipient_id
            threads.setdefault(message.notice_id, {}).setdefault(peer, []).append(message)
    photos = {row.id for row in db.session.query(PetNotice.id).filter(
        PetNotice.id.in_(ids), PetNotice.photo.isnot(None))}
    return render_template("public/community.html", page=page, view=view, selected=area, photos=photos,
                           areas=AREAS, kinds=KINDS, animals=ANIMALS, colors=COLORS, reasons=REASONS,
                           subscriptions=subscriptions, alerts=alerts, threads=threads, flags=flags)


def clean_photo():
    upload = request.files.get("photo")
    if not upload or not upload.filename:
        return None
    if request.form.get("consent") != "yes":
        abort(400, "Confirm photo permission.")
    content = upload.read(2000001)
    if len(content) > 2000000:
        abort(413)
    try:
        with Image.open(BytesIO(content), formats=("JPEG", "PNG")) as source:
            if source.width * source.height > 8000000 or getattr(source, "is_animated", False):
                abort(400)
            # Flatten transparency before encoding so hidden pixels stay invisible.
            oriented = ImageOps.exif_transpose(source).convert("RGBA")
            image = Image.new("RGB", oriented.size, "white")
            image.paste(oriented, mask=oriented.getchannel("A"))
            image.thumbnail((720, 720))
            output = BytesIO()
            image.save(output, "JPEG", quality=82)
            return output.getvalue()
    except (Image.DecompressionBombError, OSError, SyntaxError, ValueError):
        abort(400, "Use a valid JPEG or PNG photo.")


@community_bp.post("/new")
@owner_required
def create():
    if active().filter(PetNotice.owner_id == g.owner.id).count() >= 5:
        abort(429)
    if PetNotice.query.filter(PetNotice.owner_id == g.owner.id,
                              PetNotice.expires_at > int(time()) + LIFETIME - 86400).count() >= 10:
        abort(429)
    db.session.add(PetNotice(
        id=uuid4().hex, owner_id=g.owner.id, kind=choice("kind", KINDS), animal=choice("animal", ANIMALS),
        color=choice("color", COLORS), area=choice("area", AREAS), photo=clean_photo(),
        state="pending", expires_at=int(time()) + LIFETIME,
    ))
    return save("Sent for review. Track your post in My notices.")


@community_bp.get("/<notice_id>/photo")
def photo(notice_id):
    item = active().filter(PetNotice.id == notice_id).first_or_404()
    owner = current_owner()
    if item.state != "open" and not (current_admin() or owner and owner.id == item.owner_id):
        abort(404)
    if not item.photo:
        abort(404)
    return Response(item.photo, mimetype="image/jpeg")


def close(item):
    item.state = "closed"
    item.photo = None
    for model in (NoticeMessage, NoticeAlert):
        model.query.filter_by(notice_id=item.id).delete()


@community_bp.post("/<notice_id>/manage")
@owner_required
def manage(notice_id):
    item = locked(notice_id)
    if item.owner_id != g.owner.id:
        abort(404)
    if choice("action", ("resolve", "remove-photo")) == "remove-photo":
        item.photo = None
        return save("Photo removed.")
    close(item)
    return save("Notice resolved. Photo, alerts and messages removed.")


@community_bp.post("/<notice_id>/review")
@admin_required
def review(notice_id):
    item = locked(notice_id)
    if choice("action", ("close", "approve")) == "close":
        close(item)
        return save("Notice closed.")
    if item.state not in ("pending", "flagged"):
        abort(409)
    if item.state == "pending":
        for sub in NoticeSubscription.query.filter_by(area=item.area):
            if sub.owner_id != item.owner_id:
                db.session.add(NoticeAlert(notice_id=item.id, owner_id=sub.owner_id))
    item.state = "open"
    return save("Notice approved.")


@community_bp.post("/<notice_id>/flag")
@owner_required
def flag(notice_id):
    item = locked(notice_id)
    if item.state != "open" or item.owner_id == g.owner.id:
        abort(404)
    db.session.add(NoticeFlag(notice_id=item.id, owner_id=g.owner.id, reason=choice("reason", REASONS)))
    item.state = "flagged"
    return save("Notice hidden for moderator review.")


@community_bp.post("/<notice_id>/message")
@owner_required
def message(notice_id):
    item = locked(notice_id)
    if item.state != "open":
        abort(404)
    recipient = item.owner_id
    if recipient == g.owner.id:
        # Reply only to the author of a message received on this notice.
        reply = NoticeMessage.query.filter_by(notice_id=item.id, recipient_id=g.owner.id,
                                              id=request.form.get("reply", type=int)).first_or_404()
        recipient = reply.sender_id
    body = request.form.get("body", "").strip()
    if not 1 <= len(body) <= 400 or "\x00" in body:
        abort(400)
    if NoticeMessage.query.filter_by(notice_id=item.id, sender_id=g.owner.id).count() >= 20:
        abort(429)
    db.session.add(NoticeMessage(notice_id=item.id, sender_id=g.owner.id, recipient_id=recipient, body=body))
    return save("Private message sent. Check Inbox for replies.")


@community_bp.post("/alerts")
@owner_required
def subscribe():
    area = choice("area", AREAS)
    if choice("action", ("subscribe", "unsubscribe")) == "subscribe":
        db.session.add(NoticeSubscription(area=area, owner_id=g.owner.id))
        return save("Local alerts enabled for " + area + ".")
    NoticeSubscription.query.filter_by(area=area, owner_id=g.owner.id).delete()
    matches = db.session.query(PetNotice.id).filter(PetNotice.area == area)
    NoticeAlert.query.filter(NoticeAlert.owner_id == g.owner.id, NoticeAlert.notice_id.in_(matches)).delete(
        synchronize_session=False)
    return save("Area alerts removed.")


@click.command("purge-notices")
@with_appcontext
def purge_notices():
    """Delete expired Lost & Found data, including private messages and photos."""
    cutoff = int(time())
    expired = db.session.query(PetNotice.id).filter(PetNotice.expires_at <= cutoff)
    for model in (NoticeMessage, NoticeAlert, NoticeFlag):
        model.query.filter(model.notice_id.in_(expired)).delete(synchronize_session=False)
    count = PetNotice.query.filter(PetNotice.expires_at <= cutoff).delete()
    db.session.commit()
    click.echo(f"Deleted {count} expired notices.")
