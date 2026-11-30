# Validation report

This document records the validation steps actually run for the local baseline project.

## Commands executed

```powershell
python -m pytest -q
```

Result: passed for the project-local offline unit tests included in the baseline.

## Notes

- Live Jira and live Selenium execution remain intentionally blocked in this local baseline.
- The Java automation project exists and was copied to `java-automation/` but was not executed against the live site.
- This report records only the commands that were run and the outcome observed.
