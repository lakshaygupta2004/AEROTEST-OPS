# MCP Catalog

## Jira Requirements MCP

For authenticated issue reads, set `JIRA_MCP_BEARER_TOKEN` to a separate random
secret in the project's local environment. From the application root, run
`python -m agent_platform.mcp_servers.jira_readonly`. Connect the MCP client using
Streamable HTTP at `http://127.0.0.1:8000/mcp`, supplying the same bearer token
in the HTTP authorization header. Its read-only tools are `get_issue(issue_key)`
and `list_projects()`. Jira API credentials remain on the server. It binds only
to loopback and never substitutes example data.

The older `jira_mcp_server` module below is an offline demonstration stub,
not an authenticated source of Jira records:

- `get_user_story(story_id)`
- `get_acceptance_criteria(story_id)`
- `get_business_rules(story_id)`
- `get_issue(issue_key)`
- `search_issues(search_text, max_results)`
- `boundary_values()`
- `equivalence_partitions()`
- `threshold_values()`

This server is intentionally read-only and should not write artifacts or use live booking credentials.

## Artifact MCP

- `save_artifact(run_id, stage, artifact_type, content)`
- `get_artifact(run_id, artifact_id)`
- `run_quality_gate(run_id, stage, findings)`
- `write_audit_log(action, actor, run_id, artifact_id, outcome, detail)`

This server persists local artifacts and audit records under the project data directory.
