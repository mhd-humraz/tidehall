# Deployment and administrator guide

Use Python 3.12 on a managed Linux service with PostgreSQL 16+, Redis, HTTPS termination, release jobs and persistent workers. Copy deploy/Procfile to the application root if required. Supply PORT through the host. Keep workers and web on the same release and private database. Stop writes, back up, run the release command once and restart worker and web. Use one worker initially. Multiple workers require PostgreSQL row locks. Do not expose the development server. No outbound production deployment is part of this package.

| Setting | Configuration |
|---|---|
| SECRET_KEY | Generate at least 32 random bytes. Keep stable in a secret manager. Rotation invalidates sessions and signed links. |
| DATABASE_URL | postgresql+psycopg connection URL with encoded credentials and provider TLS settings. Use a migration owner and restricted runtime role with table DML and sequence rights. |
| PUBLIC_URL | HTTPS origin without a path |
| PRODUCTION, COOKIE_SECURE | Both 1 on the host |
| BEHIND_PROXY | Set 1 only behind exactly one trusted proxy that overwrites forwarding headers and blocks direct access |
| RATELIMIT_STORAGE_URI | Shared rediss:// endpoint with authentication |
| SMTP_HOST, SMTP_PORT, MAIL_FROM | STARTTLS relay, typically 587, with a verified sender |
| SMTP_USER, SMTP_PASSWORD | Relay login via secret manager |
| RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, RAZORPAY_WEBHOOK_SECRET | Test keys and separate webhook secret. Configure test capture and events per README. |
| HOLD_MINUTES, TICKET_LINK_SECONDS | Default 15 minutes and 3600 seconds. The latter applies to both artifact types. |

Redirect HTTP to HTTPS at the edge. Enforce trusted hosts, HSTS after TLS validation, request limits and HTTPS webhook forwarding. Do not record request bodies, cookies, authorization, fragments or query strings in logs. Send application warnings to restricted stderr collection. Alert on repeated 5xx, worker exits, growing due queues and failed notifications. Restart failed processes automatically. Persistent storage consists entirely of PostgreSQL, including templates, logos and PDFs.

Create the administrator with the interactive CLI in README. Use /admin to suspend or restore with a reason and inspect audit entries. Suspension invalidates sessions. Keep routine support separate from participant records. For delivery problems check worker activity, SMTP configuration and rejected recipients. Organizers resend private links from their own event. A failed reset requires a new request. Agree on participant retention and deletion with the institution before collecting real data.

## Recovery

Run sh deploy/backup.sh nightly with PGHOST, PGUSER, PGDATABASE, PGPASSFILE and BACKUP_DIR supplied securely. Encrypt disks, copy backups to restricted off-site storage and retain per institutional policy. Protect the signing secret separately. Target at most 24 hours lost and recovery within four hours. Each month provision an isolated empty database ending in _restore, disable outbound notifications, set PGDATABASE to it and run sh deploy/restore.sh PATH_TO_DUMP. Compare counts and sample artifact hashes with the source, run db current, test login and download using the restored database. Keep workers stopped until pending jobs are reconciled. Promote only after approval. Record timestamps and findings. PostgreSQL recovery still needs a hosting rehearsal.
