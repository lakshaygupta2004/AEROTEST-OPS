# LangGraph Workflow

## Graph summary

```mermaid
flowchart TD
    A[validate_run] --> B[service_checks]
    B --> C[load_stories]
    C --> D[story fan-out]
    D --> E[requirements]
    E --> F[scenarios]
    F --> G[cases]
    G --> H[automation plan]
    H --> I[approval]
    I --> J[execution]
    J --> K[report and RTM]
    K --> L[package output]
```

## Node behavior

- `validate_run`: checks configured options and basic IDs.
- `service_checks`: verifies environment configuration and local data roots.
- `load_stories`: loads selected stories from the run state.
- `story fan-out`: invokes the local story pipeline.
- `requirements`: builds the requirement payload.
- `scenarios`: creates scenario candidates.
- `cases`: creates test cases from scenarios.
- `automation plan`: produces the impact summary and file list.
- `execution`: emits a safe replay status from the local model.
- `report and RTM`: saves artifact and traceability records.

## Validation

The local graph is exercised by `run_local_demo.py` and by unit tests, which validate replay execution without contacting remote systems.
