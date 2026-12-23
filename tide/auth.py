import hashlib
from flask import (
    Blueprint,
    request,
    session,
    flash,
    redirect,
    render_template,
    abort,
)
from flask_login import login_user, logout_user, login_required
from werkzeug.security import check_password_hash
from .models import db, User, Profile, Reset, now
from .services import field, email, hashed, audit
from . import limiter, notifications

bp = Blueprint("auth", __name__)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


@bp.route("/signup", methods=["GET", "POST"])
@limiter.limit("10/minute")
def signup():
    if request.method == "POST":
        u = User(
            email=email(field("email", 254)),
            password=hashed(request.form.get("password", "")),
            profile=Profile(name=field("name")),
        )
        db.session.add(u)
        db.session.flush()
        audit("Joined", u.id, actor=u.id)
        db.session.commit()
        flash("Account created. Sign in to begin.")
        return redirect("/login")
    return render_template("auth.html", title="Create account")


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("12/minute", methods=["POST"])
def login_page():
    if len(request.form.get("password", "")) > 128:
        abort(400)
    if request.method == "POST":
        u = User.query.filter_by(email=email(field("email", 254)), active=True).first()
        if not u or not check_password_hash(
            u.password, request.form.get("password", "")
        ):
            abort(401, "Invalid credentials or inactive account.")
        session.clear()
        session.permanent = True
        login_user(u)
        return redirect("/")
    return render_template("auth.html", title="Sign in")


@bp.post("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect("/login")


@bp.route("/forgot", methods=["GET", "POST"])
@limiter.limit("5/minute", methods=["POST"])
def forgot():
    if request.method == "POST":
        u = (
            User.query.filter_by(email=email(field("email", 254)), active=True)
            .with_for_update()
            .first()
        )
        if u:
            notifications.queue_reset(u)
            db.session.commit()
        flash("If your account is active, check your email for a reset link.")
        return redirect("/login")
    return render_template("auth.html", title="Request reset")


@bp.route("/reset", methods=["GET", "POST"])
@limiter.limit("10/minute")
def reset():
    if request.method == "POST":
        q = Reset.query.filter_by(digest=digest(field("token")), used=False)
        row = q.first()
        if not row:
            abort(400, "Invalid or expired link.")
        u = User.query.filter_by(id=row.owner, active=True).with_for_update().first()
        if not u or not q.filter(Reset.expires > now()).first():
            abort(400, "Invalid or expired link.")
        u.password = hashed(request.form.get("password", ""))
        u.generation += 1
        Reset.query.filter_by(owner=u.id).update({"used": True})
        audit("Password reset", u.id, actor=u.id)
        db.session.commit()
        session.clear()
        return redirect("/login")
    return render_template("auth.html", title="Set password")
