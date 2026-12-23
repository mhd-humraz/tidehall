import os, io, json, secrets
from datetime import timedelta
import pytest
from PIL import Image
from flask_migrate import upgrade
from tide import create_app, notifications
from tide.models import db, User, Event, Reset, Audit, now
from tide.services import hashed


@pytest.fixture
def app(tmp_path):
    uri = os.getenv("TEST_DATABASE_URL", "sqlite://")
    if uri != "sqlite://" and not uri.endswith("_test"):
        raise RuntimeError("Use an isolated database ending in _test")
    if uri == "sqlite://":
        uri = "sqlite:///" + str(tmp_path / "tests.db")
    app = create_app(
        dict(
            TESTING=True,
            SECRET_KEY=secrets.token_hex(32),
            SQLALCHEMY_DATABASE_URI=uri,
            WTF_CSRF_ENABLED=False,
            RATELIMIT_ENABLED=False,
            SESSION_COOKIE_SECURE=False,
        )
    )
    with app.app_context():
        assert not db.inspect(db.engine).get_table_names()
        upgrade()
    yield app
    with app.app_context():
        db.drop_all()
        with db.engine.begin() as conn:
            conn.exec_driver_sql("DROP TABLE alembic_version")


@pytest.fixture
def c(app):
    return app.test_client()


def join(c, name="one"):
    data = dict(
        name=name, email=name + "@example.org", password=secrets.token_urlsafe(20)
    )
    assert c.post("/signup", data=data).status_code == 302
    assert c.post("/login", data=data).status_code == 302
    return data


def event(c, **changes):
    data = dict(
        name="Winter summit",
        description="<script>bad()</script>",
        mode="physical",
        venue="Kochi",
        zone="Asia/Kolkata",
        start="2090-01-01T10:00",
        end="2090-01-01T15:00",
        opens="2025-01-01T10:00",
        closes="2090-01-01T09:00",
        capacity="100",
        kind="paid",
        price="30.05",
    )
    return c.post("/events/new", data=data | changes)


def state(c, status):
    return c.post("/events/1/state", data={"status": status})


def test_auth(c, app):
    for path in ["/login", "/signup", "/forgot", "/reset"]:
        assert c.get(path).status_code == 200
    data = join(c)
    assert c.get("/admin").status_code == 403
    assert c.get("/profile").status_code == 200
    assert (
        c.post("/signup", data=data | dict(email=data["email"].upper())).status_code
        == 409
    )
    with app.app_context():
        assert User.query.one().password != data["password"]
    c.post("/logout")
    assert c.get("/").status_code == 302
    assert (
        c.post("/login", data=data | dict(password=secrets.token_hex())).status_code
        == 401
    )


def test_reset(app, c, monkeypatch):
    tokens = []
    monkeypatch.setattr(
        notifications, "send_reset", lambda address, token: tokens.append(token)
    )
    data = join(c)
    other = app.test_client()
    other.post("/forgot", data=data)
    with app.app_context():
        assert notifications.process_one()
    with app.app_context():
        Reset.query.one().expires = now() - timedelta(seconds=1)
        db.session.commit()
    new = dict(password=secrets.token_urlsafe(24))
    assert other.post("/reset", data=new | dict(token=tokens[0])).status_code == 400
    other.post("/forgot", data=data)
    with app.app_context():
        assert notifications.process_one()
    payload = new | dict(token=tokens[-1])
    assert other.post("/reset", data=payload).status_code == 302
    assert other.post("/reset", data=payload).status_code == 400
    assert c.get("/").status_code == 302
    assert c.post("/login", data=data | new).status_code == 302


def test_publish(c, app):
    join(c)
    for changes in [
        dict(price="0"),
        dict(price="1.123"),
        dict(capacity="0"),
        dict(zone="invalid"),
        dict(end="2020-01-01T00:00"),
    ]:
        assert event(c, **changes).status_code == 400
    assert event(c).status_code == 302
    for path in [
        "/",
        "/events/new",
        "/events/1",
        "/events/1/edit",
        "/events/1/brand",
        "/events/1/form",
    ]:
        assert c.get(path).status_code == 200
    with app.app_context():
        e = Event.query.one()
        assert e.price == 3005 and e.start.hour == 4
        url = "/e/" + e.slug
    guest = app.test_client()
    assert guest.get(url).status_code == 404
    assert state(c, "published").status_code == 302
    page = guest.get(url)
    assert (
        page.status_code == 200
        and b"data-schema" in page.data
        and b"<script>bad" not in page.data
    )
    assert guest.post(url).status_code == 405
    assert state(c, "closed").status_code == 302
    assert b"data-schema" not in guest.get(url).data
    assert state(c, "completed").status_code == 409
    with app.app_context():
        e = Event.query.one()
        e.end = now() - timedelta(days=1)
        e.start = e.end - timedelta(hours=1)
        e.closes = e.start
        e.opens = e.start - timedelta(days=1)
        db.session.commit()
    assert state(c, "completed").status_code == 302
    assert state(c, "canceled").status_code == 409


