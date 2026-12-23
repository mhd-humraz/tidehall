import io, pytest
from PIL import Image
from test_phase1 import app, c, join, state
from test_phase3 import desk, scan, begin
from tide import certificates, notifications
from tide.models import db, Award, Registration, Event, Notification, now
from tide.tickets import sign
from tide.demo import populate

P = "/events/1/certificates"
settings = dict(x=50, y=50, size=34, color="#223344", enabled="on", action="save")


def complete(app, c, desk):
    assert c.post(P, data=settings).status_code == 302
    assert scan(c, desk[0]).json["result"] == "admitted"
    state(c, "closed")
    with app.app_context():
        begin(Event.query.one(), True)
    assert state(c, "completed").status_code == 302


def test_lifecycle(app, c, desk, monkeypatch):
    complete(app, c, desk)
    assert c.post(P, data=dict(action="batch")).status_code == 302
    sent = []
    monkeypatch.setattr(notifications, "deliver", sent.append)
    with app.app_context():
        assert certificates.process_award()
        a = Award.query.one()
        pdf = a.pdf
        ref = a.ref
        assert pdf.startswith(b"%PDF")
        while notifications.process_one():
            pass
        assert (
            Notification.query.filter_by(kind="certificate", status="sent").count() == 1
        )
    token = (
        next(m for m in sent if "certificate" in m["Subject"])
        .get_body(("plain",))
        .get_content()
        .split("/certificate/retrieve#")[1]
        .strip()
    )
    guest = app.test_client()
    assert guest.post("/certificate/retrieve", data=dict(access=token)).data == pdf
    assert (
        guest.post("/certificate/retrieve", data=dict(access="invalid")).status_code
        == 403
    )
    assert c.post(P, data=settings | dict(size=50)).status_code == 302
    assert c.get(P).status_code == 200
    path = "/events/1/award/" + ref + "/"
    assert c.post(path + "download").data == pdf
    assert c.post(path + "resend").status_code == 302
    assert c.post(path + "resend").status_code == 409
    join(guest, "second")
    for act in ["download", "resend", "retry"]:
        assert guest.post(path + act).status_code == 404
    with app.app_context():
        assert Award.query.one().layout.version == 1
    app.config["TICKET_LINK_SECONDS"] = -1
    assert (
        guest.post("/certificate/retrieve", data=dict(access=token)).status_code == 403
    )


def test_template(app, c, desk):
    assert c.get(P).status_code == 200
    assert c.post(P, data=settings | dict(action="sample")).data.startswith(b"%PDF")
    assert (
        c.post(
            P, data=settings | dict(background=(io.BytesIO(b"<script>"), "x.png"))
        ).status_code
        == 400
    )
    assert c.post(P, data=settings | dict(x="-10")).status_code == 400
    buf = io.BytesIO()
    Image.new("RGB", (90, 60)).save(buf, "PNG")
    buf.seek(0)
    assert c.post(P, data=settings | dict(background=(buf, "x.png"))).status_code == 302
    other = app.test_client()
    join(other, "second")
    assert other.get("/events/1/template").status_code == 404
    assert c.get("/events/1/template").mimetype == "image/png"
    assert (
        c.post(P, data=settings | dict(action="sample")).mimetype == "application/pdf"
    )


def test_retry(app, c, desk, monkeypatch):
    complete(app, c, desk)
    with app.app_context():
        a = Award.query.one()
        a.tries = 4
        ref = a.ref
        db.session.commit()
        with monkeypatch.context() as m:
            m.setattr(certificates, "render_pdf", lambda *args: 1 / 0)
            certificates.process_award()
            assert a.status == "failed"
    assert c.post("/events/1/award/" + ref + "/retry").status_code == 302
    with app.app_context():
        certificates.process_award()
        assert Award.query.one().status == "issued"


@pytest.mark.parametrize("change", ["disabled", "unpaid", "unconfirmed"])
def test_ineligible(app, c, desk, change):
    complete(app, c, desk)
    with app.app_context():
        r = Award.query.one().guest
        if change == "disabled":
            r.show.certificates = False
        if change == "unpaid":
            r.price = 500
        if change == "unconfirmed":
            r.status = "expired"
        db.session.commit()
        certificates.process_award()
        assert not Award.query.one().pdf


def test_restart(app):
    from tide import create_app

    with app.app_context():
        populate()
    second = create_app(dict(app.config))
    with second.app_context():
        assert certificates.process_award()
        assert Award.query.one().pdf


def test_integrated(app, c, monkeypatch):
    from test_phase1 import event
    from test_phase2 import review
    from test_phase3 import decode
    import json

    sent = []
    monkeypatch.setattr(notifications, "deliver", sent.append)
    join(c)
    assert event(c, kind="free", certificates="on").status_code == 302
    fields = [dict(type="short", label="Course", required=True, options=[])]
    assert (
        c.post(
            "/events/1/form", data=dict(version=1, fields=json.dumps(fields))
        ).status_code
        == 302
    )
    assert (
        c.post(
            "/events/1/brand", data=dict(primary_color="#213456", accent="#ffdc01")
        ).status_code
        == 302
    )
    state(c, "published")
    with app.app_context():
        url = "/e/" + Event.query.one().slug
    guest = app.test_client()
    proof = review(guest, url, version=2, q0="BCA")
    assert guest.post(url + "/reserve", data=dict(proof=proof)).status_code == 302
    runner = app.test_cli_runner()
    assert runner.invoke(args=["worker", "--once"]).exit_code == 0
    link = sent[-1].get_body(("plain",)).get_content().split("/retrieve#")[1].strip()
    token = decode(guest.post("/retrieve", data=dict(access=link)).data)
    with app.app_context():
        begin(Event.query.one(), True)
    assert scan(c, token).json["result"] == "admitted"
    state(c, "closed")
    state(c, "completed")
    assert runner.invoke(args=["worker", "--once"]).exit_code == 0
    assert (
        len(sent) == 3
        and "/certificate/retrieve#" in sent[-1].get_body(("plain",)).get_content()
    )


def test_gateway_outage(c, app, monkeypatch):
    from test_phase2 import publish, reserve
    from tide import payments
    import secrets

    url = publish(c, app, True)
    reserve(c, url)
    app.config.update(
        RAZORPAY_KEY_ID="rzp_test_" + secrets.token_hex(),
        RAZORPAY_KEY_SECRET=secrets.token_hex(),
    )

    def outage(*args):
        raise payments.GatewayError()

    monkeypatch.setattr(payments, "api", outage)
    assert c.post("/checkout").status_code == 302
    with app.app_context():
        r = Registration.query.one()
        assert not r.ticket and r.attempts[0].status == "failed"


def test_page_contracts(c, app):
    import re

    with app.app_context():
        accounts = populate()
    c.post("/login", data=dict(zip(("email", "password"), accounts[1])))
    for path in [
        "/",
        "/profile",
        "/events/new",
        "/events/1",
        "/events/1/certificates",
        "/events/1/guests",
        "/events/1/participants",
        "/events/1/scanner",
        "/events/2/edit",
        "/events/2/form",
        "/events/2/brand",
    ]:
        page = c.get(path)
        assert (
            page.status_code == 200
            and b"width=device-width" in page.data
            and b"Skip to content" in page.data
        )
        for link in re.findall(rb'(?:href|src)="(/[^"]*)"', page.data):
            assert c.get(link.decode()).status_code in (200, 302), link
