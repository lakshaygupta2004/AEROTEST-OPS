# AEROTEST OPS Completion Plan

## Final verification update — 2026-11-26

The agreed public-safe validation phase is complete: 469 local regression tests
passed, seven fresh bounded live-story tests passed, 105 downloads were
byte-verified, and browser/RTM acceptance checks were completed. See the
[current implementation report](IMPLEMENTATION_REPORT.md) and
[validation evidence](validation/VALIDATION-20261126-FINAL/).
Full-story Agent 6 coverage remains intentionally PARTIAL; prohibited flows,
formal screen-reader certification, and production deployment are not covered.
The plan below is historical scope/background, not a claim that every expanded
operating requirement has been production-certified.

## Historical understanding

AEROTEST OPS is a dependency-aware Flask agent platform that reads Jira requirements through an authenticated, local, read-only MCP service and turns them into traceable QA artifacts across six agents: requirements, scenarios, test cases, automation, execution, and reporting. It must not be designed as a mandatory Agent 1 → Agent 6 sequence. A user may select a start agent when a validated input artifact exists; the platform should resolve only missing prerequisites, run only the required downstream agents, and limit execution to an evidence-backed test scope.

For new or changed requirements, content hashes and a processing registry should prevent repeat processing of unchanged completed work while preserving lifecycle identity and auditable provenance. Test execution should be RTM-driven, supporting justified P1/P2, smoke, sanity, regression, and defect-retest selections. Jira remains the source of requirements and test data; the supplied Excel workbook is authoritative for layout and formatting only. Automation should use Python/pytest, replay and controlled live execution must be distinguishable, and IRCTC interaction must remain within explicitly approved pre-booking checks.

The UI priorities are **Agent Control**, **Test Selection**, **Terminal**, **Script Viewer**, and **Evidence/Reports**. The project already has a six-agent dashboard and run pages; extend those patterns rather than duplicating workflow surfaces.

The previously recorded root suite had 207 passing tests; it has not yet been rerun after the changes below. The fresh-run schema defect was reproduced and fixed by adding the source classifications emitted by Agent 1, with a focused regression test. A new deterministic Jira-backed run, `RUN-20261119-110510`, now completes with warnings: 34 cases, 49 numbered steps, one replay case passed, 33 cases excluded from automation with explicit reason codes, and Agent 6 reports `PARTIAL`. Live Jira project discovery, project selection, issue preview, and KEY-1 retrieval were verified. Its workbook reopens with the authoritative six sheets first, 8 detail sheets afterward, matching template style/structure patterns, and the original template SHA-256 unchanged. Evidence, logs, and outputs were physically published; all three folder manifests were independently verified (4 evidence, 3 log, and 6 output records). This demonstrates the standard workflow and honest partial reporting, not final release acceptance.

## Work plan

1. **Repair and lock down the fresh-run blocker** — focused validation complete; root suite remains a final gate.
   - Added the Agent 1 source classifications for `TEST_DATA_CONTRACT` and `OUT_OF_SCOPE` to the typed model.
   - Added a regression test exercising Jira test-data and out-of-scope statements through Agent 1 validation.
   - Focused Agent 1 suite passed (39 tests); the deterministic live Jira New Run now completes with warnings rather than returning HTTP 400.
   - Re-run root pytest after the remaining implementation changes.

2. **Establish the dependency-aware execution model**
   - Inventory current agent inputs, outputs, validation state, orchestration edges, processing metadata, RTM links, and UI controls.
   - Define the smallest compatible artifact contract for selecting a start agent, validating supplied artifacts, resolving missing prerequisites, and selecting downstream agents. Reuse existing graph/run structures where possible.
   - Use content hashes plus a processing registry keyed to canonical source/content and relevant agent version/configuration. Reuse only validated outputs whose inputs match; record provenance, status, and invalidation reason. Do not silently reuse stale or failed artifacts.
   - Make test selection resolve through RTM links and explicit suite intent (P1/P2, smoke, sanity, regression, defect retest). Report selected, excluded, and dependency-added cases with reason codes.
   - Add regression coverage for repeated unchanged input, changed input, partial artifacts, stale/invalid artifacts, selected start points, missing dependencies, RTM selection, and safe downstream scope.

