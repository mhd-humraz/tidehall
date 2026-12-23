"""Disposable test-client benchmark and SQLite recovery drill."""

import tempfile, secrets, sqlite3, time, hashlib, statistics, os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from flask_migrate import upgrade
from tide import create_app
from tide.models import db, Event, Ticket, Registration, Attendance
from tide.demo import populate
from tide.tickets import issue
from datetime import timedelta
from tide.models import now

with tempfile.TemporaryDirectory() as root:
    path = root + "/source.db"
    app = create_app(
        dict(
            SECRET_KEY=secrets.token_hex(),
            SQLALCHEMY_DATABASE_URI="sqlite:///" + path,
            SESSION_COOKIE_SECURE=False,
            RATELIMIT_ENABLED=False,
            TESTING=True,
        )
    )
    with app.app_context():
        upgrade()
        accounts = populate(999)
        e = db.session.get(Event, 1)
        e.status = "published"
        e.end = now() + timedelta(hours=5)
        slug = e.slug
        tokens = [secrets.token_urlsafe(32) for _ in range(90)]
        for i, token in enumerate(tokens):
            db.session.get(Ticket, i + 2).qr_hash = hashlib.sha256(
                token.encode()
            ).hexdigest()
        db.session.commit()
        print("Registrations", Registration.query.count())
    import re

    clients = []
    for i in range(30):
        c = app.test_client()
        with c.session_transaction() as s:
            s["_user_id"] = "2.1"
            s["_fresh"] = True
        csrf = re.search(
            rb'name="csrf_token" value="([^"]+)"', c.get("/events/1/scanner").data
        )[1].decode()
        clients.append((c, csrf))
    barrier = Barrier(30)

    def run(i):
        c, csrf = clients[i]
        results = []
        for j in range(3):
            row = []
            for url in ["/e/" + slug, "/events/1", "/events/1/check-in"]:
                barrier.wait(30)
                begin = time.perf_counter()
                r = (
                    c.post(url, data=dict(csrf_token=csrf, token=tokens[j * 30 + i]))
                    if url.endswith("check-in")
                    else c.get(url)
                )
                row.append(time.perf_counter() - begin)
                assert r.status_code == 200 and (
                    not r.is_json or r.json["result"] == "admitted"
                )
            results.append(row)
        return results

    with ThreadPoolExecutor(max_workers=30) as pool:
        rows = sum(pool.map(run, range(30)), [])
    print(
        "p95 ms public detail scan",
        [round(sorted(col)[85] * 1000, 2) for col in zip(*rows)],
    )
    with app.app_context():
        db.engine.dispose()
    begin = time.perf_counter()
    for src, dst in [("source", "backup"), ("backup", "restore")]:
        a = sqlite3.connect(root + "/" + src + ".db")
        b = sqlite3.connect(root + "/" + dst + ".db")
        a.backup(b)
        for table in ["registration", "ticket", "attendance", "award", "layout"]:
            assert (
                a.execute("select * from " + table + " order by id").fetchall()
                == b.execute("select * from " + table + " order by id").fetchall()
            )
        assert b.execute("pragma integrity_check").fetchone() == ("ok",)
        a.close()
        b.close()
    print("backup + restore verified seconds", round(time.perf_counter() - begin, 3))
