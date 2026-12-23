import re, json, secrets, hmac, hashlib
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from datetime import timedelta
import pytest
from test_phase1 import app, c, join, event, state
from tide import notifications, payments
from tide.models import (
    db,
    Event,
    Registration,
    PaymentAttempt,
    Ticket,
    Notification,
    WebhookReceipt,
    now,
)
from tide.tickets import issue, link


def publish(c, app, paid=False, capacity=3):
    join(c)
    assert (
        event(c, kind="paid" if paid else "free", capacity=str(capacity)).status_code
        == 302
    )
    assert state(c, "published").status_code == 302
    with app.app_context():
        return "/e/" + Event.query.one().slug


def review(c, url, email="Guest@example.org", **kwargs):
    response = c.post(
        url + "/review",
        data=dict(name="Asha", email=email, version="1", privacy="yes") | kwargs,
    )
    assert response.status_code == 200
    return re.search(rb'name="proof" value="([^"]+)"', response.data)[1].decode()


def reserve(c, url, email="guest@example.org"):
    return c.post(url + "/reserve", data=dict(proof=review(c, url, email)))


def test_free(c, app):
    url = publish(c, app)
    guest = app.test_client()
    assert reserve(guest, url).location == "/booking"
    assert b"Download QR" in guest.get("/booking").data
    assert reserve(app.test_client(), url, "GUEST@example.org").status_code == 200
    with app.app_context():
        r = Registration.query.one()
        assert (
            r.status == "confirmed"
            and r.snapshot["version"] == 1
            and not PaymentAttempt.query.count()
        )
        assert issue(r).id == Ticket.query.one().id
        assert sorted(j.kind for j in r.jobs) == ["confirmation", "retrieval", "ticket"]
        token = link(r)
    assert guest.post("/retrieve", data=dict(access=token)).data.startswith(b"\x89PNG")
    assert app.test_client().get("/booking").status_code == 404
    assert (
        guest.post("/retrieve", data=dict(access=token + "invalid")).status_code == 403
    )
    app.config["TICKET_LINK_SECONDS"] = -1
    assert guest.post("/retrieve", data=dict(access=token)).status_code == 403
    assert b"Asha" in c.get("/events/1/guests?q=asha").data


def test_validation(c, app):
    url = publish(c, app)
    fields = [
        dict(label="Course", type="dropdown", required=True, options=["BCA", "MCA"])
    ]
    assert (
        c.post(
            "/events/1/form", data=dict(version=1, fields=json.dumps(fields))
        ).status_code
        == 302
    )
    data = dict(name="Guest", email="guest@example.org", privacy="yes", version=2)
    for extra in [
        {},
        {"q0": "Other"},
        {"q0": "BCA", "unknown": 1},
        {"q0": "BCA", "privacy": ""},
    ]:
        assert c.post(url + "/review", data=data | extra).status_code == 400
    proof = review(c, url, version=2, q0="BCA")
    assert c.post(url + "/reserve", data=dict(proof=proof + "x")).status_code == 400
    with app.app_context():
        Event.query.one().price = 100
        db.session.commit()
    assert c.post(url + "/reserve", data=dict(proof=proof)).status_code == 409
    state(c, "closed")
    assert c.post(url + "/review", data=data).status_code == 409


@pytest.fixture
def gateway(c, app, monkeypatch):
    url = publish(c, app, True, 1)
    app.config.update(
        RAZORPAY_KEY_ID="rzp_test_" + secrets.token_hex(),
        RAZORPAY_KEY_SECRET=secrets.token_hex(),
        RAZORPAY_WEBHOOK_SECRET=secrets.token_hex(),
    )
    provider = dict(
        id="pay_abc",
        order_id="order_abc",
        status="captured",
        captured=True,
        amount=3005,
        currency="INR",
    )

    def api(path, data=None):
        if path == "orders":
            assert data["amount"] == 3005 and data["currency"] == "INR"
            return dict(**data, id="order_abc", status="created")
        assert path == "payments/" + provider["id"]
        return provider

    monkeypatch.setattr(payments, "api", api)
    assert reserve(c, url).status_code == 302
    assert c.post("/checkout", data={"amount": "1"}).status_code == 200
    return provider, url


def mac(secret, raw):
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def callback(c, app, signature=None, pid="pay_abc"):
    return c.post(
        "/payment/verify",
        data=dict(
            razorpay_payment_id=pid,
            razorpay_order_id="order_abc",
            razorpay_signature=signature
            or mac(app.config["RAZORPAY_KEY_SECRET"], ("order_abc|" + pid).encode()),
        ),
    )


def webhook(c, app, bad=False):
    raw = json.dumps(
        dict(
            event="payment.captured",
            payload=dict(payment=dict(entity=dict(id="pay_abc", order_id="order_abc"))),
        ),
        indent=2,
    ).encode()
    return c.post(
        "/webhooks/razorpay",
        data=raw + (b" " if bad else b""),
        content_type="application/json",
        headers={
            "X-Razorpay-Signature": mac(app.config["RAZORPAY_WEBHOOK_SECRET"], raw),
            "X-Razorpay-Event-Id": "evt1",
        },
    )