3. **Establish a safe baseline**
   - Read the supplied completion and validation prompts and inspect the authoritative workbook before changing workbook-generation code.
   - Record the source workbook checksum; inspect existing validation reports and run/artifact conventions without modifying historical runs or the source workbook.
   - Map required behavior to existing tests, implementations, and physical artifact checks. Do not treat code presence or HTTP 200 alone as evidence.

4. **Verify change lifecycle and incremental execution**
   - Exercise baseline versus changed Jira-source snapshots in an isolated test area.
   - Verify stable scenario/case identities for unchanged behavior, allocation for additions, versioning for modifications, retirement without ID reuse, and explicit ambiguity handling.
   - Verify `change-impact.json` categorizes ADDED, MODIFIED, UNCHANGED, and RETIRED; Agent 5 runs only impacted cases plus declared regression dependencies and records why each dependency was rerun.

5. **Verify standard and selected-start workflows**
   - Exercise live read-only Jira project selection, issue-prefix validation, issue preview, and deterministic run generation; separately verify opt-in model behavior without exposing credentials.
   - Verify the standard six-agent Jira New Run and selected-start workflows, including valid artifact reuse, dependency resolution, Agent 4/5/6 partial runs, handoffs, failure states, and traceability using physical files.
   - Keep controlled live IRCTC tests limited to approved, safe pre-booking behavior; do not log in, book, pay, cancel, or refund.

6. **Implement and verify the prioritized UI surfaces**
   - Agent Control: selected start agent, validated input artifacts, required downstream work, run/resume status.
   - Test Selection: RTM-backed suite filters and visible selection/exclusion reasons.
   - Terminal: bounded, run-scoped command/output history with explicit status and exit codes; no arbitrary unsafe command execution.
   - Script Viewer: read-only view of generated Python automation with traceable case mappings.
   - Evidence/Reports: run-scoped artifacts, publication status, manifests, and report links.
   - Keep responsive layout, accessible semantics, CSRF, and security headers in the acceptance checks.

7. **Verify workbook fidelity**
   - Generate a new run-specific workbook from a copy of the authoritative sample.
   - Reopen it with openpyxl and compare exact sheet order, headers, styles, dimensions, panes, filters/tables, validations, conditional formatting, and step-row layout.
   - Verify test-case metadata appears only on first step rows, continuation metadata is blank, and readable test data is in Remarks rather than JSON cells.
   - Preserve and re-check the original template checksum.

8. **Verify publication, security, and recovery**
   - Publish non-empty evidence, logs, and outputs for the fresh run, with an independent checksum manifest in each root; independently verify published checksums and source correspondence.
   - Test CSRF and security headers, responsive overflow and accessible controls, application build/version visibility, and actionable Jira/MCP outage behavior.
   - Exercise bounded failure/recovery cases, including interrupted or repeated publication and malformed inputs, without corrupting historical data.

9. **Build the release validation pack**
   - Produce a new completion report, expected-versus-actual matrix, retested defect list, processing-registry and change-impact evidence, standard and selected-start Agent 1–6 results, RTM suite-selection evidence, workbook comparison, UI/security/accessibility results, publication verification, screenshots/logs, checksums, and exact commands/exit codes.
   - Run focused tests during each repair and the complete root pytest suite at the final gate.
   - Mark ACCEPTED only if every mandatory criterion has physical passing evidence; otherwise report REJECTED or ACCEPTED_WITH_LIMITATIONS with explicit unresolved criteria.

## Expanded operating requirements

