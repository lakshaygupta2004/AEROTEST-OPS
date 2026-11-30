# AEROTEST OPS — project handover

## Hosted demonstration

- [Vercel public site and original poster](https://aerotest-ops.vercel.app/)
- [Render backend](https://aerotest-ops-backend.onrender.com/)
- [Public synthetic replay](https://aerotest-ops-backend.onrender.com/demo)
- [Protected owner login](https://aerotest-ops-backend.onrender.com/owner/login)

The user explicitly accepted free-tier sleeping services and loss of local data.
Public visitors cannot execute live integrations or view private owner runs.
Owner login and external-integration enablement are separate gates; credentials
must be configured privately by the owner. See [deployment instructions](deployment/README.md).
The hosted release does not resolve the KEY-7 acceptance gap or certify production
readiness, full accessibility, or cloud browser/database execution.

## Delivery scope

The public repository contains the application source, offline regression tests,
Java automation source, configuration examples and documentation. It deliberately
excludes credentials, local identity/cache databases, browser profiles, original
workbooks, Jira source snapshots, live screenshots, run history and generated
reports. Those remain in the original local project, unchanged. When the private
reference workbook is absent, reporting generates a clean application-owned
layout; an existing reference workbook still must match its inspected checksum.
The optional private-template style-preservation test is skipped in a public
checkout, while public-layout tests remain runnable. Historical links
under `runs/`, `outputs/`, `evidence/` and `validation/` in implementation notes
refer to that local evidence and are not public downloadable artifacts.

This is a functional local-development handover, **not production certification
or complete live-story acceptance**. No open-source license is assigned by this
handover; repository visibility alone does not grant redistribution rights.

## Start from a fresh checkout

Validated local interpreter: Python 3.14.8. This is an observed environment, not a
claim of compatibility with every Python version. Git, Chrome and matching browser
driver support are needed for applicable browser workflows. Java automation also
requires a compatible JDK and Maven; local MySQL evidence uses Java 21+ and the
existing MySQL JDBC dependency documented in the Java project.

```powershell
git clone https://github.com/lakshaygupta2004/AEROTEST-OPS.git
Set-Location AEROTEST-OPS
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe run_local_demo.py --replay
.\.venv\Scripts\python.exe -m ui.app
```

Open `http://127.0.0.1:5000/`. The configuration example starts with live
integrations disabled. Configure your own Jira site and credentials locally;
no private Jira tenant is a source-code default. Enable only the integrations
explicitly authorized for your environment. Never commit `.env` or real secrets.
Use a stable random `AEROTEST_SESSION_SECRET` when restart-stable sessions are
required; keep it outside version control.

Optional Java setup:

```powershell
Copy-Item java-automation\src\test\resources\config.properties.example java-automation\src\test\resources\config.properties
```

Edit the ignored local properties file with an authorized local database user.
Supply the database password privately using the documented environment/config
mechanism. Do not run live Java/browser scenarios without reviewing their scope.

Run local tests separately from the Flask server:

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
```

Dependencies use the existing project's version ranges, not a frozen deployment
lockfile. A new installation must be validated; historical test counts do not
prove every future dependency resolution works.

## Public-checkout validation

The staged public source was exported to a separate clean directory without local
credentials, run history or the private workbook. **18 targeted tests passed,
1 optional private-template test skipped**, and `run_local_demo.py --replay`
completed with generated report artifacts. The six template tests also passed
in the original environment, including private-template preservation. Validation
used the existing configured interpreter; it is not a fresh dependency-install
or production-deployment certification.

## Acceptance status at handover

- Last full local regression before the final narrow changes: **1,009 passed,
  1 skipped**. The skip concerns Windows symlink behavior.
- Fare-unavailability classification change: **156 focused tests passed**.
- Bounded KEY-7 search-wait change: **50 focused tests passed**.
- KEY-1/KEY-3: eight named live examples independently reconciled.
- KEY-2: both required round-trip datasets verified within the approved scope.
- KEY-4: three identical-route negatives verified.
- KEY-5: earlier-return negatives verified; same-day observations are discovery,
  not assumed acceptance/rejection passes.
- KEY-6: live Results/fare/popup checks and isolated local MySQL insert/read-back
  passed. Its unique unchanged available fare did not expose a selected marker.
- **KEY-7 remains blocked on fare-selection retention.** The latest attempt
  passed 13 supplemental checks, including popup open/close. Three fare choices
  were visible after closure but no selected-state evidence established retained
  selection. JUnit records one skipped case, not 13 independently passing tests.
  Offline evidence review found no alternative proof. No automatic retry loop
  is running.

Do not relabel REPLAY as LIVE, discovery observations as acceptance passes, or
PARTIAL requirement/case coverage as complete. Authentication, passenger personal
data entry, booking, payment, cancellation and refund remain outside the approved
live scope. Human review remains required for Jira defect publication.

## Remaining accessibility work

Historical checks sampled landmarks, labels, keyboard navigation, contrast and
responsive layouts. They did **not** establish exhaustive WCAG conformance.
Before an accessibility sign-off:

1. Agree the target WCAG version/level and supported browsers/assistive technology.
2. Test all critical workflows with a screen reader and keyboard only, including
   form errors, asynchronous status announcements, disclosures and modal focus.
3. Complete zoom/reflow, text spacing, high-contrast and contrast checks across
   every relevant state; include current defect and MySQL evidence controls.
4. Record reproducible issues, fixes and retest evidence. Automated scans alone
   are not certification.

## Remaining deployment-readiness work

The supported runtime is currently a local, single-process Flask development
server. Before networked or multi-user deployment:

1. Select the target hosting model and production WSGI server; define TLS,
   reverse-proxy settings, access controls and secure-cookie policy.
2. Replace process-local concurrency guards and file-based run updates with
   shared transactional coordination before enabling multiple workers. Current
   Python locks do not coordinate separate processes.
3. Establish stable secret management, least-privilege integration accounts,
   rotation, logging redaction and environment-specific configuration.
4. Define durable artifact storage, retention, backups, restore verification,
   job recovery, readiness/liveness checks and operational alerts.
5. Validate dependency reproducibility, load/concurrency, restart/recovery,
   rollback and a deployment runbook against agreed acceptance targets.

No production deployment, destructive migration, permission expansion or new
live test is authorized merely by this handover.

## Navigation

- [README](README.md): workflows and configuration.
- [Architecture](documentation/ARCHITECTURE.md): components and boundaries.
- [Agent contracts](documentation/AGENT_CONTRACTS.md): workflow contracts.
- [Guardrails](documentation/GUARDRAILS.md): safety constraints.
- [Implementation history](IMPLEMENTATION_REPORT.md): historical local evidence;
  some linked artifacts are intentionally excluded from the public repository.