def test_forms(c, app):
    join(c)
    event(c)

    def save(fields):
        return c.post(
            "/events/1/form", data=dict(fields=json.dumps(fields), version=1)
        ).status_code

    f = dict(label="Track", type="dropdown", required=True, options=["A", "B"])
    for bad in [
        dict(options=[]),
        dict(label="Email"),
        dict(type="html"),
        dict(options=["A", "a"]),
        dict(required="yes"),
    ]:
        assert save([f | bad]) == 400
    assert save([f]) == 302
    assert save([]) == 409
    with app.app_context():
        latest, old = Event.query.one().schemas
        assert latest.fields == [f] and old.fields == []


def test_brand(c, app):
    join(c)
    event(c)

    def upload(buf):
        return c.post(
            "/events/1/brand",
            data=dict(
                primary_color="#abcdef", accent="#000000", logo=(buf, "logo.png")
            ),
        )

    assert upload(io.BytesIO(b"<svg/>")).status_code == 400
    buf = io.BytesIO()
    Image.new("RGB", (50, 50)).save(buf, "PNG")
    buf.seek(0)
    assert upload(buf).status_code == 302
    with app.app_context():
        slug = Event.query.one().slug
    guest = app.test_client()
    path = "/media/" + slug + "/logo"
    assert guest.get(path).status_code == 404
    state(c, "published")
    assert guest.get(path).mimetype == "image/png"
    state(c, "canceled")
    assert b"data-schema" not in guest.get("/e/" + slug).data


def test_isolation(c, app):
    join(c)
    event(c)
    other = app.test_client()
    join(other, "two")
    assert b"Winter summit" not in other.get("/").data
    assert other.get("/events/1").status_code == 404
    for action in ["edit", "form", "brand", "state"]:
        assert other.post("/events/1/" + action).status_code == 404
    assert other.post("/admin/1/suspend").status_code == 403


def test_suspend(c, app):
    data = join(c)
    event(c)
    state(c, "published")
    password = secrets.token_urlsafe(22)
    with app.app_context():
        url = "/e/" + Event.query.one().slug
        db.session.add(
            User(email="admin@example.org", password=hashed(password), role="admin")
        )
        db.session.commit()
    admin = app.test_client()
    admin.post("/login", data=dict(email="admin@example.org", password=password))
    assert admin.get("/admin").status_code == 200
    assert admin.post("/admin/1/suspend", data=dict(reason="Review")).status_code == 302
    assert c.get("/events/1").status_code == 302 and c.get(url).status_code == 404
    assert c.post("/login", data=data).status_code == 401
    admin.post("/admin/1/activate", data=dict(reason="Resolved"))
    assert c.get("/").status_code == 302
    assert c.post("/login", data=data).status_code == 302
    with app.app_context():
        assert Audit.query.filter_by(action="suspend").one().reason == "Review"


def test_csrf(app, c):
    app.config["WTF_CSRF_ENABLED"] = True
    assert c.post("/signup").status_code == 400


def test_real_csrf_flow(app, c):
    import re

    app.config["WTF_CSRF_ENABLED"] = True

    def post(path, data, source=None):
        html = c.get(source or path).data
        token = re.search(rb'name="csrf_token" value="([^"]+)"', html)[1].decode()
        response = c.post(path, data=data | dict(csrf_token=token))
        assert response.status_code == 302

    credentials = dict(
        name="Studio", email="host@example.org", password=secrets.token_urlsafe(24)
    )
    post("/signup", credentials)
    post("/login", credentials)
    post(
        "/events/new",
        dict(
            name="Conference",
            description="Talks",
            mode="online",
            venue="https://example.org",
            zone="UTC",
            start="2090-03-01T10:00",
            end="2090-03-01T15:00",
            opens="2026-01-01T00:00",
            closes="2090-03-01T09:00",
            capacity=50,
            kind="free",
        ),
    )
    post("/events/1/brand", dict(primary_color="#112233", accent="#abcdef"))
    post(
        "/events/1/form",
        dict(
            version=1,
            fields=json.dumps(
                [dict(label="City", type="short", options=[], required=False)]
            ),
        ),
    )
    post("/events/1/state", dict(status="published"), "/events/1")
    link = re.search(rb"/e/[a-zA-Z0-9_-]+", c.get("/events/1").data)[0]
    page = app.test_client().get(link.decode()).data
    assert b"City" in page and b"#112233" in page and b"Free" in page
