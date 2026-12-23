"""Razorpay test checkout. Provider reads are authoritative for every capture."""

import hashlib, hmac, json, re
import requests
from flask import (
    Blueprint,
    abort,
    current_app,
    request,
    redirect,
    render_template,
    flash,
)
from . import limiter
from .models import db, Registration, PaymentAttempt, WebhookReceipt, now
from .registrations import locked, expire, guest, seats
from .tickets import confirm
from .events import utc

from .services import role, audit

bp = Blueprint("payments", __name__)


def credentials():
    key = current_app.config["RAZORPAY_KEY_ID"]
    secret = current_app.config["RAZORPAY_KEY_SECRET"]
    if not key.startswith("rzp_test_") or not secret:
        abort(503, "Test checkout is not configured.")
    return key, secret


class GatewayError(Exception):
    pass


def api(path, data=None):
    try:
        response = requests.request(
            "POST" if data else "GET",
            "https://api.razorpay.com/v1/" + path,
            auth=credentials(),
            json=data,
            timeout=(4, 10),
            allow_redirects=False,
        )
        if response.status_code != 200:
            raise GatewayError()
        obj = response.json()
        if not isinstance(obj, dict):
            raise GatewayError()
        return obj
    except (requests.RequestException, ValueError):
        raise GatewayError() from None


def verify(secret, body, signature):
    if (
        not secret
        or not re.fullmatch("[a-f0-9]{64}", signature)
        or not hmac.compare_digest(
            hmac.new(secret.encode(), body, hashlib.sha256).hexdigest(), signature
        )
    ):
        abort(400, "Signature verification failed.")


def identifier(value, prefix):
    if not isinstance(value, str) or not re.fullmatch(
        prefix + "_[a-zA-Z0-9]{1,64}", value
    ):
        abort(400, "Invalid payment identity.")
    return value


def lock_registration(rid):
    event_id = db.session.query(Registration.event).filter_by(id=rid).scalar()
    e = locked(id=event_id)
    r = Registration.query.filter_by(id=rid).populate_existing().with_for_update().one()
    expire(e)
    return r


def eligible(r):
    return (
        r.status == "pending"
        and utc(r.expires) > now()
        and r.show.host.active
        and r.show.status == "published"
    )


@bp.post("/checkout")
@limiter.limit("10/minute")
def checkout():
    key, _ = credentials()
    r = lock_registration(guest().id)
    if (
        not eligible(r)
        or not r.price
        or any(a.status in ("authorized", "pending") for a in r.attempts)
    ):
        db.session.commit()
        return redirect("/booking")
    base = (
        PaymentAttempt.query.filter_by(registration=r.id, payment_id=None)
        .filter(PaymentAttempt.order_id.isnot(None))
        .first()
    )
    if not base:
        base = PaymentAttempt(registration=r.id, amount=r.price)
        db.session.add(base)
        db.session.flush()
        try:
            order = api(
                "orders", dict(amount=r.price, currency="INR", receipt=base.ref)
            )
            if (
                order.get("amount"),
                order.get("currency"),
                order.get("receipt"),
                order.get("status"),
            ) != (r.price, "INR", base.ref, "created") or not re.fullmatch(
                "order_[a-zA-Z0-9]{1,64}", str(order.get("id"))
            ):
                raise GatewayError()
            base.order_id = order["id"]
        except GatewayError:
            base.status = "failed"
            base.reason = "Order creation unavailable"
            db.session.commit()
            return redirect("/booking")
    db.session.commit()
    return render_template(
        "checkout.html", r=r, order=base.order_id, key=key, standalone=True
    )


