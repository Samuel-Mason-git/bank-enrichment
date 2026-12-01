"""The monthly taxonomy check: the shape of the category tree, read as a whole. Income that's really money back,
spend that's really money in, categories nothing uses, categories that are near-duplicates of each other, and
categories with no subcategories. The taxonomy review proposes single changes; this looks at the tree between them.
It reports only, and changes nothing."""
import re

import taxonomy_review as tr
from monthly_checks.report import OK, WARN, Report

SIMILAR_AT = 0.6   # Jaccard overlap of the words in two names; at this, they're usually one category written two ways
LISTED = 15        # names shown in one finding before the rest are counted


def _unused(con) -> list[str]:
    rows = con.execute(
        """SELECT p.name, s.name FROM subcategories s
           JOIN parent_categories p ON p.id = s.parent_id
           WHERE s.archived_at IS NULL AND p.archived_at IS NULL
             AND NOT EXISTS (SELECT 1 FROM transaction_lines l
                             WHERE l.llm_category = p.name AND l.llm_subcategory = s.name)
             AND NOT EXISTS (SELECT 1 FROM rules r WHERE r.subcategory_id = s.id AND r.enabled)
           ORDER BY p.name, s.name""").fetchall()
    return [f"{parent} › {sub}" for parent, sub in rows]


def _empty_parents(con) -> list[str]:
    rows = con.execute(
        """SELECT p.name FROM parent_categories p
           WHERE p.archived_at IS NULL
             AND NOT EXISTS (SELECT 1 FROM subcategories s WHERE s.parent_id = p.id AND s.archived_at IS NULL)
           ORDER BY p.name""").fetchall()
    return [r[0] for r in rows]


def _words(name: str) -> frozenset[str]:
    """A name's words, lower-cased, with a plural 's' dropped, so "Coffee Shops" and "Coffee Shop" are the same."""
    words = re.findall(r"[a-z]+", name.casefold())
    return frozenset(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words)


def _alike(con) -> list[tuple[str, str]]:
    names = [(p, s) for p, s in con.execute(
        """SELECT p.name, s.name FROM subcategories s
           JOIN parent_categories p ON p.id = s.parent_id
           WHERE s.archived_at IS NULL AND p.archived_at IS NULL
           ORDER BY p.name, s.name""").fetchall()]
    pairs = []
    for i, (pa, a) in enumerate(names):
        for pb, b in names[i + 1:]:
            wa, wb = _words(a), _words(b)
            if wa and wb and len(wa & wb) / len(wa | wb) >= SIMILAR_AT:
                pairs.append((f"{pa} › {a}", f"{pb} › {b}"))
    return pairs


def run(con) -> Report:
    report = Report("taxonomy")
    for finding in tr.structural_findings(con=con):
        report.add(WARN, finding)
    for parent in _empty_parents(con):
        report.add(WARN, f"{parent} has no subcategories", "An empty category can't hold anything; archive it or add one.")
    unused = _unused(con)
    if unused:
        shown = ", ".join(unused[:LISTED])
        more = f" and {len(unused) - LISTED} more" if len(unused) > LISTED else ""
        report.add(WARN, f"{len(unused)} subcategor{'y' if len(unused) == 1 else 'ies'} with nothing in them",
                   f"Nothing is filed there and no rule points at it: {shown}{more}.")
    for a, b in _alike(con):
        report.add(WARN, f"{a} and {b} look like the same thing",
                   "Two names this close usually mean one category. Merging them keeps the figures tidy.")
    if not report.findings:
        report.add(OK, "The category tree looks sound")
    return report
