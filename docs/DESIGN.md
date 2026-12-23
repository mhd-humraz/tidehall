# Architecture and interfaces

```mermaid
flowchart TD
 Browser --> HTTPS
 HTTPS --> Gunicorn
 Gunicorn --> Flask
 Flask --> PostgreSQL
 Flask --> Redis
 Flask --> Razorpay
 Razorpay -->|signed webhook| Flask
 Worker --> PostgreSQL
 Worker --> SMTP
```

```mermaid
erDiagram
 USER ||--o| PROFILE : owns
 USER ||--o{ RESET : requests
 USER ||--o{ AUDIT : acts
 USER ||--o{ EVENT : operates
 EVENT ||--|| BRANDING : displays
 EVENT ||--o{ FORM_SCHEMA : versions
 EVENT ||--o{ REGISTRATION : accepts
 FORM_SCHEMA ||--o{ REGISTRATION : snapshots
 REGISTRATION ||--o{ PAYMENT_ATTEMPT : tracks
 PAYMENT_ATTEMPT ||--o{ WEBHOOK_RECEIPT : reconciles
 REGISTRATION ||--o| TICKET : admits
 REGISTRATION ||--o| ATTENDANCE : records
 EVENT ||--o{ LAYOUT : versions
 LAYOUT ||--o{ AWARD : renders
 REGISTRATION ||--o| AWARD : receives
 REGISTRATION ||--o{ NOTIFICATION : queues
 RESET ||--o{ NOTIFICATION : triggers
```

Every entity uses an integer id and UTC created timestamp. Owner points to user. Event and registration foreign keys scope records. Active email uniqueness is partial per event. Amounts use INR paise. Registration JSON preserves answers and schema. Ticket stores a QR digest and private PDF. Attendance uniquely references registration and records organizer and event. Layout stores private bytes and percentage positioning per event/version. Award is unique per registration and pins the layout. Status progresses from queued to issued, retry, paused or failed. Notification stores due time, tries, type and SMTP acceptance time. The PDF and initial mail job commit together. SMTP is at least once.

## HTTP API

Run python -m flask --app tide routes for the full route inventory. Browser endpoints use HTML, cookie sessions, URL-encoded forms and csrf_token on POST. File forms use multipart. Success usually redirects. Invalid input returns 400, role denial 403, inaccessible records 404 and lifecycle conflicts 409. Public registration requires no login.

| Interface | Contract |
|---|---|
| /signup, /login, /forgot, /reset | GET forms, POST email and relevant name/password or reset token |
| /admin, /admin/{uid}/{action} | Admin GET and POST activate or suspend with reason |
| /events/new and /events/{id}/edit, brand, form | Organizer GET and POST settings, uploads or versioned fields |
| /events/{id}/state | POST status transition |
| /e/{slug} | GET event. POST /review with version, name, email, privacy=yes and q0 onward. POST /reserve with signed proof. POST /retrieve with email. |
| /booking, /checkout | GET booking, POST test order |
| /payment/verify | POST razorpay_order_id, razorpay_payment_id, razorpay_signature |
| /webhooks/razorpay | POST signed original JSON with X-Razorpay-Signature and event ID. Only CSRF exemption. |
| /events/{id}/guests, participants, scanner | Owner GET. Search with q, status and page on lists. |
| /events/{id}/check-in | POST token. JSON result, optional name and time. Only admitted is a new check-in. |
| /events/{id}/reports/{kind}.csv | GET registrations, confirmed, attendance, attended or absent |
| /events/{id}/certificates | GET dashboard. POST action sample/save with enabled, x, y, size, color and optional background. POST action batch for missing records. |
| /events/{id}/award/{ref}/{action} | Owner POST retry, resend or download |
| /retrieve, /certificate/retrieve | GET fragment landing page. POST signed access for private PDF. |