The attached incremental, resumable, and targeted-execution specification expands the acceptance scope beyond the initial five UI areas. The platform should support these run modes: full pipeline, single agent, agent range, resume, incremental requirement processing, targeted test execution, defect retest, regression selection, and report-only. An agent may run only when its input artifact is present and validated; missing prerequisites must produce `BLOCKED_MISSING_INPUT` with the exact artifact and upstream producer. Artifact inputs support `GENERATE`, `REUSE`, `REGENERATE`, and `IMPORT`, with imported artifacts schema- and quality-validated before use.

Incremental Jira intake should classify issues `NEW`, `UNCHANGED`, `CHANGED`, `REMOVED`, or `BLOCKED` using project/issue identity, issue ID/update time when available, canonical source hash, and schema version. Unchanged issues reuse validated artifacts without LLM calls. Changed issues trigger impact analysis and targeted regeneration while preserving stable IDs and historical outputs. Removed issues become inactive without erasing history.

Agent 5 selection must be RTM-backed and previewable before execution. Support configured priority mapping, explicit tags/suites, test-case/scenario/requirement/Jira issue/module/defect/change/automation/execution-status filters, and manual selection. `SMOKE`, `SANITY`, `REGRESSION`, `RETEST`, and `CUSTOM` remain distinct. Retest contains only cases linked to the defect; regression dependencies are separately labeled `DEPENDENCY_REGRESSION`. Never infer missing tags, priority mappings, defect links, or durations. Report selected, excluded, and dependency-added cases with reason codes, estimated scope when available, required environment/browser, and credential/database needs. Require approval when project policy requires it. Jira remains read-only; produce recommended defect actions rather than transitions.

The complete UI scope includes Dashboard, Jira Requirements, Requirements, Scenarios, Test Cases, Automation, Execution, Defects, Retest, Evidence, Traceability, Workbook, Reports, Terminal, Scripts, Settings, and Ask AEROTEST OPS. Six agent cards expose purpose, required-input availability, last run, status, artifact count, warnings/errors, run/view/download controls, and `Run From Here`. Add execution-plan preview, script tree/content/diff, searchable structured logs, screenshot/report galleries, and immutable run history with view/clone/resume/rerun/retest actions.

Terminal functionality is an allowlisted server-side command runner, not arbitrary shell access. Use fixed command templates, validated arguments, approved project working directories, timeouts, output limits, process termination, streamed stdout/stderr, exit code/duration/status, secret redaction, and recorded command evidence. Script viewing is read-only and supports only files inside the selected run/repository root. Reports distinguish pytest/Allure or custom HTML from Extent/Cucumber/TestNG reports and expose checksums and safe open/download actions.

Expected API surfaces include agent listing/run, full/range/resume, incremental-change preview, test-case discovery, execution plan/run/stream, defects/retest plan/run, scripts/content/diff, evidence/screenshots/logs/reports, and traceability. Validate request and response data; keep unsafe actions unavailable.

Offline regression coverage must include individual/range execution, missing inputs, resume, NEW/CHANGED/UNCHANGED detection, stable IDs, artifact merging, priority/tag/requirement/manual selection, defect traceability/retest, declared regression dependencies, terminal allowlisting/streaming/timeouts/redaction, script rendering/diff, screenshot manifests, log filters, report publication, history immutability, checksums, and UI APIs. Normal tests must not require OpenAI, live Jira/IRCTC, a browser, or MySQL credentials.

## Safety and scope boundaries

- Never edit the original workbook or historical run artifacts.
- Keep Jira integration read-only; use isolated snapshots/fixtures for controlled source-change tests rather than modifying Jira issues.
- Never print, copy into reports, or commit credentials.
- Do not claim completion based on a configured path, a passing unit test alone, or an HTTP success response.
- Avoid rebuilding validated outputs when their content hash and processing provenance match; never reuse an artifact whose validation or compatibility is uncertain.
- Keep terminal commands bounded to approved project operations; generated scripts remain inspectable and execution remains controlled.
- Report-only runs must rebuild Agent 6 deliverables from existing validated artifacts without rerunning analysis or tests.
- Keep defect retest and regression outcomes distinct, and never write or transition Jira records without separate explicit authorization.
