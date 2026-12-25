"""An agent that answers questions about your money from the database.

You ask in plain English ("how much did I spend eating out in October vs
September?"); Claude answers by calling the tools below, which read the same
data the dashboard shows, and replies with the figures and where they came
from. Every step it took is kept on the answer, so the page can show its
workings.

Totals go through get_totals, which counts money exactly as the Overview page
does (spend is outgoing spend-role money, income incoming income-role money,
investments and savings net, transfers one direction at a time) -- the usual
way a finance agent goes wrong is adding transfers or pot moves into spend.
run_sql is the escape hatch for anything the fixed tools can't answer: one
SELECT, run in a read-only transaction with a short timeout and a row cap.

Every tool reads through the agent's own database login (AGENT_DB_USER), made
by you, as a role named bank_enrichment_agent (see SETUP.md): read-only, and able to see only what
sql/postgres/schema.sql grants it -- the transaction_roles and transaction_lines
views, subscriptions, the category tables, and budgets (now and in past
months). Not the raw tables, llm_calls, rules or anything else. Without that
login the agent doesn't run; it never falls back to the main, read-write
login. (Recording its calls in llm_calls is the one write, and that goes
through the main login, outside the agent's reach.)

Each call to Claude goes through llm_calls.create (job "finance_agent"), so
it is recorded and costed like every other call, and a daily ceiling on that
job's spend stops new questions once it is reached.

Kept free of pandas: the worker image doesn't have it, and a Telegram /ask
would run there."""
from agent_sql import LONDON, ToolError, _json, agent_con
from agent_tools import BUDGET_TOOLS, CHART_TOOL, TOOLS, build_chart, build_proposal, chart_summary, run_tool
import json
import app_settings
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import psycopg

import ask_settings as ASK
import llm_calls
from database_functions import get_con, get_setting

log = logging.getLogger(__name__)


# The model and its settings (llm_calls.request_kwargs). Haiku with thinking:
# a question is a few tool calls, and thinking is what lets a small model plan
# "compare, then explain the difference" -- for fractions of a penny.
MODEL_SETTINGS = {"model": "claude-haiku-5-5", "effort": "medium", "thinking": True}   # the defaults, also used by the evals


def model_settings() -> dict:
    """The agent's model settings as chosen on the Settings page's Ask tab."""
    return {"model": app_settings.get(ASK.MODEL), "effort": app_settings.get(ASK.EFFORT), "thinking": True}


MAX_TOKENS = 16_000
# Rounds of tool calls per question before it must answer with what it has.
MAX_TOOL_ROUNDS = 10
# USD a London day across every question, after which new ones are refused.
# Set on the dashboard's Settings page (app_settings); this is the default
# until it has been.
DAILY_LIMIT_SETTING = "finance_agent_daily_limit_usd"
DEFAULT_DAILY_LIMIT_USD = 0.30


def daily_limit() -> float:
    """Today's limit, as set on the Settings page -- read on every question, so
    a change applies at once, even to a chat already open."""
    value = get_setting(DAILY_LIMIT_SETTING, DEFAULT_DAILY_LIMIT_USD)
    try:
        return max(float(value), 0.0)
    except (TypeError, ValueError):
        return DEFAULT_DAILY_LIMIT_USD

# Longest tool result handed back to the model, in characters.


class DailyLimitReached(Exception):
    pass


# ── The agent's own, read-only connection ─────────────────────────────────────



# ── Helpers ───────────────────────────────────────────────────────────────────



# The money columns, exactly as the Overview page computes them.




# ── Tools ─────────────────────────────────────────────────────────────────────



# ── Charts (the dashboard only) ───────────────────────────────────────────────
#
# The model never types a chart's figures: it says what to plot, and the
# figures come straight from get_totals, so a chart can't show a number the
# data doesn't hold.



# ── Budgets ───────────────────────────────────────────────────────────────────
#
# Read through the agent's own login, by the same code as the Budget page. A
# proposal changes nothing: it goes on the answer, and only you confirming it
# (on the Ask page, or a Telegram button) sets the budget, through the
# dashboard's or the server's own login.



