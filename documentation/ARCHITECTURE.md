# Architecture

## Context

This platform connects Jira story intake, requirements analysis, scenario design, automation planning, execution evidence, and reporting. It keeps a locally editable Python workflow and a copied Java automation baseline separate from the original project.

## Container view

```text
Jira (read-only)
   |
   v
Jira MCP -> Requirement Agent -> Test Generation Agent -> Test Case Agent
                                |                               |
                                v                               v
                         Artifact MCP Storage          Automation Agent
                                |                               |
                                v                               v
                         Report and RTM service         Execution Agent
                                |                               |
                                v                               v
                         Flask UI + Markdown/JSON/Excel outputs
```

## Key modules

- `agent_platform/agents/` contains six lane-like agent wrappers for the local demo.
- `agent_platform/mcp_servers/` hosts the Jira and artifact server stubs.
- `agent_platform/orchestration/graph.py` composes a minimal LangGraph-like flow.
- `ui/app.py` exposes the dashboard and run detail pages.
- `java-automation/` keeps the original Selenium/Cucumber baseline as the target automation project.

## Non-functional notes

- All user-supplied Jira input is sanitized before agent use.
- Secret redaction occurs before logging and artifact exports.
- The copied Java automation is not edited until a change set is approved in the workflow.
