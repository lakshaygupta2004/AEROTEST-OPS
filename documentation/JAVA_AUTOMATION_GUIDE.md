# Java Automation Guide

The local Java baseline was copied from the existing IRCTC Air BDD project and retained under `java-automation/`.

## Key rules

- Preserve the `org.example` package structure.
- Keep Selenium explicit waits and dynamic page locators.
- Do not rely on `Thread.sleep` for synchronization.
- Treat the login popup as the mandatory stop boundary.
- Use the Cucumber Feature Examples as the test data source of truth.

## Commands

```powershell
cd C:\SEG_Bridge_Course\AI_Course\Capstone\IRCTC_AIR_TESTOPS_AI\java-automation
mvn clean test-compile
mvn test "-Dcucumber.execution.dry-run=true"
```