# What the page shows while a tool runs.




# ── Prompt ────────────────────────────────────────────────────────────────────

def system_prompt(today: date, channel: str = "dashboard") -> str:
    return f"""You answer questions about the user's personal finances from their own bank data (a UK Monzo account, amounts in £), using the tools provided. Today is {today:%A %d %B %Y}.

How to work:
- Get every figure from a tool. Never estimate, guess, or carry figures over from general knowledge. If the data can't answer the question, say so plainly.
- Use get_totals for any "how much" question: it counts spend, income, savings and transfers the same way the user's dashboard does, so its figures match what they see there. Call it once per period to compare periods.
- When the user names a kind of spending in their own words, check list_categories first and use the exact category names.
- Use find_transactions for specific payments, and to explain what is behind a total.
- Use run_sql only when no other tool can answer, and follow the same role rules for totals.
- Turn relative dates ("last month", "this year", "since the summer") into exact dates, and say which dates you used.

How to answer:
- Lead with the answer in one or two sentences, with the figures (£1,234.56). Then add only the detail that helps: the biggest contributors, the change versus the comparison period, anything surprising.
- Keep it short and plain. Use a small table only when comparing several items.
- Treat transfers between the user's own accounts, savings pots and refunds as what the data says they are, not as spending or income.""" + (
        "\n- You're replying in a Telegram chat on a phone: keep it to a few short lines (about 120 words at most), "
        "bold the key figures with **, and don't use tables or headings."
        if channel == "telegram" else
        "\n- Whenever your answer breaks money down across three or more categories, merchants or months "
        "(\"where did my money go\", \"month by month\", \"compared with\"), also call show_chart once, with the "
        "same period and filters, so the breakdown appears as a chart under your answer. Not for one or two figures.")


# ── The agent ─────────────────────────────────────────────────────────────────

@dataclass
class Step:
    tool: str
    input: dict
    output: str
    is_error: bool = False


@dataclass
class Answer:
    text: str
    steps: list[Step] = field(default_factory=list)
    cost_usd: float = 0.0
    stop_reason: str | None = None
    charts: list[dict] = field(default_factory=list)   # from show_chart, for the page to draw
    proposals: list[dict] = field(default_factory=list)  # from propose_budget: waiting for you to confirm


def spent_today() -> float:
    """USD spent on finance_agent calls so far today, London time."""
    return float(get_con().execute(
        """SELECT COALESCE(SUM(cost_usd), 0) FROM llm_calls
           WHERE job = 'finance_agent'
             AND (started_at AT TIME ZONE 'Europe/London')::date = (now() AT TIME ZONE 'Europe/London')::date"""
    ).fetchone()[0])


