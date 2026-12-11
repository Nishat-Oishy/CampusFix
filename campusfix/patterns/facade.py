# =====================================================================================
# DESIGN PATTERN: FACADE (Lecture 12)
#
# Problem:  submitting or updating a report touches many parts of the system: form
#           validation, category routing, the database, the duplicate check, the access
#           proxy, the status history and the student notifications. If every page
#           talked to all of these parts, the pages would be long and tightly coupled.
# Solution: ReportService is one simple front door. A page calls one method such as
#           submit_report() or start_work(), and the facade coordinates the subsystems.
#
#   Facade      -> ReportService
#   Subsystems  -> validate_report_form and route_category (services.py),
#                  ReportRepository + ReportAccessProxy (proxy.py),
#                  ReportSubject + observers (observer.py), the database (db.py)
#   Clients     -> student.py, department.py, admin.py
# =====================================================================================
from flask import g
from werkzeug.exceptions import NotFound

from ..db import get_db, now
from ..services import (NEXT_STATUS, OPEN_STATUSES, REMINDER_GAP_MINUTES, RuleError, find_similar,
                        report_timeline, route_category, validate_report_form)
from .observer import (NOTE_ADDED, REMINDER_SENT, STATUS_CHANGED, SUBMITTED, DepartmentNotifier, ReportEvent,
                       ReportSubject, StatusHistoryRecorder, StudentNotifier)
from .proxy import ReportAccessProxy, ReportRepository


