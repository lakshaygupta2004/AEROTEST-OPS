# Agents 1–3 quality and traceability correction

## Scope and safety

This correction addresses the offline KEY-5 replay `RUN-20261117-142104`. It corrects the earliest faulty data-producing layers in Agents 1–3 and their RTM outputs; it does not patch only the templates. No live Jira request, OpenAI call, IRCTC browser action, booking, login, or payment was performed. Agent 4 remains plan-only and Agent 5 remains `NOT_EXECUTED`.

The historical run was preserved without modification. The SHA-256 of its `run.json` was identical before and after the replay migration: `A2E90E8D7222297C3F90CD2D90F06EA77445DAFB418D4B0DF6F259AF150A88F2`.

## Root causes and corrections

| Layer | Root cause | Correction |
|---|---|---|
| Agent 1 source normalization | Sanitization removed line breaks, joining workbook labels to story text. The summary and the unnormalized description were both emitted as functional requirements. Model-authored quotes could drift from the indexed source, and incomplete model output could omit acceptance criteria and abort run creation. | Extract and retain legacy metadata separately; strip workbook labels and the `As a` role; normalize story behavior before extraction; deduplicate exact normalized requirements while retaining source lineage. Treat model output as source-index/type classification, build requirement text from indexed source, and deterministically include every eligible criterion the model omits. |
| Agent 1 classification | Evidence, reporting, conditional-message, and test-design obligations flowed into the product acceptance list. | Classify source statements before extraction as product requirements, evidence, automation, reporting, source metadata, or ambiguity. Keep technical duties outside product acceptance criteria and recalculate counts after normalization. |
| Agent 2 scenario design | One requirement produced one generic Functional scenario, and expected results repeated the requirement. | Cluster related requirements by coherent behavior, classify intended/invalid/boundary/integration/measurable behavior, link multiple source IDs, derive observable outcomes and safe preconditions, and run deterministic duplicate/envelope/quality checks. |
| Agent 3 test-case design | Missing literal route/date values and explicit steps were treated as blockers, despite existing Feature Examples and relative-date data contracts. | Resolve test data through approved Feature Examples, fixtures, or dynamic runtime strategies; generate steps for supported behaviors; separate case readiness from automation classification. An absent observable result or materially unresolved pass/fail rule is Needs clarification; missing testable requirements and unsafe actions are Blocked. Treat live inventory as observable runtime state, not a prerequisite for readiness. |
| RTM and artifacts | Coverage was derived from ID linkage and presented as a single percentage, hiding that all historical cases were blocked and unexecuted. | Calculate mapping, executable design, automation candidacy, automation implementation, execution, pass, and evidence completeness independently. Use explicit row statuses and label replay preview/summary artifacts so they are not mistaken for completed automation or execution. |
| Orchestration and presentation | New analysis fields and quality warnings were not consistently carried through to the run artifact and views. | Propagate source classifications, metadata, ambiguities, policies, quality warnings, schema version, and policy version through the graph, workbook, RTM, and UI. |

## Corrected KEY-5 replay

The corrected offline replay is **`RUN-20261117-160000`**, generated from the source issue captured in the historical run. It records artifact schema `2.0` and Agent 1–3 policy `agents-1-to-3-2.2`; the later quote-grounding and missing-criterion recovery fixes are policy `agents-1-to-3-2.4` and do not change deterministic replay output. The earlier corrected replay `RUN-20261117-150844` and the original historical run remain preserved.

### Before and after

| Measure | Historical `RUN-20261117-142104` | Corrected `RUN-20261117-160000` |
|---|---:|---:|
| Product requirements | 11 (2 FR, 9 AC) | 6 (1 FR, 5 AC) |
| Scenarios | 11, all Functional | 3: 1 Functional, 1 Negative, 1 Boundary |
| Test cases | 11 Blocked | 3 Ready, 0 Needs clarification, 0 Blocked |
| Requirement-to-case mapping | 100% (linkage only) | 6/6 = 100% |
| Executable design coverage | Not recorded | 6/6 = 100% |
| Automation candidate coverage | Not recorded | 6/6 = 100% |
| Automation implementation coverage | Not recorded | 0/6 = 0% |
| Execution coverage | Not recorded; replay did not execute | 0/6 = 0% |
| Pass coverage | Not recorded | 0/6 = 0% |
| Evidence completeness | Not recorded | 0/0 executed cases = 0% |

The three source-backed scenarios cover valid round-trip date order, rejection/prevention of an earlier return, and same-day behavior. Same-day is a separate observational boundary test; the case records the application response without assuming acceptance or rejection. Validation-message wording is captured as optional evidence on the negative case rather than becoming a standalone product scenario. Evidence/reporting duties remain technical requirements, while workbook identifiers are retained as source metadata/provenance.

