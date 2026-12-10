# =====================================================================================
# DESIGN PATTERN: OBSERVER (Lecture 9)
#
# Problem:  when a report is submitted, changes status or gets a note, several things
#           must happen: the change is saved in the status history (FR-25), and the
#           student who reported it, plus every student who joined it, must be told.
#           If the code that changes the status did all of this itself, every new
#           reaction (email, SMS, statistics) would mean editing that code again.
# Solution: the report "subject" keeps a list of observers. When something happens it
#           sends one ReportEvent to all of them, and each observer reacts in its own way.
#           New reactions are added by attaching another observer.
#
#   Subject            -> ReportSubject (attach, detach, notify)
#   Observer           -> ReportObserver (update)
#   Concrete observers -> StatusHistoryRecorder, StudentNotifier
# =====================================================================================
from dataclasses import dataclass

from ..db import now
from ..services import report_code

SUBMITTED, STATUS_CHANGED, NOTE_ADDED = "submitted", "status_changed", "note_added"


@dataclass
class ReportEvent:
    kind: str            # SUBMITTED, STATUS_CHANGED or NOTE_ADDED
    report_id: int
    title: str
    actor: object        # the User who caused the event
    old_status: str = None
    new_status: str = None
    note: str = ""
    time: str = ""


class ReportObserver:
    """Observer interface."""

    def update(self, event: ReportEvent):
        raise NotImplementedError


class ReportSubject:
    """Subject: keeps the observers and tells all of them about every event."""

    def __init__(self):
        self._observers = []

    def attach(self, observer: ReportObserver):
        if observer not in self._observers:
            self._observers.append(observer)

    def detach(self, observer: ReportObserver):
        self._observers.remove(observer)

    def notify(self, event: ReportEvent):
        event.time = event.time or now()
        for observer in self._observers:
            observer.update(event)


class StatusHistoryRecorder(ReportObserver):
    """Saves every event in the work_updates table (status history, FR-17 and FR-25)."""

    def __init__(self, db):
        self.db = db

    def update(self, event):
        self.db.execute(
            "INSERT INTO work_updates (report_id, updated_by, old_status, new_status, note, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (event.report_id, event.actor.user_id, event.old_status, event.new_status, event.note, event.time),
        )


class StudentNotifier(ReportObserver):
    """Tells the reporting student and every student who joined the report (FR-11)."""

    def __init__(self, db):
        self.db = db

    def update(self, event):
        if event.kind == SUBMITTED:
            return  # the student who submitted it already knows
        code = report_code(event.report_id)
        if event.kind == STATUS_CHANGED:
            message = f"{code} \"{event.title}\" is now {event.new_status}."
        else:
            message = f"New progress note on {code} \"{event.title}\"."
        recipients = self.db.execute(
            "SELECT student_user_id FROM reports WHERE report_id = ?"
            " UNION SELECT student_user_id FROM report_followers WHERE report_id = ?",
            (event.report_id, event.report_id),
        ).fetchall()
        for row in recipients:
            if row["student_user_id"] == event.actor.user_id:
                continue
            self.db.execute(
                "INSERT INTO notifications (user_id, report_id, message, created_at) VALUES (?, ?, ?, ?)",
                (row["student_user_id"], event.report_id, message, event.time),
            )
