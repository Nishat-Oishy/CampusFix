# =====================================================================================
# DESIGN PATTERN: PROXY - protection proxy (Lecture 15)
#
# Problem:  one report can be opened by three kinds of users, with different rights:
#           - a student only if they submitted or joined it,
#           - a department only if it was routed to that department, and the department
#             must never see who reported it (NFR-11),
#           - the admin can see everything.
#           Repeating these checks in every page is risky: one forgotten check leaks data.
# Solution: pages never read a report from the repository directly. They ask a
#           ReportAccessProxy, which has the same get() method, checks the rights,
#           removes private fields for departments, and only then passes the report on.
#
#   Subject       -> the get(report_id) interface
#   Real subject  -> ReportRepository (reads the database)
#   Proxy         -> ReportAccessProxy (checks access before calling the real subject)
# =====================================================================================
from werkzeug.exceptions import Forbidden, NotFound

from ..services import AFFECTED_SQL

# Fields that identify the student. The proxy removes them before a department sees a report.
STUDENT_IDENTITY_FIELDS = ("student_user_id", "student_name", "student_code", "student_email", "academic_dept")


class ReportRepository:
    """Real subject: loads a full report with everything about it."""

    def __init__(self, db):
        self.db = db

    def get(self, report_id):
        row = self.db.execute(
            f"SELECT r.*, c.name AS category_name, d.name AS department_name, u.name AS student_name,"
            f" u.student_id AS student_code, u.email AS student_email, u.academic_dept,"
            f" {AFFECTED_SQL} AS affected FROM reports r"
            f" JOIN categories c ON c.category_id = r.category_id"
            f" JOIN departments d ON d.department_id = r.department_id"
            f" JOIN users u ON u.user_id = r.student_user_id WHERE r.report_id = ?",
            (report_id,),
        ).fetchone()
        return dict(row) if row else None

    def is_follower(self, report_id, user_id):
        return self.db.execute("SELECT 1 FROM report_followers WHERE report_id = ? AND student_user_id = ?",
                               (report_id, user_id)).fetchone() is not None


class ReportAccessProxy:
    """Proxy: same get() as the repository, but only returns what this user may see."""

    def __init__(self, user, repository):
        self.user = user
        self._repository = repository

    def get(self, report_id):
        report = self._repository.get(report_id)
        if report is None:
            raise NotFound()

        if self.user.role == "admin":
            return report

        if self.user.role == "student":
            report["is_owner"] = report["student_user_id"] == self.user.user_id
            if not report["is_owner"] and not self._repository.is_follower(report_id, self.user.user_id):
                raise Forbidden()
            if not report["is_owner"]:
                # Students who joined a report do not learn who first reported it.
                for name in STUDENT_IDENTITY_FIELDS:
                    report.pop(name, None)
            return report

        if self.user.role == "department":
            if report["department_id"] != self.user.department_id:
                raise Forbidden()
            for name in STUDENT_IDENTITY_FIELDS:
                report.pop(name, None)
            return report

        raise Forbidden()
