"""Settings for the monthly checks' agents (the rules and taxonomy checks): whether they run, and which model they use.
Stored in app_settings and set on the Settings page's Checks tab, with the same defaults and fallbacks as the other
feature settings (app_settings).

The default is Haiku, the cheapest model: the agents read a few rows at a time and answer briefly, so a cheaper model
is enough. A stronger one costs several times as much, for a check that runs once a month.
"""
from app_settings import Setting

MODELS = {
    "claude-haiku-5-5": "Haiku 5.5 (default, cheapest)",
    "claude-sonnet-5-5": "Sonnet 5.5 (more capable, several times the cost)",
}

AGENTS_ON = Setting("checks_agents_on", True)
MODEL = Setting("checks_agent_model", "claude-haiku-5-5", choices=tuple(MODELS))

# Whether the Overview shows the line about failed runs and check warnings. Hidden with its x; shown again here.
OVERVIEW_LINE_ON = Setting("overview_problem_line_on", True)

ALL = [AGENTS_ON, MODEL, OVERVIEW_LINE_ON]