class ReportService:
    def __init__(self, db):
        self.db = db
        self.repository = ReportRepository(db)
        # DESIGN PATTERN: Observer - everything that must react to a report change is attached here.
        self.events = ReportSubject()
        self.events.attach(StatusHistoryRecorder(db))
        self.events.attach(StudentNotifier(db))
        self.events.attach(DepartmentNotifier(db))

    # ---- reading --------------------------------------------------------------

    def report_for(self, user, report_id):
        """Read one report through the protection proxy (403/404 if not allowed)."""
        return ReportAccessProxy(user, self.repository).get(report_id)

    def timeline(self, report_id, show_student_names=False):
        return report_timeline(self.db, report_id, show_student_names)

    def similar_reports(self, building, floor, room, student):
        return find_similar(self.db, building, floor, room, student.user_id)

    # ---- student actions ------------------------------------------------------

    def submit_report(self, student, form):
        """Validate, route to the linked department (FR-09), save as Waiting (FR-08)."""
        data, errors = validate_report_form(form)
        category = route_category(self.db, data["category_id"]) if data["category_id"] else None
        if category is None:
            errors["category_id"] = "Choose a category."
        if errors:
            return None, errors
        stamp = now()
        cur = self.db.execute(
            "INSERT INTO reports (student_user_id, category_id, department_id, title, building, floor, room,"
            " description, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Waiting', ?, ?)",
            (student.user_id, category["category_id"], category["department_id"], data["title"], data["building"],
             data["floor"], data["room"], data["description"], stamp, stamp),
        )
        self.events.notify(ReportEvent(
            SUBMITTED, cur.lastrowid, data["title"], student, None, "Waiting",
            f"Report submitted and sent to the {category['department_name']}.", stamp))
        self.db.commit()
        return cur.lastrowid, {}

    def join_report(self, report_id, student):
        """Same problem: add the student to the existing report instead of a duplicate."""
        report = self.repository.get(report_id)
        if report is None:
            raise NotFound()
        if report["status"] not in OPEN_STATUSES:
            raise RuleError("This report is already completed. Submit a new report if the problem is back.")
        if report["student_user_id"] == student.user_id:
            raise RuleError("You submitted this report, so you already receive its updates.")
        self.db.execute(
            "INSERT OR IGNORE INTO report_followers (report_id, student_user_id, created_at) VALUES (?, ?, ?)",
            (report_id, student.user_id, now()),
        )
        self.db.commit()

    def leave_report(self, report_id, student):
        self.db.execute("DELETE FROM report_followers WHERE report_id = ? AND student_user_id = ?",
                        (report_id, student.user_id))
        self.db.commit()

    # ---- department actions ---------------------------------------------------

    def start_work(self, user, report, note=""):
        self._change_status(user, report, "On Work", note)

    def complete_work(self, user, report, note):
        self._change_status(user, report, "Completed", note)

    def add_note(self, user, report, note):
        """Progress note without a status change (use case: Add Work Update Note)."""
        note = (note or "").strip()
        if report["status"] != "On Work":
            raise RuleError("Notes can be added while the work is on going.")
        if not 3 <= len(note) <= 1000:
            raise RuleError("Write a note of 3 to 1000 characters.")
        stamp = now()
        self.db.execute("UPDATE reports SET updated_at = ? WHERE report_id = ?", (stamp, report["report_id"]))
        self.events.notify(ReportEvent(NOTE_ADDED, report["report_id"], report["title"], user,
                                       "On Work", "On Work", note, stamp))
        self.db.commit()

    def _change_status(self, user, report, new_status, note):
        """Move a report forward: Waiting -> On Work -> Completed (FR-15, FR-16)."""
        note = (note or "").strip()
        if NEXT_STATUS.get(report["status"]) != new_status:
            raise RuleError(f"A report in '{report['status']}' cannot move to '{new_status}'.")
        if new_status == "Completed" and len(note) < 5:
            raise RuleError("Write a completion note (at least 5 characters) so the student knows what was done.")
        if len(note) > 1000:
            raise RuleError("Keep the note under 1000 characters.")
        stamp = now()
        self.db.execute("UPDATE reports SET status = ?, updated_at = ? WHERE report_id = ?",
                        (new_status, stamp, report["report_id"]))
        self.events.notify(ReportEvent(STATUS_CHANGED, report["report_id"], report["title"], user,
                                       report["status"], new_status, note, stamp))
        self.db.commit()

    # ---- admin actions ----------------------------------------------------------

    def send_reminder(self, admin, report, message=""):
        """Remind the report's department about a task that is waiting too long."""
        message = " ".join((message or "").split())
        if report["status"] not in OPEN_STATUSES:
            raise RuleError("This report is already completed, so no reminder is needed.")
        if len(message) > 300:
            raise RuleError("Keep the reminder under 300 characters.")
        if not message:
            message = "Please start work on this report or update its progress."
        recent = self.db.execute(
            "SELECT 1 FROM reminders WHERE report_id = ?"
            " AND julianday('now', 'localtime') - julianday(created_at) < ? / 1440.0",
            (report["report_id"], REMINDER_GAP_MINUTES)).fetchone()
        if recent:
            raise RuleError(f"A reminder for this report was sent less than {REMINDER_GAP_MINUTES} minutes ago.")
        stamp = now()
        self.db.execute(
            "INSERT INTO reminders (report_id, department_id, sent_by, message, created_at) VALUES (?, ?, ?, ?, ?)",
            (report["report_id"], report["department_id"], admin.user_id, message, stamp))
        # DESIGN PATTERN: Observer - DepartmentNotifier delivers it to the department's accounts.
        self.events.notify(ReportEvent(REMINDER_SENT, report["report_id"], report["title"], admin,
                                       report["status"], report["status"], message, stamp))
        self.db.commit()

    def reminders_for(self, report_id):
        return self.db.execute(
            "SELECT m.*, u.name AS sender FROM reminders m JOIN users u ON u.user_id = m.sent_by"
            " WHERE m.report_id = ? ORDER BY m.created_at DESC, m.reminder_id DESC", (report_id,)).fetchall()

    # ---- notifications (filled by the StudentNotifier and DepartmentNotifier observers) ----

    def unread_notifications(self, user, limit=6):
        return self.db.execute(
            "SELECT * FROM notifications WHERE user_id = ? AND is_read = 0 ORDER BY created_at DESC,"
            " notification_id DESC LIMIT ?", (user.user_id, limit)).fetchall()

    def unread_count(self, user):
        return self.db.execute("SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0",
                               (user.user_id,)).fetchone()[0]

    def unread_report_ids(self, user):
        rows = self.db.execute("SELECT DISTINCT report_id FROM notifications WHERE user_id = ? AND is_read = 0",
                               (user.user_id,)).fetchall()
        return {row["report_id"] for row in rows}

    def mark_read(self, user, report_id=None):
        if report_id is None:
            self.db.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (user.user_id,))
        else:
            self.db.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ? AND report_id = ?",
                            (user.user_id, report_id))
        self.db.commit()


def report_service():
    """The facade for the current request."""
    if "report_service" not in g:
        g.report_service = ReportService(get_db())
    return g.report_service
