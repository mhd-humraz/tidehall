"""Organizer event operations. All admission decisions happen in one transaction."""

import csv
import hashlib
import io
import re
from flask import (
    Blueprint,
    abort,
    jsonify,
    request,
    render_template,
    redirect,
    flash,
    Response,
)
from flask_login import current_user
from sqlalchemy.orm import selectinload, defer
from . import limiter
from .events import owned, utc, local
from .models import (
    Attendance,
    Registration,
    PaymentAttempt,
    Ticket,
    User,
    Event,
    db,
    now,
)
from .registrations import locked
from .services import role, audit

bp = Blueprint("attendance", __name__, url_prefix="/events/<int:eid>")


def gate_open(e):
    return e.status in ("published", "closed") and utc(e.start) <= now()


def gate_lock(eid):
    # Match the lock order used for reservations and event lifecycle updates.
    e = locked(id=eid, owner=current_user.id)
    account = (
        User.query.filter_by(id=e.owner)
        .populate_existing()
        .with_for_update(read=True)
        .one()
    )
    if not account.active or account.role != "organizer":
        abort(403)
    return e


def captured(r):
    return any(
        a.status == "captured"
        and a.order_id
        and a.payment_id
        and a.amount == r.price
        and a.currency == "INR"
        for a in r.attempts
    )


@bp.get("/scanner")
@role()
def scanner(eid):
    e = owned(eid, False)
    return render_template(
        "scanner.html", e=e, ready=gate_open(e), title="Ticket scanner"
    )


@bp.post("/check-in")
@role()
@limiter.limit("240/minute")
def check_in(eid):
    e = gate_lock(eid)

    def result(code, r=None, stamp=None):
        audit("Check-in " + code, e.id, r.ref if r else "")
        data = {"result": code}
        if stamp:
            data.update(name=r.name, time=local(stamp, e.zone, "%H:%M:%S"))
        db.session.commit()
        return jsonify(data)

    if not gate_open(e):
        return result("inactive")
    token = request.form.get("token", "").strip()
    short = re.fullmatch("[a-zA-Z0-9]{8}", token)
    if not short and not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return result("invalid")
    digest = hashlib.sha256(token.encode()).hexdigest()
    # Never reveal whether a token exists in another tenant.
    match = (
        db.session.query(Ticket, Registration)
        .join(Registration, Ticket.registration == Registration.id)
        .join(Event, Registration.event == Event.id)
        .options(defer(Ticket.pdf))
        .filter(
            Event.owner == e.owner,
            (
                (Ticket.manual_code == token.upper())
                if short
                else Ticket.qr_hash == digest
            ),
        )
        .first()
    )
    if not match:
        return result("invalid")
    ticket, r = match
    if r.event != e.id:
        return result("wrong_event")
    if ticket.revoked_at:
        return result("revoked", r)
    if r.status != "confirmed" or not r.confirmed:
        return result("unconfirmed", r)
    if r.price and not captured(r):
        return result("unpaid", r)
    if ticket.used_at or r.attendance:
        return result("duplicate", r, ticket.used_at or r.attendance.created)
    stamp = now()
    ticket.used_at = stamp
    db.session.add(
        Attendance(event=e.id, registration=r.id, organizer=e.owner, created=stamp)
    )
    return result("admitted", r, stamp)


@bp.post("/tickets/<ref>/revoke")
@role()
def revoke(eid, ref):
    e = gate_lock(eid)
    r = Registration.query.filter_by(event=e.id, ref=ref).first_or_404()
    if (
        e.status not in ("published", "closed")
        or not r.ticket
        or r.ticket.used_at
        or r.attendance
    ):
        abort(409, "Only unused tickets for active events can be revoked.")
    if not r.ticket.revoked_at:
        r.ticket.revoked_at = now()
        audit("Ticket revoked", e.id, r.ref)
        db.session.commit()
    flash("Ticket revoked. The registration and payment history are retained.")
    return redirect(f"/events/{eid}/participants")


def recent(eid=None):
    q = Attendance.query.join(Event).filter(Event.owner == current_user.id)
    if eid:
        q = q.filter(Attendance.event == eid)
    return q.order_by(Attendance.created.desc()).limit(6).all()


