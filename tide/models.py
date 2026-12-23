from datetime import datetime, timezone
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin

db = SQLAlchemy()
C = db.Column


def now():
    return datetime.now(timezone.utc)


def stamp():
    return C(db.DateTime(timezone=True), nullable=False, default=now, index=True)


def string(default=None):
    return C(db.Text, nullable=False, default=default)


def fk(table):
    return C(db.Integer, db.ForeignKey(table + ".id"), nullable=False, index=True)


class Base(db.Model):
    __abstract__ = True
    id = C(db.Integer, primary_key=True)
    created = stamp()


class User(UserMixin, Base):
    email = C(db.Text, unique=True, nullable=False)
    password = string()
    role = string("organizer")
    active = C(db.Boolean, nullable=False, default=True)
    generation = C(db.Integer, nullable=False, default=1)
    profile = db.relationship("Profile", uselist=False, backref="user")

    def get_id(self):
        return f"{self.id}.{self.generation}"

    __table_args__ = (db.CheckConstraint("role in ('admin','organizer')"),)


class Profile(Base):
    owner = fk("user")
    name = string()
    bio = string("")
    __table_args__ = (db.UniqueConstraint("owner"),)


class Event(Base):
    owner = fk("user")
    host = db.relationship(User)
    slug = C(db.Text, unique=True, nullable=False)
    name = string()
    description = string()
    mode = string()
    venue = string()
    zone = string()
    start, end, opens, closes = [stamp() for _ in range(4)]
    capacity = C(db.Integer, nullable=False)
    price = C(db.BigInteger, nullable=False)
    certificates = C(db.Boolean, nullable=False)
    status = C(db.Text, default="draft", nullable=False, index=True)
    brand = db.relationship("Branding", uselist=False)
    schemas = db.relationship("FormSchema", order_by="FormSchema.version.desc()")
    __table_args__ = (
        db.CheckConstraint(
            'price>=0 and capacity>0 and start < "end" and opens < closes and closes <= "end"'
        ),
        db.CheckConstraint(
            "status in ('draft','published','closed','completed','canceled')"
        ),
    )


class Branding(Base):
    event = fk("event")
    primary_color = string("#283e80")
    accent = string("#ffb865")
    logo = C(db.LargeBinary)
    banner = C(db.LargeBinary)
    __table_args__ = (db.UniqueConstraint("event"),)


class FormSchema(Base):
    event = fk("event")
    version = C(db.Integer, nullable=False)
    fields = C(db.JSON, nullable=False)
    __table_args__ = (db.UniqueConstraint("event", "version"),)


class Reset(Base):
    owner = fk("user")
    digest = C(db.Text, unique=True, nullable=False)
    expires = stamp()
    used = C(db.Boolean, default=False, nullable=False)


class Audit(Base):
    actor = fk("user")
    action = string()
    target = string()
    reason = string("")


import secrets


def reference():
    return secrets.token_urlsafe(18)


def unique_ref():
    return C(db.Text, unique=True, nullable=False, default=reference)


class Registration(Base):
    ref = unique_ref()
    event = fk("event")
    show = db.relationship(Event)
    schema_id = fk("form_schema")
    snapshot = C(db.JSON, nullable=False)
    answers = C(db.JSON, nullable=False)
    name = string()
    email = string()
    price = C(db.BigInteger, nullable=False)
    status = string("pending")
    expires = stamp()
    confirmed = C(db.DateTime(timezone=True))
    attempts = db.relationship("PaymentAttempt", order_by="PaymentAttempt.id")
    ticket = db.relationship("Ticket", uselist=False)
    jobs = db.relationship("Notification")
    __table_args__ = (
        db.CheckConstraint(
            "status in ('pending','confirmed','expired','exception') and price>=0"
        ),
        db.Index("ix_seats", "event", "status", "expires"),
        db.Index(
            "uq_active_guest",
            "event",
            "email",
            unique=True,
            postgresql_where=db.text("status in ('pending','confirmed')"),
            sqlite_where=db.text("status in ('pending','confirmed')"),
        ),
    )


class PaymentAttempt(Base):
    registration = fk("registration")
    ref = unique_ref()
    order_id = C(db.Text, index=True)
    payment_id = C(db.Text, unique=True)
    amount = C(db.BigInteger, nullable=False)
    currency = string("INR")
    status = string("created")
    reason = string("")
    updated = C(db.DateTime(timezone=True), default=now, onupdate=now, nullable=False)
    __table_args__ = (
        db.CheckConstraint("amount>0 and currency='INR'"),
        db.Index(
            "uq_order_base",
            "order_id",
            unique=True,
            postgresql_where=db.text("payment_id IS NULL"),
            sqlite_where=db.text("payment_id IS NULL"),
        ),
    )


class WebhookReceipt(Base):
    external = C(db.Text, unique=True, nullable=False)
    fingerprint = C(db.Text, unique=True, nullable=False)
    kind = string()
    attempt = C(db.Integer, db.ForeignKey("payment_attempt.id"))


class Ticket(Base):
    manual_code = C(db.String(8), nullable=False, unique=True)
    used_at = C(db.DateTime(timezone=True))
    revoked_at = C(db.DateTime(timezone=True))
    registration = fk("registration")
    ref = unique_ref()
    qr_hash = C(db.Text, unique=True, nullable=False)
    pdf = C(db.LargeBinary, nullable=False)
    __table_args__ = (db.UniqueConstraint("registration"),)


class Notification(Base):
    registration = C(db.Integer, db.ForeignKey("registration.id"), index=True)
    guest = db.relationship(Registration, overlaps="jobs")
    reset_id = C(db.Integer, db.ForeignKey("reset.id"))
    reset = db.relationship(Reset)
    nonce = unique_ref()
    kind = string()
    status = string("queued")
    tries = C(db.Integer, nullable=False, default=0)
    due = stamp()
    sent = C(db.DateTime(timezone=True))
    __table_args__ = (
        db.CheckConstraint("(registration IS NULL) <> (reset_id IS NULL)"),
        db.Index("ix_mail_queue", "status", "due"),
    )


class Attendance(Base):
    event = fk("event")
    registration = fk("registration")
    organizer = fk("user")
    participant = db.relationship(
        Registration, backref=db.backref("attendance", uselist=False)
    )
    show = db.relationship(Event)
    __table_args__ = (
        db.UniqueConstraint("registration", name="uq_attendance_registration"),
        db.Index("ix_attendance_event_time", "event", "created"),
    )


class Layout(Base):
    event = fk("event")
    version = C(db.Integer, nullable=False)
    background = C(db.LargeBinary)
    x = C(db.Integer, nullable=False)
    y = C(db.Integer, nullable=False)
    size = C(db.Integer, nullable=False)
    color = string()
    __table_args__ = (db.UniqueConstraint("event", "version"),)


class Award(Base):
    registration = fk("registration")
    layout_id = fk("layout")
    layout = db.relationship(Layout)
    guest = db.relationship(Registration, backref=db.backref("award", uselist=False))
    ref = unique_ref()
    pdf = db.deferred(C(db.LargeBinary))
    status = string("queued")
    due = stamp()
    tries = C(db.Integer, nullable=False, default=0)
    __table_args__ = (
        db.UniqueConstraint("registration"),
        db.Index("ix_award_queue", "status", "due"),
    )
