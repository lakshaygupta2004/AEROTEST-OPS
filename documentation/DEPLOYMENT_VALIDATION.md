# Deployment validation — 30 November 2026

## Result

**Active hosted replay profile: 145 checks passed, 1 network-blocked check,
0 remaining functional assertion failures.** This is not a claim that disabled
live integrations or production requirements were tested.

| Target | Address |
|---|---|
| Frontend | <https://aerotest-ops.vercel.app/> |
| Backend | <https://aerotest-ops-backend.onrender.com/> |
| Replay workspace | <https://aerotest-ops-backend.onrender.com/demo> |
| Owner login | <https://aerotest-ops-backend.onrender.com/owner/login> |
| Poster | <https://aerotest-ops.vercel.app/poster.svg> |

Application source tested: `15c274c86b047e28c0330c573e5c3b1eca3fd1b7`.
The accompanying documentation/audit-tool update does not change application
behavior. [Machine-readable findings](deployment-audit.json) contain timestamps,
individual assertions and downloaded-file hashes, without owner credentials.

## Executed coverage

| Area | Verified behavior |
|---|---|
| Frontend | Meaningful page content, live backend links, stylesheet and original SVG |
| Public application | Home, runs, reports, replay workspace and all eight run stages |
| Input handling | Missing/invalid CSRF, source override, AI override, query and JSON overrides rejected |
| Access boundaries | Guest privileged/private routes denied; unsupported methods rejected; public evidence immutable |
| Owner access | Incorrect password rejected, correct login succeeds, secure/HTTP-only session, logout revokes access |
| Integration gate | Owner authentication does not enable hosted Jira/OpenAI/browser actions; policy gate remains closed |
| Replay | Fixed synthetic fixture generated/reused; no Jira source or LIVE classification; one passing replay pytest case |
| Design integrity | Nonempty requirements/scenarios/cases, valid references, nonblank steps and expected observations |
| Downloads | 32 artifacts retrieved successfully; workbook, RTM, JSON/XML, logs, packages and reports checked |
| Archives | ZIP integrity, safe member paths, credential/cache exclusions and Report Pack hashes |
| Evidence | Execution-manifest hashes, pytest node mapping and unchanged artifacts after repeat submission |

The single passing replay case is not counted as 145 independent test cases.
The 145 count includes route, content, policy and integrity assertions.

### Network-blocked download

The `automation_script` download returned HTTP 403 with a `Zscaler/6.2` server
header and the page title **Internet Security by Zscaler**. This is recorded as
**BLOCKED**, not passed and not a proven Flask application defect. No alternative
route was used to bypass the policy. The network administrator must resolve that
restriction before this download can be verified from this network.

### Audit corrections and retained evidence

An earlier audit was interrupted by a transport read error. The tool now retries
transient **GET** transport errors at most three times; it never automatically
retries POST actions. A report-manifest comparison initially omitted the
published-copy alias for the Extent report. A separate read confirmed the expected
hash matched the downloaded report; the audit mapping was corrected. Original
interrupted/failing audit records remain in the ignored local handover directory.
The final audit was executed again after these corrections.

## Browser and responsive checks

- Frontend widths: **1440, 768, 390 and 320 pixels**.
- Requirements, test-case and report pages: **1440, 768 and 390 pixels** each.
- **13 page/viewport combinations** showed no document-level horizontal overflow.
- One main landmark and one H1 per sampled page; no duplicate IDs on sampled
  backend pages; no missing image alt attributes or unnamed frontend links.
- Skip-link activation reached `#main`; the next Tab focused the replay link
  inside main rather than returning through header navigation.
- Deployed poster decoded at **1200 × 630**. Its bytes were previously verified
  against the committed SVG.

These checks do not constitute exhaustive WCAG certification or spoken
screen-reader testing.

## Local regression

| Execution | Result |
|---|---|
| Full local suite | **1,101 passed; 1 failed by subprocess timeout; 1 skipped** |
| Isolated retry of the timed-out KEY-5 offline fixture | **1 passed** |
| New audit-tool unit tests | **4 passed** |

The full run was **not clean on its first execution**. The timeout occurred in
nested offline pytest execution; its isolated rerun passed without changing the
application. This does not establish that the underlying timing issue is resolved.
The skipped test concerns Windows symlink behavior. Local JUnit and console logs
are preserved but are not published because they contain machine-specific paths.

## Reproduce safely

From the project root with dependencies installed:

```powershell
python -m pytest tests -q
python tools\verify_deployment.py --output handover\deployment-audit.json
```

To include owner checks, supply a private local password file; do not put the
password itself in command arguments:

```powershell
python tools\verify_deployment.py --owner-password-file handover\hosting-private\owner-login.txt --output handover\deployment-audit.json
```

The audit targets the documented project endpoints, verifies TLS certificates
using the system trust store, runs serially, and refuses to continue if the hosted
integration policy is unexpectedly enabled. It does not change hosting settings,
call live integrations, or create arbitrary user-data runs.

## Remaining limits

- Live Jira, OpenAI, IRCTC browser and database actions were **not executed** in
  this hosted audit; they require separate owner configuration and authorization.
- KEY-7 retained fare selection remains unverified.
- Render Free may sleep and discard local state. Durability, uptime, load capacity,
  cloud browser/database resource sufficiency and production readiness are not certified.
- Historical local acceptance evidence remains separate from current hosted
  synthetic replay. No failed or blocked result was relabelled as passed.
