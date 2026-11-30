# Optional free hosted deployment

Architecture: the static `web/` site runs on Vercel and links directly to a
separate Render Free Docker backend. Long-running operations do not pass through
Vercel Functions. No paid resource is required by this configuration; provider
quotas still apply. Deployment success must be verified, not inferred from these
files.

## Explicit limitations

Render Free has limited CPU and 512 MB RAM. It sleeps after inactivity and loses
local files on restarts, redeploys and spin-downs. Runs, SQLite state, reports and
the local evidence database are **ephemeral**. Browser/Java jobs may exceed free
resources; installed tools are not proof those jobs passed. This is not a
production configuration. KEY-7 fare-selection retention remains unverified.

## Render configuration

- Source: this repository's `main` branch.
- Runtime: Docker; Dockerfile: `deployment/render/Dockerfile`.
- Build context: repository root; leave Root Directory empty.
- Compute: **Free**; do not attach a paid disk or enable autoscaling.
- Health path: `/api/health`.
- No Docker command override: use the image entrypoint.
- Region: choose a supported region appropriate for your users.

Generate local owner configuration without printing secret values:

```powershell
python deployment\create_owner_config.py
```

The command refuses to overwrite existing files. Privately add the two values
from `handover/hosting-private/render-secrets.env` to Render environment variables.
Keep `owner-login.txt` private; it contains the owner login password. Both are
ignored by Git and Docker. Never upload the full local `.env` or historical data.

`AEROTEST_HOSTED_MODE=true` enables the hosted boundary. `/demo` permits only a
fixed synthetic offline replay, serialized and capped at one generation attempt
per ephemeral volume. A completed public demo is reused. No Chrome, Java, Jira or
OpenAI is needed for this public flow. Private owner runs are excluded from public
lists and direct run/artifact access. Unknown privileged routes fail closed.

Owner login is at `/owner/login`; logout and state changes remain CSRF protected.
`AEROTEST_OWNER_PASSWORD_HASH` must be a Werkzeug password hash and
`AEROTEST_SESSION_SECRET` must be a stable random value of at least 32 characters.
Missing owner configuration never grants privileged access. Sessions use secure
cookies in hosted mode, so use HTTPS. Do not disable TLS to bypass login issues.

All external integrations are initially disabled. Owner login alone does not
enable them: `AEROTEST_HOSTED_INTEGRATIONS_ENABLED=true` and the relevant existing
integration flags and valid owner-configured credentials are separately required.
Never enable booking/payment/cancellation/refund for this deployment. Do not copy
local Jira/OpenAI credentials automatically into cloud hosting.

The container includes Chromium, its driver, Java 21 and the MySQL JDBC driver.
It uses one Gunicorn worker, two threads and bounded operation timeouts. Do not
increase worker count without shared transactional coordination.

An optional **ephemeral MariaDB (MySQL-compatible)** store starts on loopback when
`AEROTEST_LOCAL_DB_ENABLED=true`. It uses generated local-only credentials and a
limited application database user. It is not the original machine's MySQL server;
no historical database is migrated. Startup creates the empty schema only;
evidence-table records still require the existing explicitly authorized owner
workflow. If database startup fails, the web application can serve replay while
persistence remains unavailable. Set the flag to `false` if free-tier memory is
insufficient; document that limitation rather than claiming persistence passed.

## Vercel configuration

Import the same repository with Root Directory `web`. Use the dependency-free
build defined there, output directory `dist`, Node 24, and an HTTPS `BACKEND_URL`
pointing to the actual verified Render service. The build rejects a missing or
unsafe URL. The public site and original poster disclose hosting limitations and
link directly to the protected backend, not to a fabricated demonstration URL.

## Required verification

Check public health, guest denial of privileged/private resources, owner login,
fixed replay creation/reuse, and byte-for-byte report downloads. Record actual
live integration results separately; deployment and dependency presence are not
end-to-end acceptance. Recheck credentials and run visibility after restarts.
Do not claim persistent storage, production readiness or formal accessibility
certification from a successful free-tier demo.