def test_capture(c, app, gateway):
    assert callback(c, app).status_code == 302
    assert callback(c, app).status_code == 302
    assert webhook(c, app).status_code == 200
    assert webhook(c, app).status_code == 200
    with app.app_context():
        assert WebhookReceipt.query.count() == Ticket.query.count() == 1
        assert Notification.query.count() == 2
    assert b"30.05" in c.get("/").data
    assert b"pay_abc" in c.get("/events/1/guests?payment=captured").data


def test_signatures(c, app, gateway):
    assert callback(c, app, "0" * 64).status_code == 400
    assert webhook(c, app, True).status_code == 400
    with app.app_context():
        assert not Ticket.query.count()
        token = link(Registration.query.one())
    assert c.post("/retrieve", data=dict(access=token)).mimetype != "image/png"


@pytest.mark.parametrize(
    "change",
    [
        dict(amount=1),
        dict(currency="USD"),
        dict(order_id="order_other"),
        dict(id="pay_wrong"),
    ],
)
def test_mismatch(c, app, gateway, change, monkeypatch):
    provider, url = gateway
    monkeypatch.setattr(payments, "api", lambda *args: provider | change)
    assert callback(c, app).status_code == 302
    with app.app_context():
        assert not Ticket.query.count()
        assert PaymentAttempt.query.filter_by(status="exception").count() == 1


def test_retry(c, app, gateway):
    provider, url = gateway
    provider.update(status="failed", captured=False)
    assert callback(c, app).status_code == 302
    assert b"Payment failed" in c.get("/booking").data
    assert c.post("/checkout").status_code == 200
    provider.update(id="pay_second", status="authorized")
    assert callback(c, app, pid="pay_second").status_code == 302
    with app.app_context():
        assert Ticket.query.count() == 0
    provider.update(status="captured", captured=True)
    assert callback(c, app, pid="pay_second").status_code == 302
    with app.app_context():
        assert (
            Ticket.query.count() == 1
            and PaymentAttempt.query.filter_by(status="failed").count() == 1
        )


def test_late(c, app, gateway):
    _, url = gateway
    other = app.test_client()
    assert reserve(other, url, "b@example.org").status_code == 409
    with app.app_context():
        Registration.query.one().expires = now() - timedelta(seconds=1)
        db.session.commit()
    assert reserve(other, url, "b@example.org").status_code == 302
    assert webhook(c, app).status_code == 200
    with app.app_context():
        assert not Ticket.query.count()
        assert Registration.query.filter_by(status="expired").count() == 1
        assert PaymentAttempt.query.filter_by(status="exception").count() == 1


def test_delivery(c, app, monkeypatch):
    url = publish(c, app)
    reserve(c, url)

    def fail(msg):
        raise OSError()

    monkeypatch.setattr(notifications, "deliver", fail)
    with app.app_context():
        notifications.process_one()
        job = Notification.query.filter_by(status="retry").one()
        assert job.tries == 1 and Ticket.query.count() == 1
        job.due = now()
        db.session.commit()
        sent = []
        monkeypatch.setattr(notifications, "deliver", sent.append)
        notifications.process_one()
        assert (
            job.status == "sent"
            and "/retrieve#" in sent[0].get_body(("plain",)).get_content()
        )


def test_isolation_phase2(c, app):
    url = publish(c, app)
    reserve(c, url)
    with app.app_context():
        ref = Registration.query.one().ref
    other = app.test_client()
    join(other, "other")
    assert other.get("/events/1/guests").status_code == 404
    assert other.post("/events/1/guests/" + ref + "/resend").status_code == 404
    assert c.post("/events/1/guests/" + ref + "/resend").status_code == 302


def test_last_seat(app, c):
    url = publish(c, app, capacity=1)
    barrier = Barrier(2)

    def compete(i):
        client = app.test_client()
        proof = review(client, url, f"g{i}@example.org")
        barrier.wait(timeout=5)
        return client.post(url + "/reserve", data=dict(proof=proof)).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(compete, [1, 2])) == [302, 409]
    with app.app_context():
        assert Ticket.query.count() == 1


def test_owner_reconcile(c, app, gateway, monkeypatch):
    provider, _ = gateway
    with app.app_context():
        path = "/events/1/orders/" + PaymentAttempt.query.one().ref + "/refresh"
    stranger = app.test_client()
    join(stranger, "outsider")
    assert stranger.post(path).status_code == 404
    monkeypatch.setattr(
        payments,
        "api",
        lambda path: dict(items=[provider]) if path.startswith("orders/") else provider,
    )
    assert c.post(path).status_code == 302
    with app.app_context():
        assert Ticket.query.count() == 1


