#!/usr/bin/env python3
"""
Build Dream11 team 8917357 usage Excel: user x model matrix, totals, on-demand spend.

Requires: pandas, openpyxl, databricks-sql-connector
Env: DATABRICKS_HOST, DATABRICKS_HTTP_PATH, DATABRICKS_TOKEN

Output: AEcopilot1/Dream11_team_usage_report.xlsx (under repo root or DREAM11_REPORT_ROOT).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import pandas as pd

TEAM_ID = 8917357
REQUEST_QUOTA = 500
ON_DEMAND_PER_REQUEST_USD = 0.04
PREMIUM_MARKUP = 1.2

USAGE_SQL = """
WITH base AS (
  SELECT
    ue.owningUser AS user_id,
    TRIM(get_json_object(ue.details, '$.toolCallComposer.modelIntent')) AS model_intent,
    TRY_CAST(get_json_object(ue.details, '$.toolCallComposer.tokenUsage.totalCents') AS DOUBLE) AS total_cents_json,
    ue.revenue
  FROM main.analyticsdbpublic.usageevent ue
  INNER JOIN main.maindbpublic.userteam ut
    ON ut.userId = ue.owningUser AND ut.teamId = {team_id}
  WHERE ue.owningTeam = {team_id}
    AND ue.owningUser IS NOT NULL
    AND ue.timestamp >= date_sub(current_date(), 30)
),
per_event AS (
  SELECT
    user_id,
    COALESCE(NULLIF(TRIM(model_intent), ''), '(unknown)') AS model_intent,
    CASE
      WHEN TRIM(COALESCE(model_intent, '')) LIKE 'gpt-5.3-codex%' THEN TRUE
      WHEN TRIM(COALESCE(model_intent, '')) LIKE 'gpt-5.4-%' THEN TRUE
      WHEN TRIM(COALESCE(model_intent, '')) LIKE 'claude-4.5-opus%' THEN TRUE
      WHEN TRIM(COALESCE(model_intent, '')) LIKE 'claude-4.6-opus%' THEN TRUE
      WHEN TRIM(COALESCE(model_intent, '')) LIKE 'claude-4.5-sonnet%' THEN TRUE
      WHEN TRIM(COALESCE(model_intent, '')) LIKE 'claude-4.6-sonnet%' THEN TRUE
      ELSE FALSE
    END AS is_premium,
    COALESCE(total_cents_json, CAST(revenue AS DOUBLE) / 1000000.0) AS cents_or_fallback
  FROM base
),
agg AS (
  SELECT
    user_id,
    model_intent,
    MAX(CASE WHEN is_premium THEN 1 ELSE 0 END) = 1 AS is_premium,
    SUM(CASE WHEN NOT is_premium THEN 1 ELSE 0 END) AS standard_requests,
    SUM(CASE WHEN is_premium THEN cents_or_fallback ELSE 0 END) AS premium_cents
  FROM per_event
  GROUP BY user_id, model_intent
)
SELECT
  a.user_id,
  u.email,
  u.first_name,
  u.last_name,
  a.model_intent,
  a.is_premium,
  a.standard_requests,
  a.premium_cents
FROM agg a
JOIN main.maindbpublic.user u ON u.id = a.user_id
ORDER BY u.email, a.model_intent
"""

TEAM_USERS_SQL = """
SELECT
  u.id AS user_id,
  u.email,
  u.first_name,
  u.last_name
