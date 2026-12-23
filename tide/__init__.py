import os, click
from datetime import timedelta
from flask import Flask, render_template, request, flash, redirect, url_for
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_wtf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.exceptions import HTTPException
from sqlalchemy.exc import IntegrityError
from dotenv import load_dotenv
from .models import db, User
from .services import email, hashed

limiter = Limiter(key_func=get_remote_address)
login = LoginManager()


@login.user_loader
def load(key):
    uid, _, version = key.partition(".")
    user = db.session.get(User, int(uid))
    if user and user.active and str(user.generation) == version:
        return user


def create_app(config=None):
    load_dotenv()
    app = Flask(__name__)
    app.config.update(
        HOLD_MINUTES=int(os.getenv("HOLD_MINUTES", "15")),
        TICKET_LINK_SECONDS=int(os.getenv("TICKET_LINK_SECONDS", "3600")),
        RAZORPAY_KEY_ID=os.getenv("RAZORPAY_KEY_ID", ""),
        RAZORPAY_KEY_SECRET=os.getenv("RAZORPAY_KEY_SECRET", ""),
        RAZORPAY_WEBHOOK_SECRET=os.getenv("RAZORPAY_WEBHOOK_SECRET", ""),
        SECRET_KEY=os.getenv("SECRET_KEY"),
        SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL"),
        PUBLIC_URL=os.getenv("PUBLIC_URL", "http://localhost:5000").rstrip("/"),
        SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "1") == "1",
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=6500000,
        SQLALCHEMY_ENGINE_OPTIONS={"hide_parameters": True},
        RATELIMIT_STORAGE_URI=os.getenv("RATELIMIT_STORAGE_URI", "memory://"),
    )
    app.config.update(config or {})
    if not app.secret_key or len(app.secret_key) < 32:
        raise RuntimeError("Set SECRET_KEY (32+ random characters)")
    if (
        not 1 <= app.config["HOLD_MINUTES"] <= 1440
        or app.config["TICKET_LINK_SECONDS"] < 1
    ):
        raise RuntimeError("Check hold and ticket link durations")
    if os.getenv("BEHIND_PROXY") == "1":
        from werkzeug.middleware.proxy_fix import ProxyFix

        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
    if os.getenv("PRODUCTION") == "1" and not app.testing:
        if (
            not app.config["PUBLIC_URL"].startswith("https://")
            or not app.config["SESSION_COOKIE_SECURE"]
            or app.config["RATELIMIT_STORAGE_URI"] == "memory://"
        ):
            raise RuntimeError(
                "Production requires HTTPS, secure cookies and shared rate limits"
            )
    db.init_app(app)
    Migrate(app, db)
    login.login_view = "auth.login_page"
    login.init_app(app)
    csrf = CSRFProtect(app)
    limiter.init_app(app)
    from . import (
        auth,
        administration,
        organizers,
        events,
        registrations,
        payments,
        tickets,
        attendance,
        certificates,
        notifications,
    )

    for module in (
        auth,
        administration,
        organizers,
        events,
        registrations,
        payments,
        tickets,
        attendance,
        certificates,
    ):
        app.register_blueprint(module.bp)

    csrf.exempt(payments.webhook)
    app.cli.add_command(notifications.worker)
    from .demo import seed

    app.cli.add_command(seed)

    @app.after_request
    def headers(response):
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
            }
        )
        if request.endpoint == "payments.checkout":
            response.headers[
                "Content-Security-Policy"
            ] += "; script-src 'self' https://checkout.razorpay.com; frame-src https://api.razorpay.com https://checkout.razorpay.com; connect-src 'self' https://*.razorpay.com"
        return response

    @app.errorhandler(500)
    def internal_error(error):
        db.session.rollback()
        return (
            render_template(
                "error.html",
                code=500,
                message="We could not finish this request. Check the current status before retrying.",
            ),
            500,
        )

    @app.errorhandler(IntegrityError)
    def conflict(exc):
        db.session.rollback()
        return (
            render_template(
                "error.html",
                code=409,
                message="Record already exists or changed. Refresh and try again.",
            ),
            409,
        )

    @app.errorhandler(HTTPException)
    def error(exc):
        return (
            render_template("error.html", code=exc.code, message=exc.description),
            exc.code,
        )

    @app.cli.command()
    @click.argument("address")
    @click.password_option()
    def create_admin(address, password):
        db.session.add(
            User(email=email(address), password=hashed(password), role="admin")
        )
        db.session.commit()

    return app
