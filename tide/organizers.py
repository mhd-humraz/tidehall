from flask import Blueprint, redirect, request, render_template, flash
from flask_login import current_user, login_required
from .models import Event, db
from .services import role, field, audit

from flask import abort
from .models import Registration, PaymentAttempt, now
from .events import owned
from .registrations import expire, resend
from . import limiter

bp = Blueprint("organizers", __name__)


@bp.get("/")
@login_required
def home():
    if current_user.role == "admin":
        return redirect("/admin")
    q = Event.query.filter_by(owner=current_user.id)
    status = request.args.get("status")
    cards = {
        "All events": q.count(),
        "Published": q.filter_by(status="published").count(),
        "Drafts": q.filter_by(status="draft").count(),
    }
    cards.update(summary())
    from .attendance import metrics, recent

    cards["Completed"] = q.filter_by(status="completed").count()
    cards.update(metrics())
    if status:
        q = q.filter_by(status=status)
    return render_template(
        "home.html",
        cards=cards,
        recent=recent(),
        events=q.order_by(Event.created.desc()).all(),
    )


@bp.route("/profile", methods=["GET", "POST"])
@role()
def profile():
    if request.method == "POST":
        current_user.profile.name = field("name")
        bio = request.form.get("bio", "").strip()
        if len(bio) > 500 or "\0" in bio:
            return "Invalid biography", 400
        current_user.profile.bio = bio
        audit("Profile edited", current_user.id)
        db.session.commit()
        flash("Profile updated.")
        return redirect("/profile")
    return render_template("profile.html")


def summary(eid=None):
    q = Registration.query.join(Event).filter(Event.owner == current_user.id)
    if eid:
        q = q.filter(Registration.event == eid)
    p = PaymentAttempt.query.filter(
        PaymentAttempt.registration.in_(q.with_entities(Registration.id))
    )
    revenue = (
        p.filter_by(status="captured")
        .with_entities(db.func.sum(PaymentAttempt.amount))
        .scalar()
        or 0
    )
    return {
        "Registrations": q.count(),
        "Confirmed": q.filter(Registration.status == "confirmed").count(),
        "Pending": q.filter(
            Registration.status == "pending", Registration.expires > now()
        ).count(),
        "Failed attempts": p.filter_by(status="failed").count(),
        "Expired holds": q.filter(Registration.status == "expired").count(),
        "Expired attempts": p.filter_by(status="expired").count(),
        "Exceptions": p.filter_by(status="exception").count(),
        "Test revenue": f"₹{revenue/100:,.2f}",
    }


@bp.get("/events/<int:eid>/guests")
@role()
def guests(eid):
    e = owned(eid, False)
    query = Registration.query.filter_by(event=e.id)
    term = request.args.get("q", "").strip()[:200]
    if term:
        query = query.filter(
            db.or_(
                *[
                    col.icontains(term, autoescape=True)
                    for col in [Registration.name, Registration.email, Registration.ref]
                ]
            )
        )
    status = request.args.get("status")
    if status:
        query = query.filter_by(status=status)
    payment = request.args.get("payment")
    if payment:
        query = query.filter(Registration.attempts.any(status=payment))
    page = query.order_by(Registration.id.desc()).paginate(per_page=25)
    return render_template(
        "guests.html", e=e, rows=page, cards=summary(e.id), query=request.args.to_dict()
    )


@bp.post("/events/<int:eid>/guests/<ref>/resend")
@role()
@limiter.limit("20/minute")
def send_again(eid, ref):
    e = owned(eid, False)
    expire(e)
    r = Registration.query.filter_by(event=e.id, ref=ref).first_or_404()
    if r.status not in ("pending", "confirmed") or e.status == "canceled":
        abort(409)
    resend(r)
    audit("Booking link requested", r.ref)
    db.session.commit()
    flash("Delivery requested. Repeated requests within a minute are combined.")
    return redirect(f"/events/{eid}/guests")
