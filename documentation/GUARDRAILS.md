# Guardrails

## Overview

Guardrails in this project are deterministic controls that sanitize input, redact secrets, validate IDs, protect the filesystem, and block forbidden automation patterns.

## Key rules

- Story IDs must match `KEY-N` form.
- Run IDs must match `RUN-YYYYMMDD-HHMMSS`.
- Artifact IDs must match `ART-XXXXX`.
- Free text is HTML-stripped and control-character cleaned before agent use.
- Secret values are redacted before logging or exporting.
- Filesystem access is restricted to the project root and approved run directories.
- Script content is blocked when it includes `Thread.sleep`, booking/payment keywords, or generic login flow assumptions.

## Decision model

| Decision | Meaning |
| --- | --- |
| allow | Safe to proceed |
| sanitize | Data is modified before use |
| needs_review | Human approval required |
| block | Execution is stopped |

## Tests

Guardrail behavior is tested with invalid story IDs, prompt-injection text, synthetic secrets, and protected path attempts.
