# Excel template inspection

The authoritative workbook is `IRCTC_Air_Full_Project_Test_Documentation.xlsx`.
Its SHA-256 is `2d27580c82a92a8c362426765ccd882a444a6ddcc9ff651313c41eaba4b4fed3`.
The original is unmodified; a read-only, checksum-matching copy is in
`original-workbook/`.

The comparison workbook is `agent-workflow.xlsx`, SHA-256
`df223e321b9fc6691b268ef0feb98eb79651dbadb9ea08168ac2ff5fb0084ca6`.

## Workbook structure

| Sheet, in order | Used range | Freeze | Table / filter |
|---|---|---|---|
| Index | B2:C17 | none | none |
| Test Requirements | A1:E7 | A2 | IRCTCRequirements A1:E7 |
| TEST SCENARIO | A1:E19 | A2 | IRCTCScenarios A1:E19 |
| TEST CASES | A1:J152 | F8 | filter A1:J152 |
| DEFECT REPORT | A1:K11 | A2 | IRCTCDefects A1:K11 |
| RTM | A1:F19 | A2 | IRCTCRTM A1:F19 |

All six sheets hide gridlines; there are no merged cells, hidden sheets,
hidden rows, hidden columns, formulas, or defined names. Tables include
their own filters. The case sheet has validation `H2:H152` for
`Pass,Fail,Blocked,Not Executed`, and two conditional formatting rules
on that same range. Its freeze pane is **F8**, not A2.

Headers, including original misspellings and trailing spaces:

* Requirements: `Module`, `UserStory/Req ID`, `User Story`,
  `Acceptace Criteria`, `Business Rule`.
* Scenarios: `Module`, `Scenario ID`, `Scenario Name`,
  `Scenario Description`, `Requirement id `.
* Cases: `Test Scenario ID`, `Test case id`, `Test case description`,
  `Prerequisites`, `Steps to execute`, `Expected results`, `Actual results`,
  `Pass/Fail`, `Defect id`, `Remarks`.
* Defects: `Serial no.`, `Defect id`, `Description`,
  `Reproducible (yes/no)`, `Steps to reproduce`, `Severity`, `Priority`,
  `Reported by`, `Reported date`, `Status`, `Remarks`.
* RTM: `Serial no`, `Requirement id`, `Requirment description`,
  `Test scenario id`, `Test case id`, `Defect id `.

Column widths: Index B=26 C=105; Requirements A=25 B=19 C=67 D=72;
Scenarios A=25 B=14 C=55 D=90 E=18; Cases A=18 C=55 D=72 E=92 F=82
G=42 H=12 I=14 J=80; Defects A=12 B=14 C=62 D=20 E=72 F=14 G=12
H=20 I=16 K=75; RTM A=12 B=18 C=76 D=18 F=34. Unlisted dimensions use
the workbook defaults. Explicit row heights are 32.1 and, for case rows,
51.95 points.

The workbook contains 15 styles. Tabular body cells use Calibri 10, thin
borders, wrapping and top alignment; header cells are bold Calibri 11.
Requirements headers use `FFC4BD97`; the other tabular headers use
`FFFAC090`. Alternating light fill is `FFF7FAFC`; first case identifiers
use `FFD9EAF7` and first case remarks `FFE2F0D9`. Defect status uses
`FFF4CCCC`. Number formats in these styles are General. Index title and
section styles use a blue `FF17365D` palette and Calibri 11 or 16.

The test cases have one numbered step in column E per row, with the
expected result in F. A-D and remarks are populated on the first step
only. The sample defect report contains historical open DF001-DF010.
These are sample historical records, not newly observed failures.

The comparison workbook has six agent-oriented worksheets instead of the
sample's first six sheets; it is not the formatting authority.