FROM main.maindbpublic.userteam ut
JOIN main.maindbpublic.user u ON u.id = ut.userId
WHERE ut.teamId = {team_id}
ORDER BY u.email
"""


def premium_equivalent_requests(premium_cents: float) -> float:
    if premium_cents is None or (isinstance(premium_cents, float) and pd.isna(premium_cents)):
        return 0.0
    api_spend_dollars = float(premium_cents) / 100.0
    return (api_spend_dollars * PREMIUM_MARKUP) / ON_DEMAND_PER_REQUEST_USD


def fetch_from_databricks(team_id: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    from databricks import sql as dsql

    host = os.environ.get("DATABRICKS_HOST")
    http_path = os.environ.get("DATABRICKS_HTTP_PATH")
    token = os.environ.get("DATABRICKS_TOKEN")
    if not all([host, http_path, token]):
        raise RuntimeError(
            "Set DATABRICKS_HOST, DATABRICKS_HTTP_PATH, and DATABRICKS_TOKEN to query Databricks."
        )

    usage_sql = USAGE_SQL.format(team_id=team_id)
    users_sql = TEAM_USERS_SQL.format(team_id=team_id)

    with dsql.connect(
        server_hostname=host,
        http_path=http_path,
        access_token=token,
    ) as conn:
        usage = pd.read_sql(usage_sql, conn)
        users = pd.read_sql(users_sql, conn)

    return usage, users


def build_report(usage: pd.DataFrame, users: pd.DataFrame) -> pd.DataFrame:
    usage = usage.copy()
    usage["is_premium"] = usage["is_premium"].astype(bool)
    usage["cell_value"] = usage.apply(
        lambda r: premium_equivalent_requests(r["premium_cents"])
        if r["is_premium"]
        else float(r["standard_requests"] or 0),
        axis=1,
    )

    pivot = usage.pivot_table(
        index="user_id",
        columns="model_intent",
        values="cell_value",
        aggfunc="sum",
        fill_value=0,
    )

    meta = users.set_index("user_id")
    out = meta.join(pivot, how="left")
    model_cols = list(pivot.columns)

    std_total = usage.loc[~usage["is_premium"]].groupby("user_id")["standard_requests"].sum()
    prem_sub = usage.loc[usage["is_premium"]].copy()
    prem_sub["equiv"] = prem_sub["premium_cents"].map(premium_equivalent_requests)
    prem_equiv_by_user = prem_sub.groupby("user_id")["equiv"].sum()

    out["_total_standard_requests"] = out.index.map(
        lambda uid: float(std_total.loc[uid]) if uid in std_total.index else 0.0
    )
    out["_total_premium_equiv"] = out.index.map(
        lambda uid: float(prem_equiv_by_user.loc[uid]) if uid in prem_equiv_by_user.index else 0.0
    )

    remaining = (REQUEST_QUOTA - out["_total_standard_requests"]).clip(lower=0)
    covered = pd.concat([out["_total_premium_equiv"], remaining], axis=1).min(axis=1)
    excess = out["_total_premium_equiv"] - covered
    out["on_demand_spend_usd"] = excess.clip(lower=0) * ON_DEMAND_PER_REQUEST_USD

    out = out.rename(
        columns={
            "_total_standard_requests": "total_standard_requests",
            "_total_premium_equiv": "total_premium_equivalent_requests",
        }
    )

    static_cols = ["email", "first_name", "last_name"]
    summary_cols = [
        "total_standard_requests",
        "total_premium_equivalent_requests",
        "on_demand_spend_usd",
    ]

    model_flags = usage.drop_duplicates(subset=["model_intent"]).set_index("model_intent")[
        "is_premium"
    ]
    std_models = sorted(m for m in model_cols if m in model_flags.index and not model_flags[m])
    prem_models = sorted(m for m in model_cols if m in model_flags.index and model_flags[m])
    ordered_models = std_models + prem_models
    rest = [m for m in sorted(model_cols) if m not in ordered_models]
    ordered_models = ordered_models + rest

    for c in ordered_models:
        if c not in out.columns:
            out[c] = 0
        out[c] = pd.to_numeric(out[c], errors="coerce").fillna(0)

    final_cols = ["user_id"] + static_cols + ordered_models + summary_cols
    result = out.reset_index()
    return result[final_cols]


def write_xlsx(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="Usage", index=False)
        ws = writer.sheets["Usage"]
        ws.freeze_panes = "E2"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--csv-usage",
        help="Optional path to usage CSV (columns match SQL output) to skip Databricks.",
    )
    parser.add_argument(
        "--csv-users",
        help="Optional path to team users CSV (user_id, email, first_name, last_name).",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output xlsx path (default: <repo>/AEcopilot1/Dream11_team_usage_report.xlsx)",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    if args.output:
        out = Path(args.output)
    else:
        report_dir = Path(os.environ.get("DREAM11_REPORT_ROOT", str(repo_root / "AEcopilot1")))
        out = report_dir / "Dream11_team_usage_report.xlsx"

    if args.csv_usage and args.csv_users:
        usage = pd.read_csv(args.csv_usage)
        users = pd.read_csv(args.csv_users)
    else:
        usage, users = fetch_from_databricks(TEAM_ID)

    for col in ("is_premium", "standard_requests", "premium_cents"):
        if col not in usage.columns:
            sys.stderr.write(f"Missing column in usage data: {col}\n")
            return 1

    if usage["is_premium"].dtype == object:
        usage["is_premium"] = usage["is_premium"].map(
            lambda x: str(x).lower() in ("true", "1", "t", "yes")
        )

    report = build_report(usage, users)
    write_xlsx(report, out)
    print(f"Wrote {out} ({len(report)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
