# Tidehall

Upgrade from the delivery edition with python -m flask --app tide db upgrade before starting either process. Revision 6529875a30ee assigns each existing ticket an eight-character manual code. Download again to see the code. Old QR and long manual tokens remain valid.
On review choose Instant download or Email my ticket. Both allow immediate access after confirmation. A confirmation message is queued separately. Email delivery adds the ticket PNG as an attachment and needs the SMTP worker. Repeated bookings from a new browser require a private code or email recovery.
Tickets now download as landscape PNG files. Existing Phase 3 and 4 PDF tickets are rendered on demand using the original QR token and current event details. Older PDFs without a manual token retain PDF download. The ticket.pdf database column holds either format. Certificates remain PDFs. Install requirements.txt and restart both processes. No new migration is required.
Phase 4 adds versioned private certificates and persistent issuance jobs. Phase 3 adds organizer check-in, a searchable roster, analytics and CSV reports to the Phase 1 and 2 platform. Existing organizer accounts, events, bookings, payments and PDFs are preserved by the upgrade.

## Event-day guide

1. Sign in as the organizer, select your event and open **Scan tickets**. Use HTTPS on phones and remote computers. For development use localhost on the same machine. A phone's localhost points to the phone. A LAN address over HTTP does not provide secure camera access.
2. Start the camera, grant permission and choose the rear or front camera. Hold one QR in view. Stop the camera before leaving the desk. For manual entry use the 8-character code printed next to Manual Entry or paste the QR value from a trusted reader. Previous PDFs still scan. Never share ticket tokens publicly.
3. Admit only on a green **Checked in** result. A duplicate shows the original time. After a connection failure the server may already have committed the scan. Reconnect and retry the same token. No offline queue exists. The scanner and manual form post to the same CSRF-protected endpoint.
4. Open **Participants & attendance** and use Refresh for the latest counts. Search by name, email or registration ID. Filter by booking status, attended, waiting, revoked or absent. Revocation is permanent and applies only to unused tickets for published or closed events. It keeps registration and payment history. It does not free a seat.
5. Close registration before completing an event. Check-in opens at the scheduled start and stays available in published and closed states until completion or cancellation, even after the scheduled end. Suspended organizers cannot operate the gate. Completion is a deliberate action available after the scheduled end. It finalizes absence for confirmed participants without an attendance record.
6. Keep CSV files private. All five reports cover the entire selected event regardless of on-screen search. Registrations covers every booking. Confirmed covers confirmed bookings. Check-in log contains actual entry records and the organizer ID. Attended and absent provide participant contact and status columns. The absent report requires completion. CSV timestamps use UTC. On-screen times use the event zone.

## Attendance decisions

Event-scoped row locking serializes admission against event changes, revocation and competing scans. The organizer account is rechecked under a shared lock. The transaction verifies the existing SHA-256 token digest and confirmed registration. Paid tickets require an identified captured test payment matching the registration price and INR currency. The ticket usage timestamp, unique attendance row and audit record commit before a positive response. Wrong-event feedback is restricted to tickets within the same organizer account. Other organizers' tickets return invalid. Logs omit raw tokens.

Attendance rate is checked-in confirmed participants divided by confirmed registrations, or N/A for zero confirmations. Capacity utilization is confirmed registrations divided by configured capacity. Pending holds still count during reservation checks. Phase 4 can join attendance to confirmed registrations for completed events with certificates enabled. Issued certificates preserve their layout and PDF.

## Upgrade an existing installation

Back up PostgreSQL and keep your existing .env, SECRET_KEY, database URL and organizer accounts. Stop the application and workers, install the updated requirements and merge only missing environment settings from .env.example. Do not initialize a new database. Run these commands in the existing virtual environment.

```sh
python -m pip install -r requirements.txt
python -m flask --app tide db current
python -m flask --app tide db upgrade
python -m flask --app tide db check
```

Revision 9d0ec44e0d36 follows ca255ecccc61. It adds layout and award tables and queue indexes. Run upgrade once. Existing completed events are not bulk emailed on migration. Open Certificates and queue missing records explicitly. Emergency rollback after backup with python -m flask --app tide db downgrade ca255ecccc61 removes certificate PDFs, settings and certificate mail jobs. Restore Phase 3 code alongside it.

## Certificate user manual

Open an owned event and choose Certificates. Enable issuance and optionally upload a static 3:2 PNG, JPEG or WebP (up to 3 MB and 12 MP). Custom backgrounds should include all desired text except the participant name. Click the approximate preview or type horizontal and vertical percentages, point size and color. Download Sample PDF for the exact layout before saving. Long names shrink to fit. Save creates a private version. New eligible registrations use the latest saved design. Issued and already queued records retain their version.