def metrics(eid=None):
    events = Event.query.filter_by(owner=current_user.id)
    if eid:
        events = events.filter_by(id=eid)
    ids = events.with_entities(Event.id)
    capacity = events.with_entities(db.func.sum(Event.capacity)).scalar() or 0
    counts = (
        db.session.query(db.func.count(Registration.id), db.func.count(Attendance.id))
        .outerjoin(Attendance, Attendance.registration == Registration.id)
        .filter(Registration.event.in_(ids), Registration.status == "confirmed")
        .one()
    )
    confirmed, attended = counts
    return {
        "Checked in": attended,
        "Attendance": f"{100*attended/confirmed:.1f}%" if confirmed else "N/A",
        "Capacity used": f"{100*confirmed/capacity if capacity else 0:.1f}%",
    }


def roster(e):
    return Registration.query.filter_by(event=e.id).options(
        selectinload(Registration.ticket).defer(Ticket.pdf),
        selectinload(Registration.attendance),
        selectinload(Registration.attempts),
    )


def attendance_label(r, e):
    if r.attendance:
        return "Attended"
    if r.status != "confirmed":
        return "Ineligible"
    return "Absent" if e.status == "completed" else "Not checked in"


def payment_label(r):
    if not r.price:
        return "Free"
    if captured(r):
        return "Captured"
    return r.attempts[-1].status.capitalize() if r.attempts else "Unpaid"


def ticket_label(r):
    if not r.ticket:
        return "Not issued"
    if r.ticket.revoked_at:
        return "Revoked"
    return "Used" if r.ticket.used_at else "Unused"


def filtered(q, e, mode):
    if mode == "attended":
        return q.filter(Registration.attendance.has())
    if mode in ("waiting", "absent"):
        if (mode == "absent") != (e.status == "completed"):
            return q.filter(db.false())
        return q.filter(
            Registration.status == "confirmed", ~Registration.attendance.has()
        )
    if mode == "revoked":
        return q.filter(Registration.ticket.has(Ticket.revoked_at.isnot(None)))
    if mode in ("confirmed", "pending", "expired", "exception"):
        return q.filter(Registration.status == mode)
    if mode:
        abort(400, "Unknown participant filter.")
    return q


@bp.get("/participants")
@role()
def participants(eid):
    from .organizers import summary

    e = owned(eid, False)
    term = request.args.get("q", "").strip()[:200]
    mode = request.args.get("status", "")
    q = filtered(roster(e), e, mode)
    if term:
        q = q.filter(
            db.or_(
                *[
                    col.icontains(term, autoescape=True)
                    for col in (Registration.name, Registration.email, Registration.ref)
                ]
            )
        )
    page = q.order_by(Registration.id.desc()).paginate(per_page=25)
    cards = summary(eid)
    cards.update(metrics(eid))
    return render_template(
        "participants.html",
        title="Event operations",
        e=e,
        rows=page,
        term=term,
        mode=mode,
        cards=cards,
        recent=recent(eid),
        attendance_label=attendance_label,
        payment_label=payment_label,
        ticket_label=ticket_label,
    )


def safe_cell(value):
    text = str(value)
    if text.lstrip().lstrip("\ufeff").lstrip().startswith(
        ("=", "+", "-", "@", "＝", "＋", "－", "＠")
    ) or text.startswith(("\t", "\n", "\r")):
        return "'" + text
    return text


@bp.get("/reports/<kind>.csv")
@role()
def report(eid, kind):
    e = owned(eid, False)
    if kind not in ("registrations", "confirmed", "attendance", "attended", "absent"):
        abort(404)
    if kind == "absent" and e.status != "completed":
        abort(409, "Complete this event before exporting absences.")
    q = filtered(
        roster(e), e, {"registrations": "", "attendance": "attended"}.get(kind, kind)
    )
    output = io.StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    log = kind == "attendance"
    writer.writerow(
        ["Event ID", "Registration ID", "Name", "Checked in UTC", "Organizer ID"]
        if log
        else [
            "Event ID",
            "Registration ID",
            "Name",
            "Email",
            "Registration",
            "Payment",
            "Ticket",
            "Attendance",
            "Checked in UTC",
        ]
    )
    for r in q.order_by(Registration.id).yield_per(200):
        stamp = utc(r.attendance.created).isoformat() if r.attendance else ""
        cols = [e.id, r.ref, r.name]
        cols += (
            [stamp, r.attendance.organizer]
            if log
            else [
                r.email,
                r.status,
                payment_label(r),
                ticket_label(r),
                attendance_label(r, e),
                stamp,
            ]
        )
        writer.writerow(map(safe_cell, cols))
    audit("CSV " + kind, eid)
    db.session.commit()
    return Response(
        "\ufeff" + output.getvalue(),
        content_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="event-{eid}-{kind}.csv"'
        },
    )
