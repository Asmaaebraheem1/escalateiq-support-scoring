# What changed after the review

I went through the code critically and fixed everything I found, apart from a
few things listed at the bottom as deliberate non-goals. Every item here has a
test in `backend/tests/test_hardening.py` unless noted.

## Promises the UI made and the code did not keep

**1. The audit log was a table nobody wrote to.**

`admin/tenants.html` said every workspace opened by support is recorded. There
was an `AuditLog` model and zero writes. Now `services/audit_service.py` exists
and records: login, failed login, logout, signup, invite accepted, role change,
member removed, channel key rotation, channel toggle, rule changes, settings
changes, subscription changes, prompt publish, retention purge and support
impersonation. Platform admins get `/admin/audit` with a filter per action, and
`flask audit-tail` prints the last rows.

What is *not* in the log: message text, emails in the clear for failed logins
beyond what the user typed, and passwords (there is a test asserting the
password never appears in `meta`).

**2. Support access was a GET with no trail.**

`GET /admin/tenants/<id>/open` meant any `<img src="...">` on any page could put
a platform admin inside a customer workspace. It is now a POST (CSRF-protected),
it requires a reason, it writes `admin_impersonated`, and
`POST /admin/stop-impersonating` takes you back out.

**3. `retention_days` was a number in a form field.**

Now `services/retention_service.py` really deletes messages, analyses, summaries
and rule hits older than the window, keeps the conversation shell only while it
still has messages, writes `retention_purged`, and supports `dry_run`. Three
ways to trigger it: `flask purge-old-data` (nightly cron), the purge button on
the settings page, and a direct call from a test.

## Things that would have broken in production

**4. Analysis ran inline, so the visitor waited for a free model.**

`ANALYZE_INLINE` existed in `config.py` and nothing read it. Now it is the
switch: `ANALYZE_INLINE=0` starts `services/background_service.py`, a single
worker thread that drains a job queue in its own app context. The widget stores
the message, returns, and the score appears a moment later.

The widget POST no longer touches the provider at all when the worker mode is
on. `test_background_analyzer_scores_after_the_request` proves the request
returns before the (deliberately slow) fake client finishes, and that the
analysis row still lands.

`BackgroundAnalyzer.stats()` reports queue depth and processed/failed counts, so
a health endpoint can read it later.

**5. No rate limit on `/login`.**

Brute force was open. `web/security.py` now has one sliding-window limiter used
by three call sites: login (20 per IP per 5 min, 6 per IP+email), widget session
creation (10/min), and widget messages (30/min, the existing behaviour, now on
the shared limiter instead of a private dict).

It is in-process on purpose, matching the one-process deployment. Behind
gunicorn with several workers this must move to Redis — the function signature
would not change.

**6. The visitor token lasted seven days.**

Now `VISITOR_TOKEN_HOURS`, default 12. A widget session is a chat, not a login.

**7. No password reset and no way to change a password.**

Added `PasswordReset` (single-use token, 2-hour expiry, issuing a new one kills
the old), `POST /forgot`, `POST /reset/<token>` and `/account` for a
self-service change that requires the current password.

`/forgot` returns the same message whether or not the email exists — otherwise it
becomes an account-existence oracle. There is a test for exactly that.

There is no mailer, so `EXPOSE_RESET_LINK=1` shows the link on the page in
development. Set it to 0 in anything real and wire
`auth_service.request_password_reset` to an email.

## Smaller bugs

**8. The model lab scored with `rules=[]`.**

The one screen a supervisor opens to compare the model against the rules was
ignoring the workspace's rules. Now it passes them, so lab and desk agree.

**9. `reset_demo` was unreachable and wrong.**

It deleted `Analysis` and `Message` globally before `Conversation`, which breaks
nothing today but leaves orphan rows. Now it is a `flask reset-demo` command and
deletes in dependency order.

**10. Dead code removed.**

`auth_service.add_membership_silently` was being called through the wrong module
and doesn't exist there; the seeder now uses `workspace_service`. `web/security.py`
lost its unused tenant-lookup helpers and regained `commit()`.

## Deliberate non-goals

These are real gaps, just not ones I chose to close here, and they are written
down so nobody assumes they are done:

- **Email verification.** Signing up with an address you don't own works.
- **Two-factor auth.** No TOTP, no SMS.
- **Postgres.** SQLite with `pool_pre_ping` and a 20s timeout is the deployment.
  Multi-worker gunicorn on SQLite will hit `database is locked`.
- **Spreading the rate limiter across processes.** See item 5.
- **Downloading invoices as PDF.** The Billing page shows rows only.
- **Training anything.** Feedback rows are stored and a retrain request queues a
  review; no model is trained at runtime, and the UI says so.

## Test count

`74 -> 92`. The 18 new tests cover audit writes, impersonation being a POST,
reset single-use / expiry / invalidation, login and widget throttling, retention
delete and dry-run, background analysis ordering, the lab rules fix, and the
purge endpoint.
