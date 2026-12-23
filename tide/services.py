from functools import wraps
from flask import request, abort
from flask_login import current_user, login_required
from .models import Audit, db
from werkzeug.security import generate_password_hash
from email_validator import validate_email, EmailNotValidError


def role(required="organizer"):
    def decorate(fn):
        @login_required
        @wraps(fn)
        def checked(*args, **kwargs):
            if current_user.role != required:
                abort(403)
            return fn(*args, **kwargs)

        return checked

    return decorate


def audit(action, target, reason="", actor=None):
    db.session.add(
        Audit(
            actor=actor or current_user.id,
            action=action,
            target=str(target),
            reason=reason,
        )
    )


def field(key, size=160):
    value = request.form.get(key, "").strip()
    if not value or len(value) > size or "\0" in value:
        abort(400, f"Check {key}. Enter 1–{size} characters.")
    return value


def email(value):
    try:
        return validate_email(value, check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        abort(400, "Enter a valid email.")


def hashed(value):
    if not 12 <= len(value) <= 128:
        abort(400, "Use 12–128 characters for your password.")
    return generate_password_hash(value)
