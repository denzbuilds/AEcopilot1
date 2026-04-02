-- Dream11 (team 8917357): per-user, per-model usage for the last 30 days.
-- Standard models: raw request counts. Premium models: summed API cents (JSON totalCents, else revenue/1e6).
-- Join usage to userteam so only events for users on the team are included.
-- See scripts/generate_dream11_usage_report.py for pivot, equivalent requests, and on-demand spend.

WITH base AS (
  SELECT
    ue.owningUser AS user_id,
    TRIM(get_json_object(ue.details, '$.toolCallComposer.modelIntent')) AS model_intent,
    TRY_CAST(get_json_object(ue.details, '$.toolCallComposer.tokenUsage.totalCents') AS DOUBLE) AS total_cents_json,
    ue.revenue
  FROM main.analyticsdbpublic.usageevent ue
  INNER JOIN main.maindbpublic.userteam ut
    ON ut.userId = ue.owningUser AND ut.teamId = 8917357
  WHERE ue.owningTeam = 8917357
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
ORDER BY u.email, a.model_intent;
