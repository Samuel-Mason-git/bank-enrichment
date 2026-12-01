-- A read-only login for the monthly checks that read the figures and the rules (src/pipeline/monthly_checks:
-- rules, taxonomy and figures). It can read the relations listed below and nothing else: no writes, and no
-- settings, secrets or bank payloads. The health check and the code check don't use it.
--
-- Run once, as the database owner:  psql -f sql/postgres/monitor_role.sql  (see docs/agents/monthly-checks.md).
-- Then set MONITOR_DB_USER and MONITOR_DB_PASSWORD in config/.env.
--
-- The checks' own tests fail if they read a relation not listed here (tests/test_monthly_checks.py), so this list
-- and the checks stay in step.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'bank_enrichment_monitor') THEN
        CREATE ROLE bank_enrichment_monitor LOGIN;
    END IF;
END $$;

DO $$
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO bank_enrichment_monitor', current_database());
END $$;

GRANT USAGE ON SCHEMA public TO bank_enrichment_monitor;

GRANT SELECT ON transactions, transaction_lines, refund_links,
                rules, subcategories, parent_categories, category_roles
    TO bank_enrichment_monitor;
