import io, re
from datetime import timedelta
from flask import (
    Blueprint,
    request,
    render_template,
    abort,
    redirect,
    send_file,
    current_app,
    flash,
)
from itsdangerous import BadSignature
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import ImageReader
from reportlab.lib.colors import HexColor
from sqlalchemy.orm import selectinload
from .models import (
    Registration,
    Attendance,
    Layout,
    Award,
    Notification,
    PaymentAttempt,
    db,
    now,
)
from .events import owned, image, local
from .services import role, audit
from .tickets import sign
from . import limiter

bp = Blueprint("certificates", __name__)


def latest(e):
    return Layout.query.filter_by(event=e.id).order_by(
        Layout.version.desc()
    ).first() or Layout(event=e.id, version=0, x=50, y=50, size=36, color="#145e53")


def eligible(e):
    q = Registration.query.join(Attendance).filter(
        Registration.event == e.id,
        Attendance.event == e.id,
        Attendance.organizer == e.owner,
        Registration.status == "confirmed",
        Registration.confirmed.isnot(None),
    )
    if not e.certificates or e.status != "completed":
        return q.filter(db.false())
    return q.filter(
        db.or_(
            Registration.price == 0,
            Registration.attempts.any(
                db.and_(
                    PaymentAttempt.status == "captured",
                    PaymentAttempt.amount == Registration.price,
                    PaymentAttempt.currency == "INR",
                    PaymentAttempt.payment_id.isnot(None),
                    PaymentAttempt.order_id.isnot(None),
                )
            ),
        )
    )


def enqueue(e):
    if not e.certificates or e.status != "completed":
        return
    layout = latest(e)
    if not layout.version:
        layout.version = 1
        db.session.add(layout)
        db.session.flush()
    for (rid,) in (
        eligible(e).filter(~Registration.award.has()).with_entities(Registration.id)
    ):
        db.session.add(Award(registration=rid, layout_id=layout.id))


def render_pdf(e, t, name, ref):
    buf = io.BytesIO()
    page = Canvas(buf, pagesize=(900, 600))

    def line(text, x, y, size, color, width):
        size = min(size, width / max(1, page.stringWidth(text, "Helvetica-Bold", 1)))
        page.setFillColor(HexColor(color))
        page.setFont("Helvetica-Bold", size)
        page.drawCentredString(x, y - size * 0.34, text)

    if t.background:
        page.drawImage(
            ImageReader(io.BytesIO(t.background)), 0, 0, 900, 600, mask="auto"
        )
    else:
        page.setStrokeColor(HexColor(e.brand.primary_color))
        page.setLineWidth(8)
        page.rect(16, 16, 868, 568)
        line("CERTIFICATE OF PARTICIPATION", 450, 465, 32, e.brand.primary_color, 790)
        line("Presented to", 450, 385, 18, "#35474a", 760)
        line(e.name, 450, 195, 30, e.brand.primary_color, 790)
        line(
            e.host.profile.name + "   /   " + local(e.start, e.zone, "%d %b %Y"),
            450,
            125,
            17,
            "#35474a",
            780,
        )
    x = t.x * 9
    line(name, x, 600 - t.y * 6, t.size, t.color, 2 * min(x, 900 - x) - 20)
    page.setFillColorRGB(1, 1, 1)
    page.rect(290, 34, 320, 18, stroke=0, fill=1)
    line("Tidehall   /   " + ref, 450, 43, 10, "#243a40", 310)
    page.save()
    return buf.getvalue()


def process_award():
    a = (
        Award.query.filter(Award.status.in_(["queued", "retry"]), Award.due <= now())
        .order_by(Award.id)
        .with_for_update(skip_locked=True)
        .first()
    )
    if not a:
        db.session.rollback()
        return False
    r = a.guest
    e = r.show
    if not eligible(e).filter(Registration.id == r.id).first() or not e.host.active:
        a.status = "paused"
    else:
        a.tries += 1
        try:
            pdf = render_pdf(e, a.layout, r.name, a.ref)
        except Exception:
            a.status = "failed" if a.tries >= 5 else "retry"
            a.due = now() + timedelta(seconds=min(600, 30 * 2 ** (a.tries - 1)))
            current_app.logger.warning(
                "Certificate rendering failed for record %s", a.id
            )
        else:
            a.pdf = pdf
            a.status = "issued"
            db.session.add(Notification(registration=r.id, kind="certificate"))
            audit("Certificate issued", a.ref, actor=e.owner)
    db.session.commit()
    return True


