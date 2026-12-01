"""The tool loop the monthly checks' agents share. An agent gets its check's findings and a set of read-only tools; it
calls the tools as often as it needs (up to MAX_ROUNDS), then answers with a JSON array of the concerns it has
evidence for. Its answer is checked in code before anything is reported: only well-formed warn and fail findings
get through, and a tool that's asked for something it doesn't do gets an error back rather than failing the run."""
import json
import logging

import llm_calls
from monthly_checks.report import FAIL, WARN, Report

log = logging.getLogger(__name__)

MAX_TOKENS = 2048
MAX_ROUNDS = 8        # tool rounds before the agent must answer
MAX_FINDINGS = 6      # what an agent may add to one report
SEVERITIES = {WARN, FAIL}


def tool(name: str, description: str, properties: dict | None = None, required=()) -> dict:
    return {"name": name, "description": description,
            "input_schema": {"type": "object", "properties": properties or {}, "required": list(required)}}


def parse_findings(raw: str) -> list[dict]:
    """The agent's findings: a JSON array of {severity, title, detail}. Anything malformed is dropped, not guessed at."""
    try:
        items = json.loads(raw[raw.index("["):raw.rindex("]") + 1])
    except (ValueError, json.JSONDecodeError) as e:
        raise ValueError(f"the agent's answer had no JSON array: {e}") from e
    findings = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        severity, title = item.get("severity"), item.get("title")
        if severity in SEVERITIES and isinstance(title, str) and title.strip():
            findings.append({"severity": severity, "title": title.strip(),
                             "detail": str(item.get("detail") or "").strip()})
    return findings[:MAX_FINDINGS]


def _call(handlers: dict, name: str, args: dict) -> dict:
    handler = handlers.get(name)
    if handler is None:
        return {"error": f"there is no tool called {name!r}"}
    try:
        return handler(**(args or {}))
    except (TypeError, ValueError, KeyError) as e:
        return {"error": f"could not answer: {e}"}


def investigate(client, job: str, instructions: str, question: str, tools: list[dict], handlers: dict,
                model: str, txn_ids=()) -> list[dict]:
    """Run the agent until it answers. Returns its findings. Raises if it never answers, or answers unusably."""
    messages = [{"role": "user", "content": question}]
    for _ in range(MAX_ROUNDS):
        response = llm_calls.create(client, job=job, txn_ids=list(txn_ids), model=model, max_tokens=MAX_TOKENS,
                                    system=instructions, tools=tools, messages=messages)
        if getattr(response, "stop_reason", None) != "tool_use":
            break
        messages.append({"role": "assistant", "content": response.content})
        messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": block.id,
             "content": json.dumps(_call(handlers, block.name, block.input), default=str)}
            for block in response.content if getattr(block, "type", None) == "tool_use"
        ]})
    else:
        raise ValueError(f"the agent asked for tools {MAX_ROUNDS} times and never answered")
    raw = llm_calls.response_text(response)
    try:
        findings = parse_findings(raw)
    except ValueError:
        llm_calls.parsed(False)
        raise
    llm_calls.parsed(True, len(findings))
    return findings


def add_to(report: Report, findings: list[dict]) -> None:
    """Add the agent's findings to the check's report, marked as the agent's."""
    for f in findings:
        report.add(f["severity"], f"Agent: {f['title']}", f["detail"])


def run_agent(report: Report, client, job: str, instructions: str, tools: list[dict], handlers: dict,
              model: str, txn_ids=()) -> None:
    """Let an agent look further into a check. Its failure is reported, not raised: the deterministic findings
    stand either way."""
    lines = "\n".join(f"- [{f.severity}] {f.title}" + (f": {f.detail}" if f.detail else "") for f in report.findings)
    question = (f"The deterministic check '{report.check}' found:\n{lines or '- nothing'}\n\n"
                "Investigate with your tools, then answer with the JSON array.")
    try:
        add_to(report, investigate(client, job, instructions, question, tools, handlers, model, txn_ids))
    except Exception as e:
        log.error(f"The {report.check} agent failed: {e}", exc_info=True)
        report.add(WARN, f"The {report.check} agent couldn't finish", str(e)[:200])
