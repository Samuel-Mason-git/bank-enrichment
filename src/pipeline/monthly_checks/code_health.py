"""The monthly code check: the repository's own health. Files that have grown too big to read, pipeline modules no test
mentions, broken links in the docs, and (optionally, since it's slow) the test suite itself. It reads the repository
only, not the database, and changes nothing."""
import re
import subprocess
import sys
from pathlib import Path

from monthly_checks.report import FAIL, OK, WARN, Report

BIG_FILE_LINES = 800
LINK = re.compile(r"\]\(([^)\s#]+)(?:#[^)]*)?\)")
DOCS = ("README.md", "SETUP.md", "CONTRIBUTING.md")


def _big_files(repo: Path) -> list[str]:
    big = []
    for path in sorted((repo / "src").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        lines = len(path.read_text(encoding="utf-8").splitlines())
        if lines > BIG_FILE_LINES:
            big.append(f"{path.relative_to(repo).as_posix()} ({lines} lines)")
    return big


def _untested(repo: Path) -> list[str]:
    tests = "\n".join(p.read_text(encoding="utf-8") for p in (repo / "tests").glob("*.py"))
    modules = sorted(p.stem for p in (repo / "src" / "pipeline").glob("*.py") if p.stem != "__init__")
    return [m for m in modules if not re.search(rf"\b{re.escape(m)}\b", tests)]


def _broken_links(repo: Path) -> list[tuple[str, str]]:
    broken = []
    docs = [repo / name for name in DOCS] + sorted((repo / "docs").rglob("*.md"))
    for doc in docs:
        if not doc.exists():
            continue
        for target in LINK.findall(doc.read_text(encoding="utf-8")):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            if not (doc.parent / target).exists():
                broken.append((doc.relative_to(repo).as_posix(), target))
    return broken


def _tests(repo: Path, report: Report) -> None:
    result = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=repo, capture_output=True, text=True)
    last = (result.stdout.strip().splitlines() or ["no output"])[-1]
    if result.returncode == 0:
        report.add(OK, "The test suite passes", last)
    else:
        report.add(FAIL, "The test suite fails", last)


def run(repo: Path, run_tests: bool = False) -> Report:
    report = Report("code")
    big = _big_files(repo)
    if big:
        report.add(WARN, f"{len(big)} file(s) are over {BIG_FILE_LINES} lines",
                   "Big files get hard to change safely. " + "; ".join(big))
    untested = _untested(repo)
    if untested:
        report.add(WARN, f"{len(untested)} pipeline module(s) no test mentions",
                   ", ".join(untested))
    broken = _broken_links(repo)
    for doc, target in broken:
        report.add(FAIL, f"Broken link in {doc}", f"It points at {target}, which doesn't exist.")
    if run_tests:
        _tests(repo, report)
    if not report.findings:
        report.add(OK, "The code looks sound")
    return report