On event completion the app queues confirmed attendees with verified payment when applicable. Start the worker and refresh the dashboard. Queue missing certificates is repeatable. Retry a failed or paused render after fixing the cause. Resend creates a fresh delivery job for the same PDF. A sent status means SMTP handoff only. Disable to pause future generation. Already issued private links remain valid until expiry.

## Windows academic demonstration

For an existing installation keep the private .env and use the upgrade steps above. For a separate empty local demonstration, create a virtual environment and copy .env.example only if no .env exists. Generate SECRET_KEY as shown below. Point DATABASE_URL to a new PostgreSQL database or use sqlite:///demo.db for an isolated single-worker demonstration. Keep COOKIE_SECURE=0 only on local HTTP.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-test.txt
python -m flask --app tide db upgrade
python -m flask --app tide seed-demo --confirm-empty
python -m flask --app tide run
```

The seed refuses populated user tables. Keep the random passwords printed once in a private terminal. Use studio@example.org for Design Lab (completed, attended and absent), Code Fair (test payment failure) and Open studio (free registration and live check-in). club@example.org owns the canceled meetup. admin@example.org controls accounts. No test payment is represented as a real capture. Use a sandbox SMTP relay and run the worker separately. For a full live timeline create a short event starting in a few minutes, register before it starts, check in, close registration and complete after the end.

See [architecture, ER and API](docs/DESIGN.md), [hosting and administrator manual](docs/OPERATIONS.md) and [QA and traceability](docs/REPORT.md).

## Test payments and delivery

- Set RAZORPAY_KEY_ID to a test key beginning with rzp_test_, RAZORPAY_KEY_SECRET to its corresponding secret and RAZORPAY_WEBHOOK_SECRET to a separate test webhook secret. No live keys are accepted. Configure automatic capture in the test dashboard. Use only Razorpay test instruments.
- Set PUBLIC_URL to your HTTPS origin, COOKIE_SECURE=1 there and register https://YOUR-HOST/webhooks/razorpay in the test dashboard. Subscribe to payment.authorized, payment.captured, payment.failed and order.paid. Preserve original request bytes, X-Razorpay-Signature and X-Razorpay-Event-Id. Only this signed endpoint is CSRF-exempt.
- HOLD_MINUTES defaults to 15. TICKET_LINK_SECONDS defaults to 3600. Signed download links are stateless and expire. Treat these as bearer links. They travel in a URL fragment and are exchanged by POST. Keep JavaScript enabled.
- Run the mail and expiry worker in a second terminal with the same environment. Use a process supervisor in deployments. The --once flag handles one batch of up to 100 due jobs and exits.

```sh
python -m flask --app tide worker
```

The worker uses PostgreSQL row locks with SKIP LOCKED, STARTTLS, five attempts per job and exponential backoff. Job delivery is at least once. An SMTP acceptance followed by a crash may resend a message. SMTP delivery never runs inside the booking transaction. Confirmation and ticket emails are separate. The link delivers a private ticket from the database. Password resets also require the worker.

## Booking invariants

Guest review signs the validated answers for 15 minutes. Submission rechecks the event, price and immutable form version, then locks the event row under PostgreSQL READ COMMITTED. Confirmed seats and active holds count toward capacity. The partial unique index allows only one pending or confirmed booking per normalized email and event. Expired rows stay in history. New reservations clean expired holds even if the worker is behind. Existing valid holds may finish after the configured window closes while the event remains published. Manually closing or canceling an event prevents further confirmation.

Free bookings issue one ticket without an order. Paid bookings reuse a server-created test order and record provider payment IDs separately. Both callback and webhook paths verify signatures and fetch provider payment details. A browser success message alone cannot issue a ticket. The organizer can use Check Razorpay to reconcile a missed callback against the stored order. Exceptions require manual review. Test revenue sums verified, accepted captures only. Late or mismatched captures do not issue tickets. No refunds, settlements or certificates are implemented.

Protect database backups as private participant data. The app stores only QR token hashes outside the PDFs. The PDF uses ReportLab's built-in Helvetica font with limited non-Latin coverage. Decide the retention period and privacy contact before collecting real participant details.

## Run locally

Use Python 3.12, PostgreSQL 16+, Git and a PostgreSQL role with permission to create a local database. From the extracted directory, in a POSIX shell:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
createdb tidehall
cp .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
```

Put the generated value in SECRET_KEY in .env. Set DATABASE_URL to a SQLAlchemy postgresql+psycopg URL for your local role and database. For local peer authentication use postgresql+psycopg:///tidehall. URL-encode special characters in credentials. Set PUBLIC_URL to the actual origin used by visitors and reset emails, without a path. For Windows PowerShell activate with .venv\Scripts\Activate.ps1 and use Copy-Item .env.example .env.

```sh
python -m flask --app tide db upgrade
python -m flask --app tide create-admin admin@example.org
python -m flask --app tide run --host localhost
```

