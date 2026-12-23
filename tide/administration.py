from flask import Blueprint, redirect, render_template, abort, request
from .models import db, User, Event, Audit, Reset, Notification
from .services import role, audit, field

bp = Blueprint("administration", __name__)


@bp.get("/admin")
@role("admin")
def dashboard():
    q = User.query.filter_by(role="organizer")
    return render_template(
        "admin.html",
        users=q.order_by(User.created.desc()).all(),
        cards={
            "Organizers": q.count(),
            "Active": q.filter_by(active=True).count(),
            "Suspended": q.filter_by(active=False).count(),
            "Events": Event.query.count(),
        },
        errors=Notification.query.filter_by(kind="reset", status="failed").count(),
        logs=Audit.query.order_by(Audit.created.desc()).limit(100).all(),
        summary=db.session.query(Event.status, db.func.count(Event.id))
        .group_by(Event.status)
        .all(),
    )


@bp.post("/admin/<int:uid>/<action>")
@role("admin")
def manage(uid, action):
    if action not in ("activate", "suspend"):
        abort(404)
    u = User.query.filter_by(id=uid, role="organizer").with_for_update().first_or_404()
    u.active = action == "activate"
    u.generation += 1
    Reset.query.filter_by(owner=uid).update({"used": True})
    audit(action, uid, field("reason", 500))
    db.session.commit()
    return redirect("/admin")