Ready test cases use the approved `IRCTCAirBooking.feature` examples and include executable steps. Dates are generated relative to execution from existing example offsets. Live inventory outcomes are recorded as available results or no inventory without assuming availability. Replay has no automation implementation, executed test results, passes, or captured execution evidence. The historical `run.json` SHA-256 remains `A2E90E8D7222297C3F90CD2D90F06EA77445DAFB418D4B0DF6F259AF150A88F2`.

## KEY-1 through KEY-6 offline regression

The parametrized replay regression passes for all six identifiers. The final full offline suite passes with **52 passed** and 13 third-party `langsmith` deprecation warnings. The inputs are offline and deterministic:

- KEY-1 uses the captured historical summary with no acceptance criteria; the replay correctly leaves product behavior unresolved.
- KEY-2 uses the captured offline story and acceptance criteria.
- KEY-5 uses the observed issue source from `RUN-20261117-142104`.
- KEY-3, KEY-4, and KEY-6 are explicitly synthetic policy regressions because no source replay fixtures for those keys were present. They exercise Negative, measurable Non-functional, and named Integration classification respectively; they are not represented as Jira facts.

Each replay checks requirement-count reconciliation, requirement-to-scenario traceability, test-data strategies and steps for Ready cases, RTM denominator consistency, and replay safety (`NOT_EXECUTED`, Agent 4 `plan_only`).

## Changed files

- `agent_platform/models.py` — source classifications, provenance, ambiguity, test-data strategy, and coverage-related fields.
- `agent_platform/agents/requirement_agent.py` — normalized source extraction, metadata separation, technical classification, ambiguity derivation, and exact deduplication.
- `agent_platform/agents/test_generation_agent.py` — behavior clustering, scenario kind and outcome resolution, ambiguity linkage, and quality checks.
- `agent_platform/agents/test_case_agent.py` — approved data strategies, executable-step generation, readiness resolution, and independent automation classification.
- `agent_platform/services/rtm_service.py` — distinct coverage metrics and full-chain statuses.
- `agent_platform/orchestration/graph.py` — source/quality propagation and version metadata.
- `run_local_demo.py` — read-only historical migration comparison in a new replay.
- `agent_platform/services/workbook_service.py`, `ui/app.py`, and related templates — separate classifications, strategy/status display, separate RTM metrics, and replay artifact labels.
- `tests/test_agents.py`, `tests/test_smoke.py`, `tests/test_workbook_service.py`, and `tests/test_story_regression.py` — producer, coverage, workbook, and six-key offline regressions.
- `README.md` — current readiness and RTM semantics.

## Validation and rerun commands

Run from the project root using the configured Python environment:

```powershell
python -m pytest tests\test_agents.py tests\test_story_regression.py tests\test_smoke.py tests\test_workbook_service.py -q
python -m pytest -q
```

The completed full offline suite before the quote-grounding follow-up passed **52 tests**. The quote-grounding follow-up is separately covered by the focused Agent 1 tests; it emits no pytest collection warnings.

To create a new KEY-5 migration replay from the preserved historical source without Jira or OpenAI:

```powershell
python -c "import json; from pathlib import Path; from run_local_demo import run_replay; p=Path('runs/RUN-20261117-142104/run.json'); s=json.loads(p.read_text(encoding='utf-8'))['source_issue']; run_replay('KEY-5', output_root=Path('.'), story_summary=s['summary'], story_description=s['description'], acceptance_criteria=s['acceptance_criteria'], business_rules=s.get('business_rules', []), dependencies=s.get('dependencies', []), source_issue=s, migration_from='RUN-20261117-142104')"
```

Each invocation creates a distinct timestamped run and migration report. Do not overwrite or edit either preserved replay.

## Corrected run artifacts

- Run: `runs/RUN-20261117-160000/run.json`
- Requirements: `runs/RUN-20261117-160000/stories/KEY-5/requirements.json`
- Scenarios: `runs/RUN-20261117-160000/stories/KEY-5/scenarios.json`
- Test cases: `runs/RUN-20261117-160000/stories/KEY-5/test-cases.json`
- RTM JSON: `runs/RUN-20261117-160000/reports/rtm.json`
- Migration comparison: `runs/RUN-20261117-160000/reports/migration-report.json`
- Six-agent workbook: `runs/RUN-20261117-160000/reports/agent-workflow.xlsx`
- RTM workbook: `runs/RUN-20261117-160000/reports/rtm.xlsx`
- Agent 4 preview (not applied): `runs/RUN-20261117-160000/automation/KEY-5.feature.preview`
