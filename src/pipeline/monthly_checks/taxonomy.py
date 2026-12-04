"""The monthly taxonomy check: the parts of the category tree that change the figures. Income that's really money
back, spend that's really money in, and rules that point at archived categories. It reports only, and changes nothing."""
import taxonomy_review as tr
from monthly_checks.report import OK, WARN, Report



def run(con) -> Report:
    """Only the findings that point at a real problem with the figures. Empty or unused categories and similar names
    are left alone: they're a matter of taste, not of the numbers being wrong."""
    report = Report("taxonomy")
    for finding in tr.structural_findings(con=con):
        report.add(WARN, finding)
    if not report.findings:
        report.add(OK, "The category tree looks sound")
    return report
