import json
from flask import Blueprint, request, abort, redirect, render_template, flash
from .models import FormSchema, db
from .services import role, audit
from .events import owned

from datetime import timedelta
from decimal import Decimal, InvalidOperation
from flask import session, current_app
from itsdangerous import BadSignature
from . import limiter
from .services import email, field
from .models import Event, Registration, PaymentAttempt, Notification, now
from .events import utc
from .tickets import confirm, sign, link

bp = Blueprint("registrations", __name__)


def validate(raw):
    if len(raw) > 60000:
        abort(400)
    try:
        items = json.loads(raw)
    except (ValueError, RecursionError):
        abort(400, "Invalid form data.")
    if type(items) != list or len(items) > 40:
        abort(400, "Use at most 40 custom fields.")
    labels = {"name", "email"}

    def clean(value):
        if type(value) != str or not 0 < len(value.strip()) <= 100 or "\0" in value:
            abort(400, "Labels and choices require 1–100 characters.")
        try:
            value.encode()
        except UnicodeError:
            abort(400)
        return value.strip()

    for item in items:
        if (
            type(item) != dict
            or set(item) != {"label", "type", "required", "options"}
            or type(item["required"]) != bool
            or item["type"] not in ("short", "long", "number", "dropdown", "checkbox")
        ):
            abort(400, "Invalid field definition.")
        item["label"] = clean(item["label"])
        key = item["label"].casefold()
        if key in labels:
            abort(400, "Use unique field labels.")
        labels.add(key)
        options = item["options"]
        if type(options) != list or len(options) > 30:
            abort(400)
        if item["type"] in ("dropdown", "checkbox"):
            item["options"] = [clean(x) for x in options]
            if not options or len(set(x.casefold() for x in item["options"])) != len(
                options
            ):
                abort(400, "Add distinct choices.")
        elif options:
            abort(400)
    return items


@bp.route("/events/<int:eid>/form", methods=["GET", "POST"])
@role()
def builder(eid):
    e = owned(eid)
    if request.method == "POST":
        version = e.schemas[0].version
        if request.form.get("version") != str(version):
            abort(409, "Form has changed. Reload it first.")
        db.session.add(
            FormSchema(
                event=e.id,
                version=version + 1,
                fields=validate(request.form.get("fields", "")),
            )
        )
        audit("Form version " + str(version + 1), eid)
        db.session.commit()
        flash("New form version saved.")
        return redirect(request.path)
    return render_template("form.html", e=e)


def locked(**filters):
    if db.engine.dialect.name == "sqlite":
        Event.query.filter_by(**filters).update(
            {Event.id: Event.id}, synchronize_session=False
        )
    return (
        Event.query.filter_by(**filters)
        .populate_existing()
        .with_for_update()
        .first_or_404()
    )


def expire(e):
    moment = now()
    for r in Registration.query.filter(
        Registration.event == e.id,
        Registration.status == "pending",
        Registration.expires <= moment,
    ):
        r.status = "expired"
        for a in r.attempts:
            if a.status in ("created", "pending", "authorized"):
                a.status = "expired"
    db.session.flush()


def seats(e):
    return Registration.query.filter(
        Registration.event == e.id,
        db.or_(
            Registration.status == "confirmed",
            db.and_(Registration.status == "pending", Registration.expires > now()),
        ),
    ).count()


def available(e):
    if (
        e.status != "published"
        or not e.host.active
        or not utc(e.opens) <= now() < utc(e.closes)
    ):
        abort(409, "Registration is closed.")


def validate_guest(e):
    schema = e.schemas[0]
    if request.form.get("version") != str(schema.id):
        abort(409, "Form changed. Reload the event page.")
    allowed = {"name", "email", "privacy", "version", "csrf_token"}
    if request.form.get("privacy") != "yes":
        abort(400, "Review the privacy notice.")
    answers = {}
    for i, f in enumerate(schema.fields):
        key = f"q{i}"
        allowed.add(key)
        values = [x.strip() for x in request.form.getlist(key) if x.strip()]
        kind = f["type"]
        if (
            (not values and f["required"])
            or (kind != "checkbox" and len(values) > 1)
            or len(set(values)) != len(values)
        ):
            abort(400, "Check " + f["label"])
        for value in values:
            if "\0" in value or len(value) > (2500 if kind == "long" else 200):
                abort(400, "Invalid answer length.")
            if kind in ("checkbox", "dropdown") and value not in f["options"]:
                abort(400, "Invalid choice.")
            if kind == "number":
                try:
                    if not Decimal(value).is_finite():
                        abort(400)
                except InvalidOperation:
                    abort(400, "Enter a number.")
        answers[f["label"]] = values
    if set(request.form) - allowed or any(
        len(request.form.getlist(k)) != 1
        for k in ["name", "email", "version", "privacy"]
    ):
        abort(400, "Unexpected fields.")
    return dict(
        name=field("name"),
        email=email(field("email", 254)),
        answers=answers,
        price=e.price,
        schema_id=schema.id,
        event=e.id,
    )


