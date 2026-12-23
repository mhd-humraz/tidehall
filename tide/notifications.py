from flask.cli import with_appcontext
import os, smtplib, ssl, time, hmac, hashlib, click
from datetime import timedelta
from email.message import EmailMessage
from flask import current_app, render_template
from .models import db, Notification, Reset, Registration, User, now, reference
from .tickets import link
from .events import utc


def deliver(msg):
    msg["From"] = os.environ["MAIL_FROM"]
    with smtplib.SMTP(
        os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=10
    ) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        if os.getenv("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(msg)


def reset_token(nonce):
    return hmac.new(
        current_app.secret_key.encode(), ("reset:" + nonce).encode(), hashlib.sha256
    ).hexdigest()


def queue_reset(user):
    nonce = reference()
    token = reset_token(nonce)
    reset = Reset(
        owner=user.id,
        digest=hashlib.sha256(token.encode()).hexdigest(),
        expires=now() + timedelta(minutes=30),
    )
    db.session.add(Notification(kind="reset", reset=reset, nonce=nonce))


def send_reset(address, token):
    msg = EmailMessage()
    msg["To"] = address
    msg["Subject"] = "Reset your Tidehall password"
    msg.set_content(
        f"Use this link within 30 minutes of requesting it. Ignore if unsolicited.\n{current_app.config['PUBLIC_URL']}/reset#{token}"
    )
    deliver(msg)


def send(job):
    if job.kind == "reset":
        user = db.session.get(User, job.reset.owner)
        if job.reset.used or utc(job.reset.expires) <= now() or not user.active:
            return False
        send_reset(user.email, reset_token(job.nonce))
        return True
    r = job.guest
    if (
        r.status not in ("confirmed", "pending")
        or r.show.status == "canceled"
        or (r.status == "pending" and utc(r.expires) <= now())
    ):
        return False
    msg = EmailMessage()
    msg["To"] = r.email
    title = {
        "confirmation": "Registration confirmed",
        "ticket": "Your QR ticket",
        "certificate": "Your participation certificate",
        "retrieval": "Your private booking link",
    }[job.kind]
    msg["Subject"] = "Tidehall · " + title
    url = current_app.config["PUBLIC_URL"] + "/retrieve#" + link(r)
    if job.kind == "certificate":
        from .tickets import sign

        if (
            not r.award
            or r.award.status != "issued"
            or not r.show.certificates
            or not r.show.host.active
        ):
            return False
        url = (
            current_app.config["PUBLIC_URL"]
            + "/certificate/retrieve#"
            + sign("certificate").dumps(r.award.ref)
        )
    msg.set_content(
        f'{title}\n{r.show.name}\nRegistration {r.ref}\nPrivate access (expires in {current_app.config["TICKET_LINK_SECONDS"]} seconds)\n{url}'
    )
    msg.add_alternative(
        render_template(
            "email.html",
            title=title,
            r=r,
            url=url,
            certificate=job.kind == "certificate",
        ),
        subtype="html",
    )
    if job.kind in ("ticket", "retrieval") and r.status == "confirmed":
        if not r.ticket or r.ticket.revoked_at:
            return False
        from .passcard import download_bytes

        data = download_bytes(r)
        if data.startswith(b"\x89PNG"):
            msg.add_attachment(
                data, maintype="image", subtype="png", filename="Tidehall-ticket.png"
            )
    deliver(msg)
    return True


def process_one():
    job = (
        Notification.query.filter(
            Notification.status.in_(["queued", "retry"]), Notification.due <= now()
        )
        .order_by(Notification.id)
        .with_for_update(skip_locked=True)
        .first()
    )
    if not job:
        db.session.rollback()
        return False
    job.tries += 1
    try:
        if send(job):
            job.status = "sent"
            job.sent = now()
        else:
            job.status = "skipped"
    except Exception:
        current_app.logger.warning("Notification delivery failed for job %d", job.id)
        job.status = "retry" if job.tries < 5 else "failed"
        job.due = now() + timedelta(seconds=min(600, 30 * 2 ** (job.tries - 1)))
    db.session.commit()
    return True


def sweep():
    from .registrations import expire, locked

    ids = (
        db.session.query(Registration.event)
        .filter(Registration.status == "pending", Registration.expires <= now())
        .distinct()
        .all()
    )
    for (eid,) in ids:
        expire(locked(id=eid))
        db.session.commit()
    db.session.remove()


@click.command("worker")
@click.option("--once", is_flag=True)
@with_appcontext
def worker(once):
    while True:
        sweep()
        for _ in range(100):
            from .certificates import process_award

            generated = process_award()
            if not process_one() and not generated:
                break
        if once:
            break
        time.sleep(3)
