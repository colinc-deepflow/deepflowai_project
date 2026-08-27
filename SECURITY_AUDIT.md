# DeepFlowAI Dev — Safety & Quality Audit
Date: 2026-07-10
Scope: `deepflowai-dev` (Flask marketing site + dashboard + AI agent backend)

## Critical

**1. AI endpoints are fully public — no auth, no rate limit**
`/ai/ask` and `/ai/run` (`app/blueprints/ai/routes.py`) accept unauthenticated POST requests from anyone on the internet and forward the prompt straight to your internal vLLM server. No login check, no API key, no rate limiting.
Risk: anyone can run unlimited free inference on your GPU box, use it to generate arbitrary content "as DeepFlowAI," or just hammer it to run up cost/load.
Fix: require an API key or login on both routes, add rate limiting (Flask-Limiter).

**2. Contact form can be used to relay email to arbitrary addresses**
`/contact` lets a submitter set `email` to anything. `contact_service.py` then sends a "Thank you for contacting DeepFlowAI" email to that address, generated partly from AI output, from your domain, through your SMTP relay — with no CAPTCHA, no rate limit, no validation that the email even looks real.
Risk: this is an open relay pattern. Someone can use your form to send AI-generated emails "from DeepFlowAI" to any inbox — phishing/spam risk to your domain's sending reputation, and possible SMTP relay abuse.
Fix: validate email format, add rate limiting per IP, consider CAPTCHA, and separate "send to submitter" from raw form input (require confirmation or verified sender step).

**3. Email header injection risk**
`email_service.py` sets `message["To"] = recipient` directly from user-submitted contact form data with no sanitization. If `email` contains a newline, this is a classic header-injection vector (could add extra recipients/headers).
Fix: validate the email against a strict format regex before it's ever used as a header value.

**4. `/devtools/send-test-email` is public, unauthenticated, and a GET request**
Anyone who finds this URL can trigger a real email send through your SMTP relay, repeatedly, for free — and GET requests shouldn't have side effects at all.
Fix: remove this route from anything that ships to production, or gate it behind auth + make it a POST.

**5. Dashboard has no login check**
`/dashboard` and `/dashboard/projects` (`dashboard/routes.py`) render internal project data (client names, emails, phones, AI triage notes) to anyone who hits the URL — no `@login_required`, even though the codebase has `Flask-Login` and a full `User`/passkey model ready to use.
Fix: wire up `LoginManager` in `create_app()` and add `@login_required` to every dashboard route before this goes anywhere near production.

## High

**6. Secrets get baked into the Docker image**
`Dockerfile` does `COPY .env /app/.env` — this permanently bakes whatever secrets are in `.env` at build time into an image layer. If that image is ever pushed to a registry or shared, the secrets go with it, even if `.env` is later changed.
Fix: drop that COPY line entirely — `docker-compose.yml` already mounts `.env` via `env_file`, so it doesn't need to be in the image.

**7. Weak default `SECRET_KEY`**
`app/__init__.py` falls back to the hardcoded string `"deepflow-dev-secret"` if `SECRET_KEY` isn't set. `.env.example` ships with it blank. If this ever runs in production without someone explicitly setting a strong key, session/cookie signing is predictable.
Fix: make the app refuse to start if `SECRET_KEY` isn't set in a non-dev environment.

**8. `webhook_bp` is broken and not wired in**
`app/blueprints/webhook/routes.py` imports `create_contact` from `contact_service.py` — but that function doesn't exist there (only `get_or_create_contact` does). This blueprint also isn't registered in `create_app()`, so it's currently dead code — but if someone registers it later without noticing, the app will crash on import.
Fix: either remove this blueprint or fix the import and register it properly.

## Medium

**9. `project_service.py::create_project()` is broken**
It builds `Project(name=..., client=..., description=...)` but the `Project` model has no `name`, `client`, or `description` columns — it's `project_name`, `client_name`, `business_name`, etc. This function isn't called anywhere right now, but it will raise a `TypeError` the moment something calls it.
Fix: rewrite to match the real model fields, or delete if unused.

**10. No rate limiting anywhere**
None of `/contact`, `/ai/ask`, `/ai/run`, or `/devtools/send-test-email` have any throttling. Combined with #1/#2/#4 above, this means cost and spam abuse have no ceiling.
Fix: add Flask-Limiter (not currently in `requirements.txt`) with sane per-IP limits.

**11. DB SSL hostname check can be silently disabled**
`db.py`'s `_connect_args()` allows `DB_SSL_CHECK_HOSTNAME=0` to turn off hostname verification on the DB TLS connection. Not exploitable unless someone sets that env var, but it's a footgun worth flagging rather than leaving undocumented.

## Good practices already in place
- SQLAlchemy ORM used throughout — no raw SQL string concatenation found, so no SQL injection risk spotted.
- Jinja2 templates never use `|safe` — default autoescaping protects against XSS in rendered HTML.
- `.gitignore` correctly excludes `.env`, keys, certs, and backups.
- Passkey/WebAuthn tables and password hashing (`werkzeug.security`) are modeled properly, even though not yet wired into route-level auth.
- AI service calls (`ai.py`) have solid error handling — timeouts, connection errors, and bad JSON responses are all caught and surfaced cleanly rather than crashing.

## Recommended order of fixes
1. Lock down `/ai/ask`, `/ai/run`, `/devtools/send-test-email` (auth + rate limit) — highest abuse risk, easiest fix.
2. Add `@login_required` to dashboard routes.
3. Fix email header injection + validate contact form email.
4. Remove `.env` from the Docker image.
5. Enforce a real `SECRET_KEY` in non-dev environments.
6. Fix or delete the broken `webhook_bp` and `project_service.create_project`.
