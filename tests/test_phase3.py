import csv, io, hashlib, re, secrets
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest
import pymupdf
from PIL import Image
import zxingcpp
from test_phase1 import app, c, join, event, state
from test_phase2 import reserve, gateway, callback
from tide.models import (
    db,
    Registration,
    Attendance,
    Ticket,
    Event,
    User,
    Audit,
    PaymentAttempt,
    now,
)
from tide.attendance import metrics, safe_cell


def decode(pdf):
    qr = zxingcpp.read_barcode(Image.open(io.BytesIO(pdf)))
    assert qr
    return qr.text


def begin(e, ended=False):
    e.start = now() - timedelta(hours=3)
    e.end = now() + timedelta(hours=-1 if ended else 1)
    e.opens = e.start - timedelta(days=1)
    e.closes = e.start
    db.session.commit()


@pytest.fixture
def desk(c, app):
    creds = join(c)
    event(c, kind="free")
    state(c, "published")
    with app.app_context():
        url = "/e/" + Event.query.one().slug
    for address in ["a@example.org", "b@example.org"]:
        assert reserve(app.test_client(), url, address).status_code == 302
    with app.app_context():
        r = Registration.query.order_by(Registration.id).first()
        begin(r.show)
        token = decode(r.ticket.pdf)
        assert hashlib.sha256(token.encode()).hexdigest() == r.ticket.qr_hash
        return token, creds, r.ref


def scan(c, token, eid=1):
    return c.post(f"/events/{eid}/check-in", data=dict(token=token))


def test_entry(c, app, desk):
    token, _, ref = desk
    assert b"Camera" in c.get("/events/1/scanner").data
    assert b"Not checked in" in c.get("/events/1/participants").data
    result = scan(c, token).json
    assert (
        result["result"] == "admitted"
        and result["name"] == "Asha"
        and "email" not in result
    )
    assert scan(c, token).json["result"] == "duplicate"
    assert c.post("/events/1/tickets/" + ref + "/revoke").status_code == 409
    with app.app_context():
        a = Attendance.query.one()
        assert a.participant.ref == ref and a.organizer == a.show.owner
        assert a.created == a.participant.ticket.used_at
        assert [
            x.action
            for x in Audit.query.filter(Audit.action.like("Check-in%")).order_by(
                Audit.id
            )
        ] == ["Check-in admitted", "Check-in duplicate"]
        assert not Audit.query.filter_by(reason=token).count()
    assert b"50.0%" in c.get("/").data
    roster = c.get("/events/1/participants?status=attended")
    assert (
        b"50.0%" in roster.data
        and b"a@example.org" in roster.data
        and b"b@example.org" not in roster.data
    )
    assert (
        b"b@example.org"
        in c.get("/events/1/participants?status=waiting&q=b%40example.org").data
    )


def test_race(c, app, desk):
    token, creds, _ = desk
    other = app.test_client()
    other.post("/login", data=creds)
    barrier = Barrier(2)

    def run(client):
        barrier.wait(timeout=5)
        return scan(client, token).json["result"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(run, [c, other])) == ["admitted", "duplicate"]
    with app.app_context():
        assert (
            Attendance.query.count() == 1
            and Ticket.query.filter(Ticket.used_at.isnot(None)).count() == 1
        )


def test_wrong_invalid_revoked(c, app, desk):
    token, _, ref = desk
    event(c, kind="free")
    with app.app_context():
        e = db.session.get(Event, 2)
        e.status = "published"
        begin(e)
    assert scan(c, token, 2).json == {"result": "wrong_event"}
    for value in ["", secrets.token_urlsafe(32), ref, "not-a-token"]:
        assert scan(c, value).json == {"result": "invalid"}
    assert c.post("/events/1/tickets/" + ref + "/revoke").status_code == 302
    assert scan(c, token).json == {"result": "revoked"}
    with app.app_context():
        assert not Attendance.query.count()


def test_unpaid(c, app, gateway):
    assert callback(c, app).status_code == 302
    with app.app_context():
        r = Registration.query.one()
        begin(r.show)
        token = decode(r.ticket.pdf)
        a = PaymentAttempt.query.filter_by(status="captured").one()
        a.status = "authorized"
        db.session.commit()
    assert scan(c, token).json["result"] == "unpaid"
    with app.app_context():
        a = PaymentAttempt.query.filter_by(status="authorized").one()
        a.status = "captured"
        db.session.commit()
    assert scan(c, token).json["result"] == "admitted"


def test_unconfirmed(c, app, desk):
    with app.app_context():
        db.session.get(Registration, 1).status = "expired"
        db.session.commit()
    assert scan(c, desk[0]).json == {"result": "unconfirmed"}


