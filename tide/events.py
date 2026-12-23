from datetime import datetime, timezone
from zoneinfo import ZoneInfo, available_timezones
import io, secrets, re
from urllib.parse import urlparse
from PIL import Image, ImageOps
from flask import Blueprint, request, abort, redirect, render_template, flash, send_file
from flask_login import current_user
from .models import db, Event, Branding, FormSchema, now
from .services import role, field, audit

bp = Blueprint("events", __name__)
zones = sorted(available_timezones())
transitions = {
    "draft": ["published", "canceled"],
    "published": ["closed", "canceled"],
    "closed": ["completed", "canceled"],
}


def utc(dt):
    return (
        dt.replace(tzinfo=timezone.utc)
        if dt.tzinfo is None
        else dt.astimezone(timezone.utc)
    )


@bp.app_template_filter()
def local(dt, zone, fmt="%d %b %Y · %H:%M"):
    return utc(dt).astimezone(ZoneInfo(zone)).strftime(fmt)


def owned(eid, editable=True):
    q = Event.query.filter_by(id=eid, owner=current_user.id)
    e = (q.with_for_update() if request.method == "POST" else q).first_or_404()
    if editable and e.status not in ("draft", "published"):
        abort(409, "This event is locked.")
    return e


def details(e):
    e.name = field("name")
    e.description = field("description", 6000)
    e.mode = field("mode")
    e.venue = field("venue", 500)
    e.zone = field("zone")
    if e.mode not in ("online", "physical") or e.zone not in zones:
        abort(400)
    try:
        if e.mode == "online" and (
            urlparse(e.venue).scheme != "https" or not urlparse(e.venue).hostname
        ):
            abort(400, "Enter an HTTPS venue URL.")
        zone = ZoneInfo(e.zone)
        for key in ("start", "end", "opens", "closes"):
            dt = datetime.strptime(field(key), "%Y-%m-%dT%H:%M").replace(tzinfo=zone)
            if dt.utcoffset() != dt.replace(fold=1).utcoffset():
                abort(
                    400,
                    "Choose an unambiguous local time outside a daylight saving transition.",
                )
            setattr(e, key, utc(dt))
        e.capacity = int(field("capacity", 10))
    except (ValueError, OverflowError):
        abort(400, "Check venue, dates and capacity.")
    if not (
        e.start < e.end
        and e.opens < e.closes <= e.end
        and 1 <= e.capacity <= 2147483647
    ):
        abort(
            400,
            "Check the event and registration intervals. Registration must close by the event end.",
        )
    e.certificates = "certificates" in request.form
    kind = field("kind")
    if kind == "free":
        e.price = 0
    elif kind == "paid":
        value = field("price", 12)
        if not re.fullmatch(r"[0-9]{1,9}(\.[0-9]{1,2})?", value):
            abort(400, "Use up to two decimal places.")
        rupees, _, paise = value.partition(".")
        e.price = int(rupees) * 100 + int(paise.ljust(2, "0"))
        if not e.price:
            abort(400, "Paid tickets need a positive price.")
    else:
        abort(400)


@bp.route("/events/new", methods=["GET", "POST"], defaults={"eid": None})
@bp.route("/events/<int:eid>/edit", methods=["GET", "POST"])
@role()
def edit(eid):
    e = owned(eid) if eid else None
    if request.method == "POST":
        if not e:
            e = Event(
                owner=current_user.id,
                slug=secrets.token_urlsafe(18),
                brand=Branding(),
                schemas=[FormSchema(version=1, fields=[])],
            )
            db.session.add(e)
        details(e)
        if eid:
            from .registrations import seats

            if e.capacity < seats(e):
                abort(409, "Capacity cannot fall below reserved seats.")
        db.session.flush()
        audit("Event edited" if eid else "Draft created", e.id)
        db.session.commit()
        return redirect(f"/events/{e.id}")
    return render_template("edit.html", e=e, zones=zones)


@bp.get("/events/<int:eid>")
@role()
def view(eid):
    e = owned(eid, False)
    return render_template("event.html", e=e, actions=transitions.get(e.status, []))


@bp.post("/events/<int:eid>/state")
@role()
def change(eid):
    e = owned(eid, False)
    state = field("status")
    if state not in transitions.get(e.status, []):
        abort(409, "Invalid state change.")
    if state == "completed" and utc(e.end) > now():
        abort(409, "Wait until the event ends.")
    if state == "published" and (not e.schemas or utc(e.closes) <= now()):
        abort(409, "Check your registration window and form.")
    e.status = state
    if state == "completed":
        from .certificates import enqueue

        enqueue(e)
    audit("Event " + state, e.id)
    db.session.commit()
    return redirect(f"/events/{eid}")


def image(upload):
    data = upload.read(3000001)
    if len(data) > 3000000:
        abort(400, "Maximum image size is 3 MB.")
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as im:
            if im.width * im.height > 12000000 or getattr(im, "is_animated", False):
                abort(400, "Use a static image under 12 megapixels.")
            out = ImageOps.exif_transpose(im).convert("RGBA")
            out.thumbnail((2000, 1200))
            out.info.clear()
            buf = io.BytesIO()
            out.save(buf, "PNG")
            return buf.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        abort(400, "Upload a valid PNG, JPEG or WebP image.")


@bp.route("/events/<int:eid>/brand", methods=["GET", "POST"])
@role()
def brand(eid):
    e = owned(eid)
    if request.method == "POST":
        for key in ("primary_color", "accent"):
            value = field(key)
            if not re.fullmatch("#[0-9a-fA-F]{6}", value):
                abort(400, "Invalid color.")
            setattr(e.brand, key, value)
        for key in ("banner", "logo"):
            upload = request.files.get(key)
            if upload:
                setattr(e.brand, key, image(upload))
            elif "remove_" + key in request.form:
                setattr(e.brand, key, None)
        audit("Branding updated", eid)
        db.session.commit()
        return redirect(f"/events/{eid}")
    return render_template("brand.html", e=e)


@bp.get("/media/<slug>/<kind>")
def media(slug, kind):
    e = Event.query.filter_by(slug=slug).first_or_404()
    if not (
        e.host.active and e.status in ("published", "closed", "completed")
    ) and not (current_user.is_authenticated and current_user.id == e.owner):
        abort(404)
    if kind not in ("logo", "banner") or not getattr(e.brand, kind):
        abort(404)
    return send_file(io.BytesIO(getattr(e.brand, kind)), mimetype="image/png")


@bp.get("/e/<slug>")
def public(slug):
    e = Event.query.filter_by(slug=slug).first_or_404()
    if e.status == "draft" or not e.host.active:
        abort(404)
    from .registrations import seats

    availability = e.status.capitalize()
    if e.status == "published":
        availability = (
            "Opens soon"
            if now() < utc(e.opens)
            else (
                "Window closed"
                if now() >= utc(e.closes)
                else "Full" if seats(e) >= e.capacity else "Open"
            )
        )
    return render_template(
        "public.html", e=e, availability=availability, standalone=True
    )
