<div align="center">

# AEROTEST OPS

### From requirements to evidence.

**Six agents. Traceable decisions. Human-reviewed automation.**

[Live website](https://aerotest-ops.vercel.app/) · [Try replay](https://aerotest-ops-backend.onrender.com/demo) · [Backend](https://aerotest-ops-backend.onrender.com/) · [Owner login](https://aerotest-ops-backend.onrender.com/owner/login)

[![AEROTEST OPS — six-agent test operations workflow](web/poster.svg)](https://aerotest-ops.vercel.app/)

**Python · Flask · LangGraph · Selenium · pytest · Excel/RTM**

[Architecture](#architecture) · [Source code](#frontend--backend-source) · [Quick start](#run-locally) · [Verification](documentation/DEPLOYMENT_VALIDATION.md) · [Handover](HANDOVER.md)

</div>

---

## What it does

AEROTEST OPS turns story inputs into structured requirements, scenarios, test cases,
automation decisions, execution evidence and traceability reports. The public
workspace uses a fixed **synthetic offline replay**; owner-only capabilities are
protected separately.

| Capability | What you can inspect |
|---|---|
| **Requirements → cases** | Story-scoped IDs, observable expectations, steps and test-data strategy |
| **Automation decisions** | Eligibility, exclusions, package manifests and handoff evidence |
| **Execution evidence** | pytest HTML, JUnit XML, logs and checksummed artifacts |
| **Reporting** | Six-agent Excel workbook, RTM, executive summary and Report Pack |
| **Human review** | Controlled defect lifecycle and explicit approval boundaries |
| **Honest results** | REPLAY, LIVE and DISCOVERY_EVIDENCE remain distinct |

## Live deployment

| Component | URL | Hosting |
|---|---|---|
| **Frontend** | [aerotest-ops.vercel.app](https://aerotest-ops.vercel.app/) | Vercel Hobby |
| **Backend application** | [aerotest-ops-backend.onrender.com](https://aerotest-ops-backend.onrender.com/) | Render Free · Docker · Flask |
| **Replay workspace** | [Create or open the synthetic run](https://aerotest-ops-backend.onrender.com/demo) | Credential-free, isolated and bounded |
| **Owner workspace** | [Protected sign-in](https://aerotest-ops-backend.onrender.com/owner/login) | Authentication plus a separate integration gate |
| **Original poster** | [View SVG](web/poster.svg) · [Hosted download](https://aerotest-ops.vercel.app/poster.svg) | Original 1200 × 630 vector artwork |

> **Free-tier reality:** the backend may take time to wake up. Runs, reports and
> local database state can disappear after sleep, restart or redeployment.
> Privileged Jira/OpenAI/IRCTC operations remain disabled until owner configuration
> and explicit approval. This is not production certification.

## Architecture

```mermaid
flowchart LR
    Visitor[Visitor] --> Web[Vercel frontend]
    Web --> App[Render Flask backend]
    App --> Public[Isolated synthetic replay]
    App --> Auth[Owner authentication]
    Auth --> Gate[Explicit integration policy]
    Public --> Agents[Six-agent workflow]
    Gate --> Agents
    Agents --> Evidence[Reports, workbooks and RTM]
    Evidence --> Store[Ephemeral run storage]
```

| Agent | Responsibility |
|---|---|
| **1 · Requirements** | Extract and structure source-backed requirements |
| **2 · Scenarios** | Design atomic, traceable scenarios |
| **3 · Test cases** | Produce executable steps and expected observations |
| **4 · Automation** | Assess eligibility, generate packages and validate handoff |
| **5 · Execution** | Execute the permitted mode and capture evidence |
| **6 · Reporting** | Consolidate results, coverage, workbooks and traceability |

## Frontend & backend source

Both components are included in **this repository**.

```text
AEROTEST-OPS/
├── web/                 # Vercel frontend, build checks and original poster
├── ui/                  # Flask backend, templates and hosted access boundary
├── agent_platform/      # Six-agent orchestration, services and guardrails
├── deployment/render/   # Container runtime and ephemeral database bootstrap
├── java-automation/     # Java/Selenium baseline and configuration example
├── tests/               # Local regression and hosted-boundary tests
├── tools/               # Reproducible deployed-profile audit
├── documentation/       # Architecture, contracts and validation notes
├── OPERATIONS.md        # Detailed workflow and configuration reference
└── HANDOVER.md          # Setup, delivery scope and remaining limitations
```

Browse: [frontend](web/) · [backend](ui/) · [agent services](agent_platform/) · [deployment setup](deployment/README.md).

## Run locally

The validated local interpreter is **Python 3.14.8**. Start in a PowerShell terminal:

```powershell
git clone https://github.com/lakshaygupta2004/AEROTEST-OPS.git
Set-Location AEROTEST-OPS
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe run_local_demo.py --replay
.\.venv\Scripts\python.exe -m ui.app
```

Open `http://127.0.0.1:5000/`. The example configuration starts offline.
The private reference workbook is optional: a public checkout generates a clean
application-owned workbook layout. See [HANDOVER.md](HANDOVER.md) for Java setup
and configuration details.

## Test and verify

```powershell
# Local regression; does not grant permission for live operations
.\.venv\Scripts\python.exe -m pytest tests -q

# Bounded deployed-profile audit; no live integrations
.\.venv\Scripts\python.exe tools\verify_deployment.py --output handover\deployment-audit.json
```

Owner checks are optional and read the password from a private local file, never
from a command-line password argument. The [deployment validation report](documentation/DEPLOYMENT_VALIDATION.md)
records actual results, transport interruptions and remaining coverage limits.
A returned HTTP 200 alone is not a passing functional test.

## Access and safety

- **Visitors:** fixed synthetic replay, stage views and downloadable public evidence.
- **Owners:** authenticated application access; privileged operations have an
  independent deployment-policy gate and require appropriate configuration.
- **Never publish:** passwords, tokens, real configuration, private story snapshots,
  browser profiles or historical run data. Git and Docker exclusions are included.
- **Not performed:** authentication into IRCTC, passenger personal-data entry,
  booking, payment, cancellation or refund.
- **Open acceptance gap:** KEY-7 retained fare selection is not observable in the
  saved evidence. It is not silently converted to a pass.

## Documentation

[Handover](HANDOVER.md) · [Operations manual](OPERATIONS.md) · [Deployment](deployment/README.md) · [Architecture](documentation/ARCHITECTURE.md) · [Agent contracts](documentation/AGENT_CONTRACTS.md) · [Guardrails](documentation/GUARDRAILS.md) · [Implementation history](IMPLEMENTATION_REPORT.md)

Historical local evidence links may not resolve in a public clone because that
data is intentionally excluded. Public visibility is not an open-source license;
no license has been assigned by this handover.

---

<details>
<summary><strong>Detailed operations reference</strong> — workflows, defaults and historical scope</summary>

This project provides a locally runnable test operations platform for IRCTC Air. It combines a Java Selenium/Cucumber automation baseline, a Python-based agent platform, a LangGraph orchestration layer, FastMCP servers, and a Flask dashboard. The project is designed for offline demonstration and local execution without live booking flows.

## Scope

- Jira-style story intake and traceability
- Six-agent workflow for requirements, scenarios, cases, automation plan, execution, and report generation
- Read-only Jira MCP and artifact MCP servers
- Guardrails and sanitization for untrusted Jira text and generated automation
- Java automation copied from the existing IRCTC Air framework and kept separate from the original source
- Flask UI for mission control and report delivery
- Local demo and replay mode for safe validation

## Project structure

```text
IRCTC_AIR_TESTOPS_AI/
├── agent_platform/
│   ├── agents/
│   ├── guardrails/
│   ├── mcp_servers/
│   ├── orchestration/
│   ├── services/
│   ├── data/
│   ├── __init__.py
│   ├── config.py
│   └── models.py
├── java-automation/
├── ui/
├── documentation/
├── runs/
├── outputs/
├── evidence/
├── .env.example
├── requirements.txt
├── run_local_demo.py
├── README.md
└── HANDOVER.md
```

## Quick start

From a fresh PowerShell session, create and activate a project-local virtual environment:

```powershell
cd C:\SEG_Bridge_Course\AI_Course\Capstone\IRCTC_AIR_TESTOPS_AI
python -m venv .venv
.\.venv\Scripts\Activate.ps1
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
python -m pip install -r requirements.txt
python .\run_local_demo.py --replay
```

If you already activated the shared environment at `C:\SEG_Bridge_Course\AI_Course\Capstone\.venv`, keep using that environment: skip `python -m venv .venv` and `.\.venv\Scripts\Activate.ps1`, then run the remaining commands from the project directory. Do not try to activate the project-local `.venv` unless you created it first. The conditional `.env` copy preserves any existing local configuration.

The replay mode exercises the graph and validation flow without calling OpenAI, Jira, or the live IRCTC site. Each invocation writes `run.json`, `reports/executive-summary.json`, and `reports/rtm.json` beneath a timestamped folder in `runs/`. The RTM links generated requirements to scenarios and test cases.

### Optional OpenAI-compatible drafting

OpenAI-compatible analysis is not called by default. To opt in, configure an API key you are authorized to use in the local `.env`, then select **Use OpenAI for Agents 1–3** in the dashboard or pass `--use-openai` to `run_local_demo.py`. Set `OPENAI_BASE_URL` only when using an OpenAI-compatible endpoint; for example, a locally managed proxy may use `http://127.0.0.1:4000/v1`. Leave it blank for the default OpenAI endpoint. The dashboard shows whether a configured local proxy is reachable and stops an AI-backed action with a clear message before starting a run if it is unavailable. Keep API keys in `.env`, not source files, command history, or artifacts. Requests send the supplied story, requirements, scenarios, and test-design inputs to that provider and may incur charges.

The New Run page renders before requesting Jira projects or scanning prior Agent 1–3 bundles; both selectors populate asynchronously so slow Jira/MCP startup or artifact validation does not delay opening the form. Invalid saved bundles are logged with their run ID and excluded from the selectable sources.

The model provides structured drafts; the workflow validates requirement quotes and provenance, keeps scenario coverage linked to known requirement IDs, and rejects case steps with unsupported expected observations or prohibited booking/payment actions. If the requirement model returns a source index that is outside the supplied input, Agent 1 rebuilds requirements from the supplied source text and records the mapping issue as a clarification instead of failing run creation. Concrete runtime values are not required at design time when an approved Feature Examples, fixture, or dynamic-data strategy is available. Materially unresolved pass/fail behavior is marked **Needs clarification**; cases without a defensible observable result or a mandatory safe dependency are **Blocked**. Offline deterministic mode remains available without OpenAI credentials. If your environment uses a custom or missing CA chain, set `OPENAI_VERIFY_SSL=false` in `.env` to disable certificate verification for the local OpenAI client only; keep this disabled only for trusted local debugging and restore it to `true` in production or managed environments.

### Jira-backed analysis

The **New Run** form loads projects visible to the configured Jira account into a project selector. Choose a project, enter an issue key with the matching project prefix, and choose **Generate full outcome** to fetch the current issue read-only and generate the local run in one step; **Preview Jira issue** is optional. The dashboard reads Jira through the authenticated, loopback-only Streamable HTTP service at `JIRA_MCP_URL` using `JIRA_MCP_BEARER_TOKEN`. Start it with `python -m agent_platform.mcp_servers.jira_readonly`; the service uses `JIRA_URL`, `JIRA_EMAIL`, and `JIRA_API_TOKEN` from the local `.env`, and credentials are never included in run artifacts. The fetched summary, story context, named acceptance-criteria/business-rule/dependency fields, and Jira link are recorded with the local run. If Jira has no named acceptance-criteria field, explicit criteria listed after the user-story statement in the description are used as acceptance-criteria sources. Manual story details remain available by changing the source selection.

Each run detail page includes a chat assistant with an **All agents** scope and individual scopes for requirements, scenarios, test cases, automation, execution, and report outputs. It answers in plain English from that run’s agent artifacts and Jira evidence, and says when the available evidence is insufficient. Chat questions, conversation history, and the selected run context are sent to the configured OpenAI model; the assistant does not modify Jira or execute tests.

To fetch and analyze an issue from the command line:

```powershell
python .\run_local_demo.py --jira-issue KEY-1 --use-openai
```

This performs a Jira read and, with `--use-openai`, sends the story evidence to the configured OpenAI model (currently `gpt-4o-mini`). It generates requirements, scenarios, test-case artifacts with explicit data strategies, an executive summary, and an RTM. Cases remain blocked only when they lack a defensible expected result, a mandatory dependency, or a safe in-scope action; unresolved pass/fail details are marked for clarification. No IRCTC browser action, login, booking, or payment is performed; a generated scenario may only describe opening and closing the login popup boundary.

RTM display normalizes legacy path-only evidence entries using the matching
executed case and recorded execution mode. Actual `LIVE_BROWSER` evidence is
shown/filterable as LIVE, replay execution remains REPLAY, and unknown provenance
is NOT_RECORDED rather than an invented SYNTHETIC label. Explicit existing
classifications, including DISCOVERY_EVIDENCE, are preserved; viewing or filtering
the matrix does not rewrite historical RTM files.

### Authorized public pre-booking inspection

`agent_platform/services/public_prebooking.py` adds an explicitly authorized
one-way Results-page inspector. It checks rendered flight details, both price
sort directions, available airline/stops/departure/arrival/price filters,
dynamically selects the lowest currently rendered flight/fare, verifies positive
fare prices and names, opens the login popup, captures its blank controls, and
closes it to verify the Results page and selected flight are restored. It never
enters credentials or passenger details, authenticates, or submits a booking or
payment. A reviewer and explicit authorization are required before any browser
interaction; only the public IRCTC HTTPS one-way Results URL is accepted.

The Automation page offers a **separate opt-in pre-booking action** for
fresh one-way KEY-1/KEY-3 named source examples (LOWEST_PRICE or FIRST_AVAILABLE),
KEY-6 LOWEST_PRICE datasets, KEY-7's explicit lowest-available-fare acceptance
criterion, and source-backed round-trip KEY-2 FIRST_AVAILABLE journeys.
KEY-1/KEY-3 selectors preserve every named route, date offset, traveller mix,
class and explicit fallback; multi-offset datasets become separate examples.
Their seven core checks exclude Results filters/sorting not requested by those
stories. KEY-6/KEY-7 retain the full Results profile and additionally re-open the
same flight's fares after closing the popup: changed fare context fails;
multiple fares without an observable selected marker block retention. A unique,
unchanged available fare proves identity but is not labelled a selected marker.
KEY-2 requires explicit route/date offsets, adult/child/infant counts,
and cabin class in the selected dataset. The preferred class is used when
available; only its explicitly listed fallback is allowed when the preferred
class is absent. Counts are selector values only, never passenger details.
The Automation form lists named KEY-2 datasets found in the saved Jira source;
selecting another dataset changes only the approved run scope, not the raw story.
When a dataset omits its fare strategy, a separate unchecked-by-default approval
permits FIRST_AVAILABLE as `HUMAN_APPROVED_TEST_POLICY`. The reviewer, dataset,
and provenance are persisted in the run authorization, package scope, workbook
and reports. Without that approval the run is rejected before opening Chrome.
A missing cabin fallback remains empty and cannot be supplied by this approval.
The existing round-trip search-only mode retains its previous default scope.
Enable `AEROTEST_LIVE_LOGIN_POPUP_ENABLED` along with the
existing public-search flags, keep booking/payment/cancellation/refund disabled,
and enter a reviewer plus the per-run confirmation. This permits popup
inspection only, not authentication. The standard search-only button is unchanged.
Live requests run serially. Authorized KEY-7 pre-booking searches allow at most
90 seconds for a recognized results/error outcome; other searches retain their
existing wait. Expiry remains unrecognized/failed, never a pass. The bound is
recorded in the source scope. Already-live/immutable runs cannot be re-executed.
Unsupported stories or fare strategies are rejected before opening Chrome.

Round-trip inspection verifies source route/dates/counts/class, selects both
legs from current visible inventory (FIRST_AVAILABLE), validates onward and
return fare names/prices against the selected itinerary, opens the login popup
without entering credentials, and verifies both selected legs remain unchanged
after closing it. Both named source datasets have separate reconciled runs;
its scope does not claim round-trip filters/sorting or retained fare selections
after closure. Those remain explicit not-checked items rather than fabricated
coverage. Explicit inventory/fare
unavailability blocks dependent checks and preserves evidence.

The generated package includes the reviewed inspector; its JSON and six
supplemental screenshots (including outward fares and selected itinerary for
KEY-2) are validated, copied to Agent 5 evidence, checksummed,
and exposed on Automation, Execution, Evidence and Reports pages. Agent 6 includes
the details in the report/Report Pack and an **Authorized Public Prebooking**
workbook sheet without inflating independent test-case counts. No inventory or
an observed public search-error terminal state blocks downstream pre-booking
checks; neither is a fabricated pre-booking pass or product defect. A visible
Fare Unavailability Alert after Book Now is reported as `BLOCKED_FARE_UNAVAILABLE`,
not a missing login control or a successful popup check. Failed checks retain their
JSON/screenshots and create a pending Agent 4 defect for human review; failed or
blocked validation never publishes an executable package.

For a passed, verified KEY-6 pre-booking run, Reports and Evidence offer a separate
**Verify local MySQL evidence** action. Reviewer identity and explicit approval
are required. The adapter permits only the configured loopback database and
creates only `aerotest_evidence_verification`; existing business tables remain
untouched. Prepared insert/read operations use separate connections and a stable
run/dataset key. Matching retries are idempotent; conflicting records are not
overwritten. The screenshot must still match its validated SHA-256. Sanitized
PASS/BLOCKED/FAILED results are persisted as Agent 6 JSON, a separate workbook
sheet, and Report Pack evidence; prior reports are archived. This verifies local
evidence persistence, not the public IRCTC database, and never changes browser
case counts or converts replay to live. No database writes occur without approval.

The earlier standalone live validation is preserved under
`validation/PREBOOKING-20261126/attempt-3/`, with screenshots, JSON results, JUnit
and pytest HTML. This evidence does not relabel historical six-agent runs or
claim that all seven stories were retested. The
first two failed automation attempts are preserved alongside the final passing
attempt. Sticky sidebar filters may use explicitly recorded DOM-assisted clicks;
login/fare buttons never use that fallback. Price filtering uses native slider
dragging, and every resulting card is checked against the selected constraints.

### Source-backed negative examples and same-day discovery

For KEY-4 and KEY-5, Automation lists the named negative examples in the saved
Jira description. Choose a dataset and explicitly confirm the public negative
check. KEY-4 uses only supplied identical airport pairs; its existing +3-day
setup is labelled a safe test setup, not an invented Jira date requirement.
KEY-5 earlier-return runs retain the source route and invalid-date offsets.
Unknown, duplicated or unsupported source examples are rejected before browsing.
The generated browser fixture uses eager navigation plus explicit element/form
waits rather than waiting for unrelated external page resources to finish.

`same_day_discovery.capture_same_day` records a separate KEY-5 boundary
observation. It resets the form by navigating to the public homepage, uses
source-relative equal departure/return dates, and records ACCEPTED, REJECTED or
INCONCLUSIVE with `DISCOVERY_EVIDENCE` and screenshot hashes. Neither acceptance
nor rejection is an asserted product pass/fail; unavailable controls and browser
errors remain inconclusive, not defects. The default earlier-return dashboard
run does not silently include or pass this observation. Its independently
collected evidence is linked from the boundary acceptance report. For a fresh
discovery session, let the helper perform the sole initial navigation; the
verified MAA/BOM observation used normal page loading to avoid a premature
second eager navigation leaving the trip selector under a sticky header.
Unknown navigation/click failures remain INCONCLUSIVE; no overlay is removed
and no JavaScript click is used to force the trip selector.

### Single-paragraph Jira stories

Descriptions stored in one Jira paragraph are parsed locally when they contain
explicit section headings and numbered AC/BR statements. For example,
`Acceptance Criteria AC-01: Search works. AC-02: No results is valid. Business Rules ...`
is separated into source sections without editing Jira. Hyphenated source numbers
are preserved, while test data, out-of-scope statements, automation instructions,
and ambiguities stay outside acceptance criteria. Ordinary unlabelled prose is
not converted into invented requirements. Raw source text is unchanged, and
requirement lineage retains its original physical source-line index (multiple
criteria can share one line). Policy version `agents-1-to-3-2.9` prevents reuse of
older cached Agents 1–3 analysis; existing historical runs remain unchanged.
Parsing and Ready-case eligibility do not prove live execution or authorize it.

### Defect review lifecycle

The run Defects page shows summary counts, a pending-review queue, and separate
reviewed-defect cards instead of wide editable tables. Each card keeps evidence
classification, human approval, Jira synchronization, and rerun outcome distinct.
Expand the labeled sections to edit, accept/reject/ignore, inspect the audit
history, retry Jira, or request safe replay checks. Failed Jira synchronization
keeps the review decision and opens the retry controls; invalid edits retain
entered values in an expanded form. The observation form is collapsed by default.
The layout supports mobile screens and keyboard-operated disclosure controls.

Persisted actionable failures and manually submitted observations are stored per
run in `runs/<RUN-ID>/defects/pending.json`; the same stable defect ID is derived
from the story, stage, test case, category, and failure key, so repeated capture
of the same failure in that run updates its occurrence list instead of creating
another draft. Warnings, skipped work, and blocked/not-executed cases are not
failure results. Explicit Agent 4 source-data preflight mismatches (missing
source-backed data, unsupported airport codes, incorrectly identical airports,
or invalid return dates) are captured as pending Data defects before browser
execution. They retain the run's evidence classification and refresh the existing
workbook; generic locator/eligibility blockers do not create defects. A pending
preflight defect does not create a Jira issue without human acceptance and an
explicit confirmed Jira action.

Internal states are `PENDING_REVIEW`, `ACCEPTED`, `REJECTED`, `IGNORED`,
`CREATED`, `RETEST_REQUIRED`, `RETEST_PASSED`, and `RETEST_FAILED`. Decisions
and edits require a reviewer identity, use version checks, and append to the
audit history without replacing original failure details or evidence. Every
defect also retains the run's LIVE, REPLAY, or NOT_RECORDED evidence
classification; a replay rerun remains explicitly labelled REPLAY.
Accepted defects can be edited with changes synchronized to an already-linked
Jira issue. Jira creation is a separate explicit choice on acceptance (the
checkbox is unchecked by default); retrying a Jira write is also an explicit
confirmed action. Writes remain gated by `AEROTEST_LIVE_JIRA_ENABLED`, and
failed requests are recorded as retryable rather than reported as successful.
Defect synchronization requests the project's Bug issue type explicitly. The
project key is extracted from the source issue key (`KEY-1` → `KEY`). A
run-and-defect-scoped idempotency label prevents duplicate issues on retry
without linking another run's defect merely because its fingerprint matches.
Already-linked Jira issues retain their stored issue keys. Internal state changes
produce a recommended Jira action in Agent 6; automatic Jira status
synchronization is disabled by default through
`AEROTEST_JIRA_STATUS_SYNCHRONIZATION_ENABLED=false`. A created issue may be
transitioned manually by an authorized Jira user. A passing replay recommends
considering closure; a failing replay recommends reopening or leaving the issue
open. Neither recommendation triggers a Jira transition.

The **Defect Lifecycle** worksheet in the existing six-agent workbook contains
the decision flag, original failure, evidence references, Jira key, review
history, and latest rerun details. Updating a defect preserves a digest-named
workbook history copy before regenerating the current workbook and refreshing
published reports. Accepted defects can be rerun only through the safe REPLAY
workflow; the rerun run ID, timestamp, mode, and outcome remain linked to the
original defect. No live IRCTC action is performed by defect reruns.

**Link verified LIVE retest** does not execute anything. For an accepted defect,
enter a newer completed live run for the same story, the executed test case,
your reviewer identity, and an explanation of the mapping, then confirm. The
server verifies LIVE_BROWSER classification, run/case/node identities, manifest
checksums and run-local paths, executable-package checksum, execution status,
exit code, safe-action flags, and matching JUnit evidence. A defect with an
original case must match that case; source-data preflight defects must map to
the source-backed public capability and pass source validation. Unmapped generic
agent failures cannot be inferred fixed by an unrelated passing case.
A verified pass records `FIXED / RETEST_PASSED` for the selected scope only;
a matching failure records `STILL_FAILING / RETEST_FAILED`; a different failure
records `INCONCLUSIVE / RETEST_REQUIRED`. Original REPLAY/LIVE failure evidence
is never relabelled. The link includes reviewer, note, time, manifest hash and
target run hash; duplicate links are idempotent and stale updates are rejected.
The target run is not modified. Defect requests are serialized in the supported
single-process local Flask server; multi-worker deployment requires a shared
transactional store before it is supported.

**Read Jira workflow status** makes a minimal read-only request for the linked
issue's status, resolution and update time. It works independently of the Jira
write flag, requires explicit confirmation and a reviewer, and never changes the
internal retest outcome or sends a transition. Jira `Done` alone does not prove
a fix. On read failure, the last successful snapshot remains visible as stale
with the error; a subsequent successful read clears that error. Content sync
status and observed Jira workflow status are separate fields. The workbook
includes the observed status, resolution, read timestamp/state/error, and live
retest evidence details. Neither new action writes to Jira or starts a browser.

Jira issue creation and field updates are implemented, but automatic Jira
status transitions are intentionally not guessed. Configure the internal
accepted/rejected/ignored states against the Jira project's actual available
transitions before enabling status synchronization.

Start the local dashboard after creating a replay run:

```powershell
python -m ui.app
```

Open `http://127.0.0.1:5000` to view recorded runs, their traceability, and report artifact listings. Long-running form submissions show an action-specific progress message and suppress duplicate submissions. Generated Python files are available in a bounded, read-only Script Viewer; Agent 5 console and automation logs are shown as a size-limited terminal tail with common credential patterns redacted. The dashboard reads only local run artifacts; live execution remains disabled.

Dashboard state-changing requests require a session-bound CSRF token. The local
development process creates a fresh session signing key at startup, so a restart
invalidates existing sessions and users must reload open forms. For a deployment
with multiple workers, provide the same strong `AEROTEST_SESSION_SECRET` through
the process environment to every worker; do not commit it. The cookie is
HTTP-only and SameSite Strict. TLS and a secure cookie are required when serving
the application beyond local HTTP; these controls do not replace authentication.
The dashboard footer and `/api/health` expose a startup fingerprint of the
Python application and UI assets, not configuration or external dependencies.
Restart the process after changing application files.

The dashboard header includes an issue-key search. It searches locally generated runs and opens matching analysis results; when no local run exists, it opens a prefilled Jira-first run form without making an external request. The story output pages provide tabs for requirement analysis, scenarios, test cases, and the TraceQA assistant. Scenario rows can be filtered by scenario kind, and the requirement view groups sourced records by functional/non-functional requirements, acceptance criteria, business rules, and dependencies; missing source categories are explicitly labeled as not specified.

When Jira marks traveller limits as application-observed, the source ambiguity is retained and linked to the traveller-constraints scenario rather than treated as a business rule or a separate blocked test. Test design is Ready to observe and record the limits; if an unsupported combination cannot be identified at execution time, the check must be reported as inconclusive, not passed. No numeric limits are assumed.

### Per-run six-agent Excel workbook

Every generated run creates `runs/<RUN-ID>/reports/agent-workflow.xlsx` and `runs/<RUN-ID>/reports/rtm.xlsx`, both downloadable from the run detail page. The six-agent workbook contains separate worksheets for **Agent 1 Requirements**, **Agent 2 Scenarios**, **Agent 3 Test Cases**, **Agent 4 Automation**, **Agent 5 Execution and Defects**, **Agent 6 Report and RTM**, **Evidence Manifest**, and **Agent 6 Extent**. The dedicated RTM workbook has a coverage summary and a requirement-to-scenario-to-test-case traceability sheet. Agent 4 also saves a Gherkin script preview derived from Ready cases under `runs/<RUN-ID>/automation/`; it is not applied to the Java project and requires step-definition mapping and explicit approval before it can be used. Agent 5 is not invoked for a preview, and no defect-free result is implied. Java changes and live IRCTC activity are not performed by workbook generation.

### Agent 6 Extent-style report and Report Pack

When a run has a parseable JUnit testcase and a matching persisted execution summary, Agent 6 creates `outputs/<RUN-ID>/AEROTEST_OPS_Extent_Report.html` and `outputs/<RUN-ID>/AEROTEST_OPS_Report_Pack.zip`. A status conflict, invalid evidence checksum, or missing test result prevents the report from being marked available. The HTML report is self-contained for its styles, filtering, and recorded screenshots; it summarizes persisted requirements, scenarios, test cases, JUnit outcomes, RTM metrics, Agent 4 exclusions, review records, and artifact SHA-256 values. It keeps `LIVE`, `REPLAY`, and mixed agent evidence distinct and does not infer a live pass from replay output.

The report is also copied under `runs/<RUN-ID>/reports/` and added to the Agent 5 evidence manifest, six-agent workbook, run artifact registry, Reports & Exports, and the Report Pack ZIP. Its View and Download links are shown only while the physical file, validated-result count, size, and registered SHA-256 all match. The Report Pack includes an internal checksum manifest and is reopened for ZIP integrity validation before publication. Native pytest HTML and JUnit XML remain available separately and are included in the pack when registered.

If a run was initially published as `NOT_EXECUTED`, final `LIVE` or `REPLAY` publication may replace only artifacts whose prior checksum manifest verifies that exact run-scoped file and classification. When a run already has `REPLAY` evidence, later `LIVE` artifacts are kept separately under that run's `LIVE/` publication subdirectory when paths collide; unchanged replay files remain replay-classified. Regenerated Extent reports and Report Packs use the matching classification subdirectory when an existing report is associated with a different class. Per-run checksum manifests can therefore contain multiple evidence classifications. Modified prior files are left untouched and omitted from the refreshed manifest with a warning; untracked artifacts remain subject to the normal validation checks. KEY-6 live support is limited to source-backed public search and Results-page terminal-state preflight; it does not claim that filters, sorting, fare selection, popup behavior, or evidence-store persistence were validated.

The Agent 3 worksheet lists each test step on its own row, with additional rows for test-data fields and rules as needed. Its execution-result cells are initially blank; a selection there is not evidence that a test was executed.

The current Agent 4 output is an unvalidated preview, not an automation plan package. New replay runs report `AUTOMATION_PLAN_NOT_CREATED`; Agent 5 is `NOT_ELIGIBLE` and is not invoked. Authenticated approval and the build-gated automation package are not yet implemented.

The requested target for future Agent 4 packages is Python Selenium and pytest, not Java. Conservative URL, access-state and observed-attribute candidate policies exist, but are not yet connected to an isolated Selenium discovery session. They do not verify locators or create evidence, a locator registry, a Python project, or a ZIP. The existing Gherkin preview is legacy output only.

New runs persist schema-checked input records in a run-scoped SQLite artifact store and produce `agent4/automation-intake.json` with checksums, structural exclusions and candidates requiring review. The same store implementation is exposed by Artifact MCP; local replay uses it in-process, not over MCP transport. Checksums and structural checks do not prove source grounding, cross-story data safety or semantic correctness, and intake does not authorize code generation or execution.

The standard Jira/manual replay continues to report structural screening separately. The deterministic offline Agent 4/5 acceptance flow is available as `python run_local_demo.py --agent4-replay-fixture --run-id RUN-YYYYMMDD-HHMMSS`. It writes a Python 3.14 project, verified replay-fixture locator evidence, Plan and executable ZIPs, a policy decision, a typed Agent 5 handoff, replay pytest reports, and Agent 6 RTM/report artifacts. Its replay approval does not permit live IRCTC access.

The separately gated live-homepage milestone is available as `python run_local_demo.py --agent4-live-one-way --run-id RUN-YYYYMMDD-HHMMSS --source-replay-run-id RUN-20261118-135216`. It validates and re-checks the source live locator evidence, migrates locator records to the `AEROTEST_LOCATOR_POLICY` authority, generates and checksums a fresh Python package, and permits exactly `KEY-1-TC-001` against the allowlisted public homepage. The test only selects the visible One-Way label and verifies its associated control; it does not submit Search or access login, passenger, fare, booking, payment, cancellation, or refund flows. This command performs a real public-site interaction and may fail if the site, network, browser, or policy prechecks are unavailable. A live locator discovery or an approved package alone is not live test execution. If a run stops after pytest produced complete browser evidence but before Agent 6 reporting, `--resume-live-execution` revalidates the captured package, JUnit, browser metadata, and screenshot, then finalizes the reports without reopening a browser or rerunning the test.

The package-integrity service can create and independently reopen a ZIP with a SHA-256 inventory, rejecting unsafe or ambiguous paths, symlinks, oversized entries, unexpected files and checksum mismatches. It is not yet connected to the workflow: integrity alone does not establish a safe, approved, executable package or validate generated tests.

The live locator-verification helper checks candidates derived from an observed Selenium element on an already-open approved public page. It does not navigate, identify controls for test steps, recreate page states or capture live evidence. The replay acceptance flow verifies its locator against a checksummed local HTML fixture and is explicitly not live discovery.

New runs record source, parsed acceptance-criteria and business-rule, and generated-requirement SHA-256 checksums in `stories/<STORY-ID>/source-snapshot.json`. A Jira checksum covers requirement-relevant fields returned by the Jira client, not every Jira field. Snapshots are not a validated baseline: comparison, incremental regeneration, stable cross-run IDs, and execution-result invalidation are not implemented.

The RTM reports requirement-to-case mapping, executable design, automation candidacy, automation implementation, execution, pass, and evidence completeness separately. A mapped requirement is not by itself evidence that its test is executable, automated, or passed. See [the Agents 1–3 quality correction report](./documentation/AGENTS_1_TO_3_QUALITY_CORRECTION.md) for the KEY-5 historical comparison, the remaining source ambiguities, and the offline regression evidence.

## Defaults

```env
OPENAI_API_KEY=
OPENAI_MODEL=gpt-4o-mini
JIRA_URL=https://your-site.atlassian.net
JIRA_EMAIL=
JIRA_API_TOKEN=
JIRA_MCP_URL=http://127.0.0.1:8000/mcp
ARTIFACT_MCP_URL=http://127.0.0.1:8001/mcp
LOG_LEVEL=DEBUG
FLASK_HOST=127.0.0.1
FLASK_PORT=5000
MAX_PARALLEL_STORIES=3
SELENIUM_PARALLEL=false
SELENIUM_THREAD_COUNT=1
CHECKPOINT_DATABASE=sqlite:///agent_platform/data/checkpoints.db
```

## Safety rules

- Live Jira, OpenAI, and IRCTC public search/results capabilities are feature-gated and configured in `.env`.
- Live IRCTC validation is story-scoped and ends on the public Results page or a documented invalid-form rejection.
- Booking, payment, cancellation, passenger, and refund actions are outside this validation boundary; a feature flag does not grant authorization for them.
- Replay execution is never represented as live execution.
- Live booking, payment, and personal data flows are forbidden.
- A fresh temporary Chrome profile is used for each live search/results validation.
- The live search/results runner fails closed unless a Ready case has explicit supported route, date, and traveller data, a Results-page expected outcome, live-verified locators, and an exact case-to-test mapping.
- Live case selection maps supported stories to distinct public capabilities: KEY-1 and KEY-7 one-way searches, KEY-2 round-trip search, KEY-3 traveller-count/class selection, KEY-4 identical-route validation, and KEY-5 earlier-return-date validation. Inputs are derived from that run's story source; an unsupported or incomplete scope is blocked rather than substituted with a fixed route.
- Standard search-only scope remains unchanged. The separately approved pre-booking action supports source-defined KEY-1/KEY-2/KEY-3 traveller counts and cabin choices, and checks the visible total and Results consistency. No passenger names or other personal details are entered. See the named-example acceptance reports for the exact datasets actually executed.
- Live browser checks do not select fare options, open login, enter credentials, or perform booking, payment, cancellation, or refund. KEY-6 results filters/fare behavior are not implied by the public-search baseline and require their own dedicated live test.
- Each run permits at most one live attempt; create a new run instead of retrying a run with a recorded live attempt.
- Agent 5 reuses Agent 4's captured execution reports and evidence; it does not repeat the browser test.
- Agent 6 renders an orchestration graph in the run report and records the same ordered Agent 1–6 hand-offs, run-derived statuses, evidence classifications, and available outputs in the six-agent workbook.
- All Jira text is treated as untrusted input and is sanitized before agent use.
- Only the copied `java-automation` project is edited by automation logic.
- Replay mode is the default safe validation path.

## Validation

```powershell
python -m pytest -q
```

This project incorporates a deterministic local baseline and stubbed service layer for offline validation, with the Java automation baseline copied from the original project and left unchanged in its source location.

</details>
