Java 21, Selenium, Cucumber, and TestNG automation for IRCTC Air workflows. Business datasets are defined in the
Scenario Outline Examples tables in `src/test/resources/features/IRCTCAirBooking.feature`. Database-backed search
scenarios insert those Feature values, retrieve and verify the row, then use the verified database object to populate
the Search page.

1. Install JDK 21, Maven, Chrome or Edge, and MySQL Server.
2. Set `MYSQL_PASSWORD` to the MySQL user's password in the environment used to launch Maven. In PowerShell, run
   `$env:MYSQL_PASSWORD = Read-Host "Enter MySQL password"` before database-backed tests. In IntelliJ, add
   `MYSQL_PASSWORD` under the Maven Run Configuration's **Environment variables**.
3. Copy `src/test/resources/config.properties.template` to `src/test/resources/config.properties` and set local database
   connection details as needed. Keep local credentials out of source control.
4. Run `mvn clean test-compile`.

- Compile: `mvn clean test-compile`
- Dry run (step binding without browser/database execution): `mvn test "-Dcucumber.execution.dry-run=true"`
- Search scenarios: `mvn test "-Dcucumber.filter.tags=@search"`
- Validation scenarios: `mvn test "-Dcucumber.filter.tags=@validation"`
- Fare scenarios: `mvn test "-Dcucumber.filter.tags=@fare"`
- Database scenarios: `mvn test "-Dcucumber.filter.tags=@database"`
- Default serial run (recommended for the live IRCTC site): `mvn clean test`
- Keep inserted database rows for inspection: add `-Dkeep.database.data=true` to a database test command.
  The scenarios run through `IRCTCAirCucumberRunner`, which exposes Cucumber scenarios to TestNG. The database hook
  creates the schema/table if needed and deletes datasets written by each scenario unless `keep.database.data=true` is
  set.
  Open **Run → Edit Configurations…**, select the Maven configuration, and set its **Command line** (or **Run** goals)
  field to `test "-Dcucumber.filter.tags=@validation"` (or another tag shown above). To clean first, enter `clean test`.
  Run the same commands in PowerShell if preferred.
- **PageFactory Usage:** PageFactory is used selectively in `HomePage` and `LoginPopupPage`; stable elements use
  `@FindBy`, and `BasePage` initializes them through `PageFactory.initElements()`. Explicit waits remain in use.
  Dynamic pages retain their existing `By` locators, and `@CacheLookup` is avoided because the live application
  rerenders elements. Step Definitions and Feature files remain unchanged.
- Screenshots: `screenshots/`
- Logs: `logs/IRCTC_Automation.log`
- Cucumber HTML, JSON, and JUnit XML: `target/cucumber-reports/`
- Extent Spark HTML report: `reports/ExtentReport.html`
- Surefire: `target/surefire-reports/`
- TestNG: `test-output/`
  The Page Object selectors are centralized. Because the live site DOM can change, align selectors with the current DOM
  before live execution. The workflow ends at the login popup and does not perform login, payment, or booking
  confirmation.
