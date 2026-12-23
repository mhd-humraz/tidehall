import hashlib, io, secrets
from .passcard import render, download_bytes
from flask import (
    Blueprint,
    request,
    abort,
    current_app,
    send_file,
    render_template,
    session,
    redirect,
)
from itsdangerous import URLSafeTimedSerializer, BadSignature
from .models import Ticket, Registration, Notification, db, now
from .events import local

bp = Blueprint("tickets", __name__)


def sign(scope):
    return URLSafeTimedSerializer(current_app.secret_key, salt="tidehall-" + scope)


def new_code():
    while True:
        code = "".join(
            secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8)
        )
        if (
            not code.isalpha()
            and not code.isdigit()
            and not Ticket.query.filter_by(manual_code=code).count()
        ):
            return code


def issue(r):
    if r.status != "confirmed":
        raise ValueError("Unconfirmed registration")
    if r.ticket:
        return r.ticket
    token = secrets.token_urlsafe(32)
    t = Ticket(
        manual_code=new_code(),
        registration=r.id,
        ref=secrets.token_urlsafe(16),
        qr_hash=hashlib.sha256(token.encode()).hexdigest(),
    )
    t.pdf = render(r, t, token)
    r.ticket = t
    db.session.add(t)
    return t


def confirm(r):
    if r.status == "confirmed":
        return
    if r.status != "pending":
        raise ValueError("Inactive reservation")
    r.status = "confirmed"
    r.confirmed = now()
    issue(r)
    for kind in (
        ["confirmation", "ticket"]
        if r.snapshot.get("email_ticket", True)
        else ["confirmation"]
    ):
        db.session.add(Notification(registration=r.id, kind=kind))


def link(r):
    return sign("access").dumps(r.ref)


@bp.route("/retrieve", methods=["GET", "POST"])
def retrieve():
    if request.method == "GET":
        return render_template("retrieve.html", standalone=True)
    try:
        ref = sign("access").loads(
            request.form.get("access", ""),
            max_age=current_app.config["TICKET_LINK_SECONDS"],
        )
    except BadSignature:
        abort(403, "Link invalid or expired. Request another from the event page.")
    r = Registration.query.filter_by(ref=ref).first_or_404()
    if r.show.status == "canceled":
        abort(410)
    if r.status == "pending":
        session["guest"] = r.ref
        return redirect("/booking")
    if r.ticket and r.ticket.revoked_at:
        abort(410, "This ticket was revoked.")
    if r.status != "confirmed" or not r.ticket:
        abort(403)
    data = download_bytes(r)
    png = data.startswith(b"\x89PNG")
    return send_file(
        io.BytesIO(data),
        mimetype="image/png" if png else "application/pdf",
        as_attachment=True,
        download_name="Tidehall-" + r.ticket.ref + (".png" if png else ".pdf"),
    )