def test_testmode_guard(c, app, gateway):
    app.config["RAZORPAY_KEY_ID"] = "rzp_live_" + secrets.token_hex()
    assert c.post("/checkout").status_code == 503


def test_guest_with_csrf(app, c):
    url = publish(c, app)
    app.config["WTF_CSRF_ENABLED"] = True
    guest = app.test_client()

    def extract(page, key):
        return re.search(('name="' + key + '" value="([^"]+)"').encode(), page.data)[
            1
        ].decode()

    page = guest.get(url)
    csrf = extract(page, "csrf_token")
    data = dict(
        privacy="yes",
        name="Guest",
        email="guest@example.org",
        version=extract(page, "version"),
    )
    assert guest.post(url + "/review", data=data).status_code == 400
    reviewed = guest.post(url + "/review", data=data | dict(csrf_token=csrf))
    result = guest.post(
        url + "/reserve",
        data=dict(proof=extract(reviewed, "proof"), csrf_token=csrf),
        follow_redirects=True,
    )
    assert (
        guest.post(
            "/retrieve", data=dict(access=extract(result, "access"), csrf_token=csrf)
        ).mimetype
        == "image/png"
    )


def test_worker_and_retrieval(c, app, monkeypatch):
    url = publish(c, app)
    reserve(c, url)
    messages = []
    monkeypatch.setattr(notifications, "deliver", messages.append)
    result = app.test_cli_runner().invoke(args=["worker", "--once"])
    assert result.exit_code == 0 and len(messages) == 2
    token = (
        messages[1].get_body(("plain",)).get_content().split("/retrieve#")[1].strip()
    )
    assert (
        app.test_client()
        .post("/retrieve", data=dict(access=token))
        .data.startswith(b"\x89PNG")
    )


def test_wait_for_capture(app, c, gateway):
    provider, url = gateway
    provider.update(status="authorized", captured=False)
    assert callback(c, app).status_code == 302
    assert c.post("/checkout").location == "/booking"
    assert b"Do not pay again" in c.get("/booking").data
    provider.update(status="captured", captured=True)
    assert webhook(c, app).status_code == 200
    with app.app_context():
        assert Ticket.query.count() == 1


def test_persistent_failures_are_capped(c, app, monkeypatch):
    url = publish(c, app)
    reserve(c, url)

    def fail(msg):
        raise OSError()

    monkeypatch.setattr(notifications, "deliver", fail)
    with app.app_context():
        for i in range(5):
            job = Notification.query.order_by(Notification.id).first()
            job.due = now()
            db.session.commit()
            assert notifications.process_one()
        assert job.status == "failed" and job.tries == 5
        assert Ticket.query.count() == 1


def test_payment_http_contract(c, app, monkeypatch):
    url = publish(c, app, True)
    app.config.update(
        RAZORPAY_KEY_ID="rzp_test_" + secrets.token_hex(),
        RAZORPAY_KEY_SECRET=secrets.token_hex(),
    )
    assert reserve(c, url).status_code == 302

    def transport(method, url, auth, json, timeout, allow_redirects):
        assert auth == (
            app.config["RAZORPAY_KEY_ID"],
            app.config["RAZORPAY_KEY_SECRET"],
        )
        assert not allow_redirects and timeout
        assert url.startswith("https://api.razorpay.com/v1/")

        class Response:
            status_code = 200

            def json(self):
                if method == "POST":
                    assert url.endswith("/orders") and json["amount"] == 3005
                    return dict(json, id="order_abc", status="created")
                assert method == "GET" and url.endswith("/payments/pay_abc")
                return dict(
                    id="pay_abc",
                    order_id="order_abc",
                    amount=3005,
                    currency="INR",
                    status="captured",
                    captured=True,
                )

        return Response()

    monkeypatch.setattr(payments.requests, "request", transport)
    assert c.post("/checkout").status_code == 200
    assert callback(c, app).status_code == 302
    with app.app_context():
        assert Ticket.query.count() == 1


def test_delivery_options(c, app, monkeypatch):
    from test_phase3 import decode

    url = publish(c, app)
    guest = app.test_client()

    def instant(client):
        return client.post(
            url + "/reserve", data=dict(proof=review(client, url), delivery="instant")
        )

    assert instant(guest).location == "/booking"
    assert instant(guest).location == "/booking"
    other = app.test_client()
    assert b"Manual entry code" in instant(other).data
    assert other.post(url + "/recover", data=dict(token="bad")).status_code == 403
    with app.app_context():
        assert Notification.query.count() == 1
        token = decode(Ticket.query.one().pdf)
    assert other.post(url + "/recover", data=dict(token=token)).location == "/booking"
    assert other.post("/booking/email").location == "/booking"
    out = []
    monkeypatch.setattr(notifications, "deliver", out.append)
    app.test_cli_runner().invoke(args=["worker", "--once"])
    assert decode(next(out[-1].iter_attachments()).get_payload(decode=True)) == token