Replace the example email with your own. The command prompts for a password. Open http://localhost:5000/signup for an organizer or /login for administration. Use separate browser profiles if signing in to both. To start your own Git history after extraction run git init, git add . and git commit -m "Tidehall Phase 4".

## Try the workflow

1. Create an organizer and sign in. Public profile settings control the host name and biography.
2. Create a draft. Enter event-local times in the selected IANA zone. Use a future registration close no later than the event end. Ambiguous and nonexistent local times are rejected. Online venues are public, so avoid private meeting credentials.
3. Choose Branding. Upload a static PNG, WebP or JPEG up to 3 MB and 12 megapixels per file. Images are decoded and saved as PNG bytes in PostgreSQL. Pick two colors and save.
4. In Registration form, add custom questions, reorder and save. Choice fields take one option per line. Name and email are permanent required fields. Every save appends a version of custom fields. Older versions remain in the database.
5. Publish, copy the link and open it signed out. Submit a guest registration during the open window. Review answers and confirm. For paid events complete test checkout. Verify the PNG download and both emails. Check the event’s Registrations & payments view, status filters and resend button. A localhost link works only on your computer.
6. Close registration explicitly, then mark complete after the scheduled end. Draft, published or closed events may be canceled. Completed and canceled states are final. Draft pages and suspended organizers' pages return 404. Closed, canceled and completed pages omit the form.
7. Use /admin to suspend or restore an organizer with a reason. Existing login sessions and reset links are invalidated. The audit view shows the latest 100 records. No participant data is exposed.

## Email and deployment

Configure SMTP_HOST, SMTP_PORT, MAIL_FROM and optional SMTP_USER and SMTP_PASSWORD for a STARTTLS relay. Reset requests always return a generic response for valid addresses. Links carry a random token in the URL fragment. JavaScript moves it into the reset form and clears the fragment. Only the hash is stored. Links expire after 30 minutes and a successful reset revokes all outstanding links and previous sessions. Delivery is queued. Failures appear in the operational summary. Configure a relay before testing inbox delivery.

Use an HTTPS origin, COOKIE_SECURE=1, a secret manager, a production WSGI server and a restricted database role for deployment. Do not expose Flask's development server. Configure a shared Flask-Limiter backend for multiple workers and configure trusted proxy handling for the actual hosting topology. Local memory limits apply per process. Protect backups including images, schedule daily encrypted backups and rehearse restores. Set retention periods, purge expired reset records and restrict audit access. Avoid logging request bodies or credentials. Monitor SMTP failures and server exceptions. Validate real browser behavior, performance and concurrent writes on staging before release.

## Verification

Use Python 3.12 and Node 20+ for the tests. Node is not needed to serve the app. The QR test library verifies the actual rendered PNG. Scanner tests use controlled browser and network boundaries.

```sh
python -m pip install -r requirements-test.txt
python -m pytest -q
node --test tests/scanner.test.cjs
python -m flask --app tide db check
```

Tests use temporary file-backed SQLite by default and run the migration for each test. To exercise PostgreSQL, create a dedicated **empty disposable** database. Tests drop their tables at teardown. Never set TEST_DATABASE_URL to a shared or production database.

```sh
createdb tidehall_test
TEST_DATABASE_URL=postgresql+psycopg:///tidehall_test python -m pytest -q
```

## Source map

- tide/__init__.py initializes the factory, extensions, session loading, CLI and error handling.
- tide/models.py and migrations/versions/e63515326da8_foundation.py define users, profiles, events, branding, form schemas, resets and audit records. Timestamps use UTC. Price is integer paise with zero representing free admission.
- tide/services.py, auth.py and notifications.py handle access, validation, audit, identity and email.
- tide/administration.py and organizers.py implement role-specific dashboards.
- tide/events.py and registrations.py manage the event lifecycle, branding, public pages and schema definitions. Templates and local Bootstrap 5 assets live under tide/templates and tide/static.
- tide/payments.py and static/pay.js handle test orders, hosted checkout, callbacks, webhooks and owner reconciliation.
- tide/tickets.py renders the QR PNG and authorizes private access.
- tests/test_phase1.py, tests/test_phase2.py and tests/test_phase3.py exercise all three phases. Razorpay and SMTP are replaced at external boundaries in tests. Validate both against your own test accounts before deployment. Run the same suite on a disposable PostgreSQL instance to exercise server-side locking.
- tide/attendance.py contains admission, ticket revocation, analytics, roster and exports. Scanner and analytics JavaScript load locally bundled html5-qrcode 2.3.8 and Chart.js 4.4.9 with licenses in tide/static/vendor.
- During staging, verify camera permission, camera switching, repeated scans and connection loss on real phones using HTTPS. Test simultaneous scans from two organizer sessions against PostgreSQL. Use one known ticket and confirm one green result, one duplicate and a single exported check-in.
