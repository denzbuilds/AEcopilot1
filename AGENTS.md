# AGENTS.md

## Cursor Cloud specific instructions

This repository ("AEcopilot1") is a Python-based batch/script repo for generating usage reports. There are no long-running services, web applications, or CI/CD pipelines.

**Technology stack:** Python 3.12, pandas, openpyxl, databricks-sql-connector. Linting via `ruff`.

### Services

| Service | Description | How to run |
|---|---|---|
| Dream11 Usage Report | Generates an Excel report of per-user AI model usage for Dream11 team | `python3 scripts/generate_dream11_usage_report.py` |

### Key caveats

- The report script lives on feature branch `cursor/dream11-usage-report-1ecb` (not yet merged to `main`). On `main`, only `README.md` exists.
- **Offline mode**: The script supports `--csv-usage` and `--csv-users` flags to run without Databricks credentials. Use these for local testing.
- **Databricks mode** requires env vars: `DATABRICKS_HOST`, `DATABRICKS_HTTP_PATH`, `DATABRICKS_TOKEN`.
- `ruff` is installed as a user package; ensure `~/.local/bin` is on `PATH` (or use `python3 -m ruff`).
- No test framework is configured. Validation is done by running the script in offline mode with sample CSV data.

### Lint / Format

```bash
python3 -m ruff check scripts/
python3 -m ruff format --check scripts/
```
