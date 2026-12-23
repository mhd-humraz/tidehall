# Tidehall

**A multi-organizer event platform for registration, ticketing, check-in and certificates.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1-153338?logo=flask)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16%2B-4169E1?logo=postgresql&logoColor=white)
![Razorpay](https://img.shields.io/badge/Razorpay-Test%20mode-2457D6)

Tidehall lets a college club, department or independent organizer publish a branded event page and run the event from the same dashboard. Participants register without an account, get a QR ticket and check in at the door. After the event, organizers can issue personalized certificates to verified attendees.

[Quick start](#quick-start) · [Demo walkthrough](#demo-walkthrough) · [Configuration](#configuration) · [Testing](#testing) · [Documentation](#documentation)

> **Academic project · Razorpay test mode only.** Free registration and instant ticket downloads work locally without payment credentials or an email provider. Use fictional participant data for demonstrations.

## What each user can do

| Role | Capabilities |
| --- | --- |
| Super administrator | Monitor platform activity, activate or suspend organizers, review audit entries and reset email failures |
| Organizer | Create events, design forms, manage bookings and payments, scan tickets, export reports and issue certificates for owned events |
| Participant | Register through a public link, review answers, complete test checkout if required and retrieve private artifacts without an account |

## How it works

```mermaid
flowchart TD
    A[Publish branded event] --> B[Guest reviews registration]
    B --> C{Seat available?}
    C -->|No| D[Show full event]
    C -->|Yes| E{Ticket type}
    E -->|Free| F[Confirm registration]
    E -->|Paid| G[Reserve seat for test checkout]
    G --> H{Verified capture?}
    H -->|Yes, within hold| F
    H -->|Hold expired| I[Release seat and flag late capture]
    F --> J[Issue one PNG ticket]
    J --> K[Scan QR or enter 8-character code]
    K --> L[Record attendance once]
    L --> M[Organizer completes event]
    M --> N[Queue eligible certificates when enabled]
```

### Built for event day

- **Registration** — Versioned forms support text, numbers, dropdowns and checkboxes. Each booking preserves its submitted schema and price. One normalized email can hold one active registration per event.
- **Capacity** — Confirmed bookings and unexpired holds count toward the limit. A paid booking holds a seat for 15 minutes by default.
- **Tickets** — Participants can download a PNG immediately or request an email attachment. The QR contains an opaque token. The separate eight-character manual code accepts either case.
- **Attendance** — Both entry methods use the same server-side check. The dashboard shows recent arrivals and attendance as a percentage of confirmed registrations. With no confirmations, it displays N/A.
- **Reporting** — Export all registrations, confirmed bookings, the check-in log, attendees or absentees as CSV. Absences become final on completion.
- **Certificates** — Upload a private background, position the name and preview a sample PDF. Retries reuse the issuance record. Later template edits leave issued PDFs unchanged.

## Quick start

Use Python 3.12 and Git. PostgreSQL 16+ is the target database. For a local demonstration, SQLite is the quickest way to try the workflow. Node.js 20+ is only needed for the JavaScript tests.

### 1. Clone and install

**Windows PowerShell**

```powershell
git clone https://github.com/mhd-humraz/tidehall.git
Set-Location tidehall
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
python -c "import secrets; print(secrets.token_hex(32))"
```

<details>
<summary>Linux and macOS</summary>

```bash
git clone https://github.com/mhd-humraz/tidehall.git
cd tidehall
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
```

</details>

### 2. Configure the database

Paste the generated key into `SECRET_KEY` in your local `.env`. Keep it private and stable across restarts. Choose **one** database.

For a local SQLite demo, use these settings alongside your generated key.

```dotenv
DATABASE_URL=sqlite:///demo.db
PUBLIC_URL=http://localhost:5000
COOKIE_SECURE=0
```

For PostgreSQL, create a database named `tidehall` using pgAdmin or `createdb tidehall`. Replace the placeholders in the following line with your local database credentials. URL-encode special characters in the password.

```dotenv
DATABASE_URL=postgresql+psycopg://USERNAME:PASSWORD@localhost:5432/tidehall
```

### 3. Apply migrations and choose an account setup

```bash
python -m flask --app tide db upgrade
```

**Option A — Seed an empty demo database**

```bash
python -m flask --app tide seed-demo --confirm-empty
```

The command prints randomly generated passwords once. Save them privately. It refuses to run if users already exist. Use a sandbox SMTP relay for seeded data.

| Demo account | What to explore |
| --- | --- |
| `studio@example.org` | Design Lab attendance and certificates, Code Fair test payments, Open studio free registration |
| `club@example.org` | A separate organizer workspace and canceled event |
| `admin@example.org` | Platform totals, organizer access and audit log |

**Option B — Start with your own accounts**

Create an administrator with the command below, replacing the example address. Enter a password at the prompt. Create an organizer separately at [Sign up](http://localhost:5000/signup) after starting the server.

```bash
python -m flask --app tide create-admin admin@example.org
```

### 4. Start both processes

Run the web application in the first terminal.

```bash
python -m flask --app tide run
```

Open a second terminal in the same project directory, activate the virtual environment again and run the background worker.

```bash
python -m flask --app tide worker
```

Open **[localhost:5000/login](http://localhost:5000/login)**. The worker handles expiring holds, queued email and certificate generation. It may stay quiet while idle. Use `worker --once` for one batch.

## Demo walkthrough

1. **Sign in as an organizer.** If you see only Platform overview and Audit log, you are signed in as an administrator.
2. **Create a short free event.** Open registration now, schedule the event to start in a few minutes and enable certificates. Choose the correct time zone.
3. **Customize and publish.** Add a required question, upload a logo, save the form and publish. Copy the public event URL.
4. **Register as a participant.** Open the link in a private browser window, review the answers and choose instant download. Keep the PNG available for check-in.
5. **Check in.** Once the event starts, open **Scan tickets** in the organizer window. Scan the ticket or enter its eight-character code. Repeat to see the duplicate result.
6. **Review attendance.** Open **Participants & attendance**, refresh and export the check-in log.
7. **Complete the event.** Close registration, wait until the scheduled end and select **Complete event**. Open **Certificates** to review issuance and download the PDF.

Closing registration still allows check-in. Completing or canceling the event ends admission. A lost connection leaves the result uncertain. Reconnect and scan again before admitting anyone.

> A localhost URL only works on the machine running Flask. Use an HTTPS deployment for participants on other devices and for remote camera access.

## Configuration

See [the environment template](.env.example) and [operations guide](docs/OPERATIONS.md) for all settings. Never commit your local credentials, participant exports or ticket images.

| Feature | Settings |
| --- | --- |
| Application | `SECRET_KEY`, `DATABASE_URL`, `PUBLIC_URL` |
| Ticket and certificate links | `TICKET_LINK_SECONDS` defaults to 3600 |
| Payment reservations | `HOLD_MINUTES` defaults to 15 |
| STARTTLS email | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM` |
| Razorpay test checkout | `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` |
| Hosting | `PRODUCTION`, `COOKIE_SECURE`, `BEHIND_PROXY`, `RATELIMIT_STORAGE_URI` |

### Payment and email behavior

Use a Razorpay key beginning with `rzp_test_`, a separate webhook secret and automatic capture in the test dashboard. Register `https://YOUR-HOST/webhooks/razorpay` for `payment.authorized`, `payment.captured`, `payment.failed` and `order.paid`.

Tidehall checks signatures and fetches payment details before confirming a paid booking. It compares the order, payment ID, currency and amount against stored records. Late or mismatched captures require review. No live charges, refunds or settlements are supported.

Registration confirmation is queued separately from ticket delivery. The worker retries failed deliveries up to five attempts. SMTP acceptance does not guarantee inbox delivery. Repeated bookings from another browser require a private code or email recovery.

## Upgrading an existing installation

Back up the database, stop both processes and keep your existing `.env`. Install the updated dependencies and run the following commands before restarting.

```bash
python -m pip install -r requirements.txt
python -m flask --app tide db current
python -m flask --app tide db upgrade
python -m flask --app tide db check
```

Revision `6529875a30ee` assigns manual codes to existing tickets. Download again to see the new code. Existing QR tokens remain valid. Older tickets without a recoverable QR token may retain their original format.

<details>
<summary>Windows troubleshooting — libpq library not found</summary>

If PostgreSQL 17 is already installed and Psycopg cannot find its client library, check the path first. Adjust the version number if needed.

```powershell
Test-Path "C:\Program Files\PostgreSQL\17\bin\libpq.dll"
```

If the result is `True`, run the following in each affected PowerShell session before starting Flask or the worker.

```powershell
$env:Path = "C:\Program Files\PostgreSQL\17\bin;$env:Path"
$env:PSYCOPG_IMPL = "python"
python -c "import psycopg; print(psycopg.pq.__impl__)"
```

The expected output is `python`. These settings apply to the current terminal.

</details>

## Testing

```bash
python -m pip install -r requirements-test.txt
python -m pytest -q
node --test tests/scanner.test.cjs
```

The short-code release passed **53 Python tests and 6 JavaScript tests** locally. Tests cover organizer isolation, final-seat races, payment verification, duplicate scans, QR decoding, manual codes, certificate eligibility and worker recovery.

The Python suite defaults to temporary SQLite databases. For PostgreSQL, set `TEST_DATABASE_URL` to an **empty disposable database ending in _test**. Tests drop their tables during teardown.

Run `python benchmark.py` for a separate local test using 1,000 synthetic registrations and 30 concurrent clients. Results exclude network and hosting overhead.

## Architecture

| Layer | Technology |
| --- | --- |
| Browser | HTML, CSS, Bootstrap 5, JavaScript, Chart.js, html5-qrcode |
| Application | Python, Flask application factory, Blueprints, Flask-Login, Flask-WTF |
| Data | PostgreSQL, SQLAlchemy, Flask-Migrate |
| Artifacts | Pillow, qrcode, ReportLab, PyMuPDF, ZXing |
| Operations | Persistent database jobs, SMTP, Gunicorn, shared Redis rate limits |

Ticket images, certificate PDFs and templates are stored privately in the database. Include these records in backups. The web process and worker must use the same database and signing key.

## Documentation

- [Architecture, database relationships and HTTP endpoints](docs/DESIGN.md)
- [Deployment, administrator guide and recovery procedures](docs/OPERATIONS.md)
- [Academic testing report and SRS traceability](docs/REPORT.md)
- [Deployment process definitions](deploy/Procfile)
- [Database migrations](migrations/versions)

## Deployment readiness

This repository is intended for local evaluation and staging. Before handling real participant data, verify PostgreSQL concurrency and restoration, hosted Razorpay test checkout, SMTP delivery, mobile cameras, accessibility and responsive layouts. The bundled PDF fonts have limited coverage for some scripts.

Use Gunicorn behind HTTPS, secure cookies, a supervised worker and shared rate limits. Keep the Flask development server local.
