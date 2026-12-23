# Tidehall release evidence

Academic demonstration build. No external deployment or real payments. This is a functional assessment, not a production sign-off. P1–P4 below refer to tests/test_phase1.py through test_phase4.py. Run the Verification commands in README. The suite covers 51 Python cases plus six JavaScript scanner cases. P4 test_integrated exercises signup, form and branding changes, guest review, confirmation, QR read from the actual PDF, check-in, completion and certificate notification with a captured test outbox. P4 test_lifecycle separately downloads the emailed certificate and checks that template changes preserve it.

## Traceability

Each grouped row identifies all covered IDs. “Local” means exercised in the package or checked in source, not external acceptance. “Partial” identifies remaining evidence.

| Acceptance | Requirements | Evidence and scope |
|---|---|---|
| AT-01 | FR-01, FR-02, FR-03 | Local P1 login, normalized duplicates, single-use reset and access isolation |
| AT-02 | FR-04, FR-05, FR-06, FR-07, FR-08, FR-09 | Local P1 and P3 lifecycle, validation, audit and ownership. Snapshot fields on registration are independent of event edits. |
| AT-03 | FR-10, FR-11, FR-12, FR-13 | Local P1 schema append and P2 unknown, required and invalid choices. Visual reordering needs device review. |
| AT-04 | FR-14, FR-15, FR-16, FR-17, FR-18 | Local P1 links, media validation, escaping and private drafts. Partial visual verification. |
| AT-05 | FR-19, FR-20, FR-21, FR-22 | Local P2 duplicate email, free ticket and simultaneous final seat. Repeat on PostgreSQL. |
| AT-06 | FR-23, FR-24, FR-25 | Partial P2 signature, provider HTTP contract, capture and amount mismatch. P4 order outage. Hosted test checkout pending. |
| AT-07 | FR-26, FR-27, FR-28 | Local P2 duplicate webhook, late capture, failed retries and owner reconciliation with controlled responses |
| AT-08 | FR-29, FR-30 | Local P2 protected PDF and P3 QR decoding |
| AT-09 | FR-31, FR-32, FR-33, FR-34 | Partial P3 competing scans, eligibility and negative states. Node models device and network failures. Physical cameras pending. |
| AT-10 | FR-35, FR-36, FR-37 | Local P3 attendance denominator, absence, pagination, exports and CSV escaping |
| AT-11 | FR-38, FR-39, FR-40, FR-41, FR-42 | Local P4 private templates, samples, repeated batches, payment exclusions, render retry, versioning, scoped downloads and expiry |
| AT-12 | FR-43, FR-44 | Partial P2 mail failure/backoff and P4 outbox, restart and resend. Real STARTTLS acceptance pending. |
| AT-13 | FR-45, FR-46 | Local P1 suspension and audit, P3 scan audit, P4 two-organizer isolation |
| AT-14 | NFR-01, NFR-10 | Partial template checks for viewport, skip links and linked routes, manual fallback and keyboard number controls. Chromium unavailable. Test 360 and 1280 px, screen reader, focus, contrast and physical cameras. |
| AT-15 | NFR-02 | Local target met in the benchmark below. Repeat on deployed topology. |
| AT-16 | NFR-03, NFR-04, NFR-05, NFR-06 | Partial defensive controls and regression tests. TLS, retention, real webhook delivery and PostgreSQL races need operational review. |
| AT-17 | NFR-07, NFR-08, NFR-09 | Local retry, fresh app restart, migration reversal, Git sources and SQLite recovery. PostgreSQL backup drill and hosted recovery objectives remain open. |

## Performance and restoration

Run python benchmark.py on Python 3.12 Linux. A temporary SQLite database contains 1,000 synthetic registrations. Thirty concurrent Flask test clients use preauthenticated sessions with CSRF and three synchronized rounds per route. The harness replaces fixture token hashes to supply distinct scan inputs. Each route has 90 successful samples. Nearest-rank p95 in milliseconds was 149.63 public, 53.66 organizer detail and 212.31 check-in, against 2,000 / 2,000 / 1,000 respectively. These are in-process response times with rate limits disabled, excluding browser, TLS, proxy and network overhead.

SQLite online backup to a separate file and restore took 0.139 seconds combined including verification. Integrity checks and exact registration, ticket PDF, attendance, award and layout table comparisons passed. This fixture includes queued awards, not a volume of issued PDFs. No hosted RPO/RTO claim. PostgreSQL server sockets were unavailable. Use the isolated test URL and restore runbook before release.

## Defensive review and remaining work

The application uses Werkzeug hashes, generation-bound sessions, CSRF forms, scoped SQLAlchemy queries, Jinja escaping, image decoding and re-encoding, signed expiring artifact links and signed payment verification. Sensitive SQL parameters are hidden. QR tokens remain outside audit logs. This release caps login password length, checks production HTTPS and shared limits, supplies a generic error page and separates certificate signatures from ticket signatures. Tests exercise invalid links, unsupported images, unauthorized records, payment replay and skipped eligibility. Independent assurance is still required for production.

SMTP delivery is at least once. The sent field records provider handoff. Do not promise inbox receipt. Review institutional consent, retention, account recovery and monitored backup policy. Built-in PDF fonts have limited non-Latin coverage. Future work includes embedded multilingual fonts with shaping, automated real-device accessibility checks, managed PostgreSQL load testing and delivery bounce reporting. No offline admission, volunteer accounts, live charging or settlement.
