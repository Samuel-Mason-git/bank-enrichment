"""What a monthly check reports: findings, each OK, a warning or a failure. A run is stored whole in check_reports, so the
history of each check is kept, and it's the source for "is this check due" as well."""
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

OK, WARN, FAIL = "ok", "warn", "fail"
SEVERITIES = (OK, WARN, FAIL)
# How long a check's last run counts as current. Health is weekly; the rest are monthly.
FREQUENCY = {"weekly": timedelta(days=7), "monthly": timedelta(days=28)}


@dataclass
class Finding:
    severity: str
    title: str
    detail: str = ""

    def __post_init__(self):
        if self.severity not in SEVERITIES:
            raise ValueError(f"unknown severity {self.severity!r}")


@dataclass
class Report:
    check: str
    findings: list[Finding] = field(default_factory=list)

    def add(self, severity: str, title: str, detail: str = "") -> None:
        self.findings.append(Finding(severity, title, detail))

    @property
    def status(self) -> str:
        severities = {f.severity for f in self.findings}
        if FAIL in severities:
            return FAIL
        if WARN in severities:
            return WARN
        return OK

    def summary(self) -> str:
        problems = [f for f in self.findings if f.severity != OK]
        if not problems:
            return f"{self.check}: all clear"
        return f"{self.check}: {len(problems)} to look at"

    def as_text(self) -> str:
        icons = {OK: "✅", WARN: "⚠️", FAIL: "❌"}
        lines = [f"<b>{self.check.title()} check</b> — {self.status.upper()}"]
        for f in self.findings:
            line = f"{icons[f.severity]} {f.title}"
            if f.detail:
                line += f"\n    {f.detail}"
            lines.append(line)
        return "\n".join(lines)

    def as_json(self) -> str:
        return json.dumps([asdict(f) for f in self.findings])


def store(con, report: Report, run_at: datetime) -> int:
    """Keep this run. Returns the report id."""
    row = con.execute(
        """INSERT INTO check_reports (check_name, run_at, status, findings)
           VALUES (%s, %s, %s, %s::jsonb) RETURNING report_id""",
        [report.check, run_at, report.status, report.as_json()],
    ).fetchone()
    return int(row[0])


def last_run(con, check: str) -> datetime | None:
    row = con.execute("SELECT MAX(run_at) FROM check_reports WHERE check_name = %s", [check]).fetchone()
    return row[0] if row else None


def is_due(last: datetime | None, frequency: str, now: datetime) -> bool:
    """Due if it has never run, or its last run is older than its frequency."""
    if last is None:
        return True
    return now - last >= FREQUENCY[frequency]