@bp.post("/e/<slug>/review")
@limiter.limit("25/minute")
def review(slug):
    e = Event.query.filter_by(slug=slug).first_or_404()
    available(e)
    data = validate_guest(e)
    return render_template(
        "review.html", e=e, data=data, proof=sign("review").dumps(data), standalone=True
    )


@bp.post("/e/<slug>/reserve")
@limiter.limit("15/minute")
def reserve(slug):
    try:
        data = sign("review").loads(request.form.get("proof", ""), max_age=900)
    except BadSignature:
        abort(400, "Review expired or invalid. Please start again.")
    e = locked(slug=slug)
    available(e)
    if (data["event"], data["schema_id"], data["price"]) != (
        e.id,
        e.schemas[0].id,
        e.price,
    ):
        abort(409, "Registration details changed. Review again.")
    expire(e)
    existing = Registration.query.filter(
        Registration.event == e.id,
        Registration.email == data["email"],
        Registration.status.in_(["pending", "confirmed"]),
    ).first()
    if existing:
        if session.get("guest") == existing.ref:
            if request.form.get("delivery") == "email":
                resend(existing)
                flash("Booking email requested.")
            db.session.commit()
            return redirect("/booking")
        if request.form.get("delivery") == "instant":
            return render_template(
                "recover.html", standalone=True, e=e, proof=request.form["proof"]
            )
        resend(existing)
        db.session.commit()
        return render_template("sent.html", standalone=True)
    if seats(e) >= e.capacity:
        abort(409, "All seats are currently reserved.")
    r = Registration(
        **data,
        snapshot={
            "version": e.schemas[0].version,
            "fields": e.schemas[0].fields,
            "base": ["name", "email"],
            "email_ticket": request.form.get("delivery") != "instant",
        },
        expires=now() + timedelta(minutes=current_app.config["HOLD_MINUTES"]),
    )
    db.session.add(r)
    db.session.flush()
    if not r.price:
        confirm(r)
    db.session.commit()
    session["guest"] = r.ref
    return redirect("/booking")


def resend(r):
    if not Notification.query.filter(
        Notification.registration == r.id,
        Notification.kind == "retrieval",
        Notification.created > now() - timedelta(minutes=1),
    ).first():
        db.session.add(Notification(registration=r.id, kind="retrieval"))


@bp.post("/e/<slug>/retrieve")
@limiter.limit("5/minute")
def retrieve(slug):
    e = locked(slug=slug)
    if e.status in ("draft", "canceled"):
        abort(404)
    expire(e)
    r = Registration.query.filter(
        Registration.event == e.id,
        Registration.email == email(field("email", 254)),
        Registration.status.in_(["confirmed", "pending"]),
    ).first()
    if r:
        resend(r)
    db.session.commit()
    return render_template("sent.html", standalone=True)


def guest():
    return Registration.query.filter_by(ref=session.get("guest", "")).first_or_404()


@bp.get("/booking")
def booking():
    r = guest()
    e = locked(id=r.event)
    expire(e)
    db.session.commit()
    return render_template(
        "booking.html",
        standalone=True,
        r=r,
        e=e,
        waiting=any(a.status in ("authorized", "pending") for a in r.attempts),
        access=link(r) if r.status == "confirmed" else None,
        attempt=r.attempts[-1] if r.attempts else None,
    )


@bp.post("/booking/email")
@limiter.limit("5/minute")
def email_ticket():
    r = guest()
    e = locked(id=r.event)
    if (
        e.status == "canceled"
        or r.status != "confirmed"
        or not r.ticket
        or r.ticket.revoked_at
    ):
        abort(409)
    if not Notification.query.filter(
        Notification.registration == r.id,
        Notification.kind.in_(["ticket", "retrieval"]),
        Notification.status.in_(["queued", "retry"]),
    ).first():
        resend(r)
    db.session.commit()
    flash("Ticket email requested. Repeat requests within one minute are combined.")
    return redirect("/booking")


@bp.post("/e/<slug>/recover")
@limiter.limit("8/minute")
def recover(slug):
    import hashlib
    from .models import Ticket

    e = Event.query.filter_by(slug=slug).first_or_404()
    if e.status in ("draft", "canceled"):
        abort(404)
    token = field("token", 128)
    match = Ticket.qr_hash == hashlib.sha256(token.encode()).hexdigest()
    if len(token) == 8 and token.isascii() and token.isalnum():
        try:
            data = sign("review").loads(request.form.get("proof", ""), max_age=900)
        except BadSignature:
            abort(403)
        if data["event"] != e.id:
            abort(403)
        match = db.and_(
            Ticket.manual_code == token.upper(), Registration.email == data["email"]
        )
    r = (
        Registration.query.join(Ticket)
        .filter(
            Registration.event == e.id,
            Registration.status == "confirmed",
            match,
            Ticket.revoked_at.is_(None),
        )
        .first()
    )
    if not r:
        abort(403, "Check the manual entry code and event.")
    session["guest"] = r.ref
    return redirect("/booking")
