"""Fictitious data only. No outbound messages or gateway calls."""

import click, secrets
from datetime import timedelta
from flask.cli import with_appcontext
from .models import (
    db,
    User,
    Profile,
    Event,
    Branding,
    FormSchema,
    Registration,
    PaymentAttempt,
    Attendance,
    Layout,
    now,
)
from .tickets import issue
from .services import hashed
from .certificates import enqueue


def populate(count=3):
    if User.query.count():
        raise click.ClickException("Use an empty demonstration database.")
    accounts = []
    for name in ["admin", "studio", "club"]:
        password = secrets.token_urlsafe(16)
        u = User(
            email=name + "@example.org",
            password=hashed(password),
            role="admin" if not accounts else "organizer",
            profile=Profile(name=name.title()),
        )
        db.session.add(u)
        db.session.flush()
        accounts.append((u, password))
    start = now()
    for i, (name, status, fee) in enumerate(
        [
            ("Design Lab", "completed", 0),
            ("Code Fair", "published", 5000),
            ("Campus Meetup", "canceled", 0),
            ("Open studio", "published", 0),
        ]
    ):
        e = Event(
            name=name,
            owner=accounts[2 if i == 2 else 1][0].id,
            slug=secrets.token_urlsafe(18),
            description="Student demonstration event",
            mode="physical",
            venue="Hall A",
            zone="Asia/Kolkata",
            start=start - timedelta(hours=4),
            end=start + timedelta(hours=4 if i else -1),
            opens=start - timedelta(days=2),
            closes=start + timedelta(hours=2 if i else -2),
            capacity=max(100, count + 10),
            price=fee,
            certificates=True,
            status=status,
            brand=Branding(),
            schemas=[FormSchema(version=1, fields=[])],
        )
        db.session.add(e)
        db.session.flush()
        db.session.add(
            Layout(event=e.id, version=1, x=50, y=50, size=34, color="#136455")
        )
        if i > 1:
            continue
        for n in range(1 if fee else count):
            r = Registration(
                event=e.id,
                schema_id=e.schemas[0].id,
                snapshot={"version": 1, "fields": []},
                answers={},
                name=f"Student {n+1}",
                email=f"student{n+1}@example.org",
                price=fee,
                status="expired" if fee else "confirmed",
                confirmed=None if fee else start - timedelta(hours=5),
                expires=start - timedelta(hours=3),
            )
            db.session.add(r)
            db.session.flush()
            if fee:
                db.session.add(
                    PaymentAttempt(
                        registration=r.id,
                        amount=fee,
                        status="failed",
                        reason="Demo fixture",
                    )
                )
            else:
                t = issue(r)
                if n == 0:
                    t.used_at = start - timedelta(hours=2)
                    db.session.add(
                        Attendance(
                            event=e.id,
                            registration=r.id,
                            organizer=e.owner,
                            created=t.used_at,
                        )
                    )
        enqueue(e)
    db.session.commit()
    return [(u.email, p) for u, p in accounts]


@click.command("seed-demo")
@click.option("--confirm-empty", is_flag=True, required=True)
@with_appcontext
def seed(confirm_empty):
    for address, password in populate():
        click.echo(f"{address}   {password}")