class FinanceAgent:
    """One conversation. ask() can be called again with a follow-up: the
    history (thinking blocks included, passed back unchanged as the API
    requires) stays on the object."""

    def __init__(self, client, settings: dict | None = None, daily_limit_usd: float | None = None,
                 job: str = "finance_agent", channel: str = "dashboard"):
        """job names its calls in llm_calls: agent_eval.py uses its own, so an
        eval neither counts against nor is stopped by the Ask page's daily limit."""
        self.client = client
        self.settings = settings or model_settings()
        self._daily_limit_usd = daily_limit_usd   # None: the Settings page's, read when asked
        self.messages: list[dict] = []
        self.cost_usd = 0.0
        self.job = job
        self.channel = channel   # "telegram" asks for short, phone-sized replies

    @property
    def daily_limit_usd(self) -> float:
        return daily_limit() if self._daily_limit_usd is None else self._daily_limit_usd

    def _call(self, today: date, **extra):
        response = llm_calls.create(
            self.client, job=self.job, prompt_fn=system_prompt,
            **llm_calls.request_kwargs(self.settings, MAX_TOKENS),
            # Cached: the tools and instructions are the same on every call
            # of the day, so each follow-up only pays full price for what's new.
            system=[{"type": "text", "text": system_prompt(today, self.channel), "cache_control": {"type": "ephemeral"}}],
            tools=TOOLS + BUDGET_TOOLS + ([CHART_TOOL] if self.channel == "dashboard" else []),
            messages=self.messages, **extra,
        )
        tokens = llm_calls._tokens(getattr(response, "usage", None))
        model = llm_calls._str(getattr(response, "model", None)) or self.settings["model"]
        cost = llm_calls.cost(llm_calls.prices_for(model, today), tokens) or 0.0
        return response, cost

    def ask(self, question: str, on_step=None) -> Answer:
        """Answer one question. on_step(Step) is called as each tool finishes,
        for a live view of what it's doing. Raises DailyLimitReached before
        sending anything once today's spend has reached the limit, and
        AgentNotConfigured without its read-only login."""
        agent_con()
        limit = self.daily_limit_usd
        if self.job == "finance_agent" and spent_today() >= limit:
            raise DailyLimitReached(
                f"Today's limit of ${limit:.2f} for questions has been reached -- it resets at midnight, "
                "or raise it on the Settings page.")
        today = datetime.now(LONDON).date()
        start = len(self.messages)
        self.messages.append({"role": "user", "content": question})
        answer = Answer(text="")
        try:
            for round_no in range(MAX_TOOL_ROUNDS + 1):
                last_round = round_no == MAX_TOOL_ROUNDS
                response, cost = self._call(today, **({"tool_choice": {"type": "none"}} if last_round else {}))
                answer.cost_usd += cost
                answer.stop_reason = response.stop_reason
                # Answers summarise your finances, and llm_calls goes to bronze
                # for good: like every other job, a reply's text is kept only
                # when it couldn't be used (cut off, refused), to see why.
                llm_calls.parsed(response.stop_reason in ("end_turn", "tool_use"))
                self.messages.append({"role": "assistant", "content": response.content})

                tool_uses = [b for b in response.content if getattr(b, "type", None) == "tool_use"]
                if response.stop_reason != "tool_use" or not tool_uses:
                    break
                results = []
                for block in tool_uses:
                    if block.name == CHART_TOOL["name"] and self.channel == "dashboard":
                        try:
                            chart = build_chart(dict(block.input or {}))
                            answer.charts.append(chart)
                            output, is_error = _json(chart_summary(chart)), False
                        except ToolError as e:
                            output, is_error = str(e), True
                        except Exception as e:
                            log.exception("finance agent chart failed")
                            output, is_error = f"The chart failed: {type(e).__name__}: {e}"[:500], True
                    elif block.name == "propose_budget":
                        try:
                            proposal = build_proposal(dict(block.input or {}))
                            answer.proposals.append(proposal)
                            output = _json({"proposal_shown": True, "applied": False,
                                            "note": "Waiting for the user to confirm it with a button; nothing has changed."})
                            is_error = False
                        except ToolError as e:
                            output, is_error = str(e), True
                    else:
                        output, is_error = run_tool(block.name, block.input)
                    step = Step(block.name, dict(block.input or {}), output, is_error)
                    answer.steps.append(step)
                    if on_step:
                        on_step(step)
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": output, "is_error": is_error})
                if round_no == MAX_TOOL_ROUNDS - 1:
                    results.append({"type": "text", "text": "That is the last tool call allowed for this question: "
                                                            "answer now with what you have, and say if anything is missing."})
                self.messages.append({"role": "user", "content": results})
        except Exception:
            # Leave the conversation as it was, so a retry or follow-up isn't
            # sent a half-finished exchange the API would reject.
            del self.messages[start:]
            raise

        answer.text = llm_calls.response_text(response)
        if answer.stop_reason == "max_tokens":
            answer.text += "\n\n(The answer was cut off -- try a narrower question.)"
        elif answer.stop_reason == "refusal" or not answer.text:
            answer.text = answer.text or "I couldn't answer that one. Try rephrasing it."
        self.cost_usd += answer.cost_usd
        return answer