def test_lifecycle(c, app, desk):
    token, _, _ = desk
    with app.app_context():
        e = Event.query.one()
        e.start = now() + timedelta(minutes=10)
        db.session.commit()
    assert scan(c, token).json["result"] == "inactive"
    state(c, "closed")
    assert state(c, "completed").status_code == 409
    assert c.get("/events/1/reports/absent.csv").status_code == 409
    with app.app_context():
        begin(Event.query.one(), True)
    assert scan(c, token).json["result"] == "admitted"
    assert state(c, "completed").status_code == 302
    assert scan(c, token).json["result"] == "inactive"
    page = c.get("/events/1/participants?status=absent")
    assert (
        b"Absent" in page.data
        and b"b@example.org" in page.data
        and b"a@example.org" not in page.data
    )
    assert b"b@example.org" in c.get("/events/1/reports/absent.csv").data


def test_cancellation_suspension(c, app, desk):
    state(c, "canceled")
    assert scan(c, desk[0]).json["result"] == "inactive"
    with app.app_context():
        u = User.query.one()
        u.active = False
        u.generation += 1
        db.session.commit()
    assert scan(c, desk[0]).status_code == 302
    with app.app_context():
        assert Attendance.query.count() == 0


def test_isolation(c, app, desk):
    token, _, ref = desk
    other = app.test_client()
    assert scan(other, token).status_code == 302
    join(other, "second")
    for path in ["scanner", "participants"] + [
        "reports/" + x + ".csv"
        for x in ["registrations", "confirmed", "attendance", "attended", "absent"]
    ]:
        assert other.get("/events/1/" + path).status_code == 404
    assert scan(other, token).status_code == 404
    assert other.post("/events/1/tickets/" + ref + "/revoke").status_code == 404
    event(other, kind="free")
    with app.app_context():
        e = db.session.get(Event, 2)
        e.status = "published"
        begin(e)
    assert scan(other, token, 2).json == {"result": "invalid"}
    assert b"N/A" in other.get("/events/2/participants").data
    assert b"a@example.org" not in other.get("/events/2/reports/registrations.csv").data


def test_csv(c, app, desk):
    with app.app_context():
        db.session.get(Registration, 1).name = "  =SUM(2,3)"
        db.session.commit()
    scan(c, desk[0])
    for kind, count in [
        ("registrations", 2),
        ("confirmed", 2),
        ("attendance", 1),
        ("attended", 1),
    ]:
        resp = c.get("/events/1/reports/" + kind + ".csv")
        assert resp.mimetype == "text/csv" and desk[0].encode() not in resp.data
        rows = list(csv.DictReader(io.StringIO(resp.data.decode("utf-8-sig"))))
        assert len(rows) == count and rows[0]["Name"].startswith("'")
    for raw in ["@foo", "+1", "-3", "\tSUM", "\nfoo", "＝1", "  =1"]:
        assert safe_cell(raw).startswith("'")


def test_scanner_csrf(c, app, desk):
    app.config["WTF_CSRF_ENABLED"] = True
    assert scan(c, desk[0]).status_code == 400
    page = c.get("/events/1/scanner")
    csrf = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)[1].decode()
    assert (
        c.post("/events/1/check-in", data=dict(token=desk[0], csrf_token=csrf)).json[
            "result"
        ]
        == "admitted"
    )


def test_registration_after_close(c, app, desk):
    with app.app_context():
        url = "/e/" + Event.query.one().slug
    state(c, "closed")
    assert app.test_client().post(url + "/review").status_code == 409
    assert scan(c, desk[0]).json["result"] == "admitted"


def test_empty_rate_and_pagination(c, app):
    join(c)
    event(c, kind="free")
    state(c, "published")
    assert b"N/A" in c.get("/").data
    with app.app_context():
        e = Event.query.one()
        for n in range(26):
            db.session.add(
                Registration(
                    name=f"Guest {n}",
                    email=f"guest{n}@example.org",
                    event=e.id,
                    schema_id=e.schemas[0].id,
                    snapshot={},
                    answers={},
                    status="expired",
                    price=0,
                )
            )
        db.session.commit()
    page = c.get("/events/1/participants?status=expired&page=2")
    assert page.status_code == 200 and b"guest0@example.org" in page.data
    assert b"guest1@example.org" not in page.data


def test_manual_code(app, c, desk):
    with app.app_context():
        t = db.session.get(Ticket, 1)
        code = t.manual_code
        assert (
            re.fullmatch("[A-Z0-9]{8}", code)
            and not code.isalpha()
            and not code.isdigit()
        )
    assert scan(c, code.lower()).json["result"] == "admitted"
    assert scan(c, desk[0]).json["result"] == "duplicate"