def download(data, name):
    return send_file(
        io.BytesIO(data),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=name + ".pdf",
    )


@bp.route("/events/<int:eid>/certificates", methods=["GET", "POST"])
@role()
def studio(eid):
    e = owned(eid, False)
    t = latest(e)
    if request.method == "POST":
        action = request.form.get("action")
        if action in ("save", "sample"):
            try:
                x, y, size = [int(request.form[k]) for k in ("x", "y", "size")]
            except ValueError:
                abort(400)
            color = request.form.get("color", "")
            if not (
                10 <= x <= 90
                and 10 <= y <= 85
                and 12 <= size <= 72
                and re.fullmatch("#[0-9a-fA-F]{6}", color)
            ):
                abort(400, "Check position, size and color.")
            file = request.files.get("background")
            t = Layout(
                event=e.id,
                version=t.version + 1,
                x=x,
                y=y,
                size=size,
                color=color,
                background=(
                    image(file)
                    if file
                    else None if "default" in request.form else t.background
                ),
            )
            if action == "sample":
                return download(
                    render_pdf(e, t, "Sample Participant", "PREVIEW"), "sample"
                )
            e.certificates = "enabled" in request.form
            db.session.add(t)
            db.session.flush()
        elif action != "batch":
            abort(400)
        enqueue(e)
        audit("Certificate " + action, e.id)
        db.session.commit()
        flash(
            "Certificate settings saved."
            if action == "save"
            else "Missing eligible records queued."
        )
        return redirect(request.path)
    q = Registration.query.filter_by(event=e.id).filter(
        db.or_(
            Registration.award.has(),
            Registration.id.in_(eligible(e).with_entities(Registration.id)),
        )
    )
    counts = dict(
        db.session.query(Award.status, db.func.count(Award.id))
        .join(Registration)
        .filter(Registration.event == eid)
        .group_by(Award.status)
    )
    return render_template(
        "certificates.html",
        e=e,
        t=t,
        rows=q.options(
            selectinload(Registration.award), selectinload(Registration.jobs)
        )
        .order_by(Registration.id)
        .paginate(per_page=25),
        cards={
            "Eligible": eligible(e).count(),
            "Issued": counts.get("issued", 0),
            "Pending": counts.get("queued", 0) + counts.get("retry", 0),
            "Failed": counts.get("failed", 0),
            "Paused": counts.get("paused", 0),
        },
    )


@bp.get("/events/<int:eid>/template")
@role()
def background(eid):
    t = latest(owned(eid, False))
    if not t.background:
        abort(404)
    return send_file(io.BytesIO(t.background), mimetype="image/png")


@bp.post("/events/<int:eid>/award/<ref>/<action>")
@role()
@limiter.limit("20/minute")
def manage(eid, ref, action):
    e = owned(eid, False)
    a = (
        Award.query.join(Registration)
        .filter(Registration.event == eid, Award.ref == ref)
        .with_for_update()
        .first_or_404()
    )
    if action == "download" and a.status == "issued":
        return download(a.pdf, a.ref)
    if not eligible(e).filter(Registration.id == a.registration).first():
        abort(409)
    if action == "retry" and a.status in ("failed", "paused"):
        a.status = "queued"
        a.due = now()
        a.tries = 0
    elif action == "resend" and a.status == "issued":
        if (
            Notification.query.filter_by(
                registration=a.registration, kind="certificate"
            )
            .filter(Notification.status.in_(["queued", "retry"]))
            .first()
        ):
            abort(409, "Delivery already queued.")
        db.session.add(Notification(registration=a.registration, kind="certificate"))
    else:
        abort(409)
    audit("Certificate " + action, a.ref)
    db.session.commit()
    return redirect(f"/events/{eid}/certificates")


@bp.route("/certificate/retrieve", methods=["GET", "POST"])
@limiter.limit("30/minute")
def retrieve():
    if request.method == "GET":
        return render_template("retrieve.html", certificate=True, standalone=True)
    try:
        ref = sign("certificate").loads(
            request.form.get("access", ""),
            max_age=current_app.config["TICKET_LINK_SECONDS"],
        )
    except BadSignature:
        abort(403, "Invalid or expired certificate link.")
    a = Award.query.filter_by(ref=ref, status="issued").first_or_404()
    return download(a.pdf, a.ref)
