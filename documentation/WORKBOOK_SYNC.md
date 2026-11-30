# Workbook Sync

## Source workbook

The authoritative formatting sample is `IRCTC_Air_Full_Project_Test_Documentation.xlsx`.
Its read-only, SHA-256-checked baseline is in `documentation/original-workbook/`;
see `EXCEL_TEMPLATE_ANALYSIS.md`. New run workbooks are generated from that
baseline under `runs/<RUN-ID>/reports/` and eligible replay runs publish a
verified copy under `outputs/<RUN-ID>/`. The defect sheet contains the run's
recorded defects, not the sample workbook's historical defect records.

For newly published runs, each of `evidence/<RUN-ID>/`, `logs/<RUN-ID>/`
and `outputs/<RUN-ID>/` has an `index.json` and `checksums.json`. The checksum
manifest identifies the source, classification, source modification time,
size and SHA-256 for each delivered artifact. The source and copied files are
rechecked before the indexes are written. Files are staged and renamed
atomically, but publication across all three directories is not one
transaction; an interrupted publish can be retried and completion must not
be inferred from a single folder's index. Historical runs are not republished
automatically.

## Safety rules

- Never overwrite the source workbook.
- Save generated workbook versions into the project output tree.
- Preserve formatting, filter settings, and row values where possible.
- Reopen generated workbook files to confirm the write succeeded.
- The reference sheet's F8 freeze pane is intentional. Its case-status
  validation and conditional formatting are extended for skipped and blocked
  statuses; their ranges and the reference table ranges follow the run's rows.