def reconcile(base, pid, order_id):
    try:
        p = api("payments/" + pid)
    except GatewayError:
        abort(
            503, "Provider verification unavailable. Check your booking again shortly."
        )
    r = lock_registration(base.registration)
    a = PaymentAttempt.query.filter_by(payment_id=pid).first()
    if a and (a.registration != r.id or a.order_id != order_id):
        abort(409)
    if a and a.status in ("captured", "exception"):
        return a
    if not a:
        a = PaymentAttempt(
            registration=r.id, amount=r.price, payment_id=pid, order_id=order_id
        )
        db.session.add(a)
    if (
        (p.get("id"), p.get("order_id"), p.get("amount"), p.get("currency"))
        != (pid, base.order_id, r.price, "INR")
        or order_id != base.order_id
        or base.amount != r.price
    ):
        a.status = "exception"
        a.reason = "Provider identity, amount or currency mismatch"
    elif p.get("status") == "captured" and p.get("captured") is True:
        if eligible(r) and seats(r.show) <= r.show.capacity:
            a.status = "captured"
            base.status = "paid"
            confirm(r)
        else:
            a.status = "exception"
            a.reason = "Late, duplicate or ineligible capture"
    elif p.get("status") == "failed":
        a.status = "failed"
        a.reason = "Provider declined the attempt"
    elif r.status == "expired":
        a.status = "expired"
    elif a.status != "failed":
        a.status = "authorized" if p.get("status") == "authorized" else "pending"
    if a.status == "exception" and r.status == "pending":
        r.status = "exception"
        base.status = "blocked"
    db.session.flush()
    return a


@bp.post("/payment/verify")
@limiter.limit("25/minute")
def callback():
    r = guest()
    oid = identifier(request.form.get("razorpay_order_id"), "order")
    pid = identifier(request.form.get("razorpay_payment_id"), "pay")
    base = PaymentAttempt.query.filter_by(
        registration=r.id, order_id=oid, payment_id=None
    ).first_or_404()
    verify(
        credentials()[1],
        (base.order_id + "|" + pid).encode(),
        request.form.get("razorpay_signature", ""),
    )
    reconcile(base, pid, oid)
    db.session.commit()
    return redirect("/booking")


@bp.post("/webhooks/razorpay")
def webhook():
    raw = request.get_data(cache=True)
    verify(
        current_app.config["RAZORPAY_WEBHOOK_SECRET"],
        raw,
        request.headers.get("X-Razorpay-Signature", ""),
    )
    fingerprint = hashlib.sha256(raw).hexdigest()
    external = request.headers.get("X-Razorpay-Event-Id") or fingerprint

    def received():
        return WebhookReceipt.query.filter(
            db.or_(
                WebhookReceipt.external == external,
                WebhookReceipt.fingerprint == fingerprint,
            )
        ).first()

    if received():
        return "", 200
    try:
        obj = json.loads(raw)
        kind = obj["event"]
        if kind not in (
            "payment.captured",
            "payment.failed",
            "payment.authorized",
            "order.paid",
        ):
            return "", 204
        entity = obj["payload"]["payment"]["entity"]
        pid = identifier(entity["id"], "pay")
        oid = identifier(entity["order_id"], "order")
    except (KeyError, TypeError, ValueError):
        abort(400)
    base = PaymentAttempt.query.filter_by(order_id=oid, payment_id=None).first()
    if not base:
        abort(409, "Order not yet available.")
    a = reconcile(base, pid, oid)
    if received():
        return "", 200
    db.session.add(
        WebhookReceipt(
            external=external, fingerprint=fingerprint, kind=kind, attempt=a.id
        )
    )
    db.session.commit()
    return "", 200


@bp.post("/events/<int:eid>/orders/<ref>/refresh")
@role()
@limiter.limit("15/minute")
def inspect_order(eid, ref):
    """Recover a missed callback using only this organizer's stored order."""
    from .models import Event
    from flask_login import current_user

    base = (
        PaymentAttempt.query.join(Registration)
        .join(Event)
        .filter(
            Event.id == eid,
            Event.owner == current_user.id,
            PaymentAttempt.ref == ref,
            PaymentAttempt.payment_id.is_(None),
            PaymentAttempt.order_id.isnot(None),
        )
        .first_or_404()
    )
    try:
        items = api("orders/" + base.order_id + "/payments").get("items")
    except GatewayError:
        abort(503, "Unable to fetch the payment history.")
    if not isinstance(items, list):
        abort(503)
    for item in items:
        if not isinstance(item, dict) or item.get("order_id") != base.order_id:
            abort(409, "Provider returned an unrelated order.")
        reconcile(base, identifier(item.get("id"), "pay"), base.order_id)
    audit("Test order checked", base.ref)
    db.session.commit()
    flash("Payment history checked with Razorpay.")
    return redirect(f"/events/{eid}/guests")
