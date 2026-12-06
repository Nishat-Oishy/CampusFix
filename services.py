"""Business rules shared by the student, department and admin panels.

Keeping these in one place means every panel follows the same rules for
routing, status changes, duplicate reports and statistics.
"""
import math
import re

from .db import now

STATUSES = ("Waiting", "On Work", "Completed")
OPEN_STATUSES = ("Waiting", "On Work")
NEXT_STATUS = {"Waiting": "On Work", "On Work": "Completed"}

FLOORS = ["Basement", "Ground"] + [str(n) for n in range(1, 21)] + ["Rooftop"]

# Number of reporting students: the original reporter plus everyone who joined.
AFFECTED_SQL = ("(1 + (SELECT COUNT(*) FROM report_followers f "
                "WHERE f.report_id = r.report_id))")


class RuleError(Exception):
    """Raised when an action breaks a rule (shown to the user as a message)."""


# ---------------------------------------------------------------- formatting

def report_code(report_id):
    """Unique Report ID shown to users, e.g. CF-00012."""
    return f"CF-{int(report_id):05d}"


def parse_report_code(text):
    """Accept 'CF-00012', 'cf12' or '12' and return 12 (or None)."""
    match = re.fullmatch(r"\s*(?:cf-?)?0*(\d+)\s*", text or "", flags=re.IGNORECASE)
    return int(match.group(1)) if match else None


def clean(text):
    """Trim and collapse repeated spaces."""
    return " ".join((text or "").split())


def clean_room(room):
    """Store rooms the same way so 'room 501', 'Rm 501' and '501' match.
    Matching ignores upper/lower case (the column uses COLLATE NOCASE)."""
    room = clean(room)
    return re.sub(r"^(room|rm\.?|no\.?|#)\s*(?=\d)", "", room, flags=re.IGNORECASE)


def floor_label(floor):
    if floor in ("Basement", "Ground", "Rooftop"):
        return f"{floor} floor" if floor != "Rooftop" else "Rooftop"
    return f"Floor {floor}"


def location_label(row):
    room = row["room"]
    place = f"Room {room}" if room[:1].isdigit() else room
    return f"{row['building']}, {floor_label(row['floor'])}, {place}"


# ---------------------------------------------------------------- reports

def active_categories(db):
    return db.execute(
        "SELECT c.*, d.name AS department_name FROM categories c"
        " JOIN departments d ON d.department_id = c.department_id"
        " WHERE d.is_active = 1 ORDER BY c.category_id"
    ).fetchall()


def known_buildings(db):
    rows = db.execute("SELECT DISTINCT building FROM reports ORDER BY building COLLATE NOCASE").fetchall()
    return [row["building"] for row in rows]


def create_report(db, student, form):
    """Validate, route to the linked department (FR-09) and save (FR-08)."""
    title = clean(form.get("title"))
    building = clean(form.get("building"))
    floor = form.get("floor", "")
    room = clean_room(form.get("room"))
    description = (form.get("description") or "").strip()
    category_id = form.get("category_id", type=int)

    errors = {}
    if not 5 <= len(title) <= 120:
        errors["title"] = "Write a title of 5 to 120 characters."
    if not building or len(building) > 60:
        errors["building"] = "Enter the building name."
    if floor not in FLOORS:
        errors["floor"] = "Choose a floor."
    if not room or len(room) > 40:
        errors["room"] = "Enter the room number or place, for example 501 or East washroom."
    if not 10 <= len(description) <= 2000:
        errors["description"] = "Describe the problem in 10 to 2000 characters."
    category = None
    if category_id:
        category = db.execute(
            "SELECT c.*, d.name AS department_name, d.is_active FROM categories c"
            " JOIN departments d ON d.department_id = c.department_id WHERE c.category_id = ?",
            (category_id,),
        ).fetchone()
    if category is None or not category["is_active"]:
        errors["category_id"] = "Choose a category."
    if errors:
        return None, errors

    stamp = now()
    cur = db.execute(
        "INSERT INTO reports (student_user_id, category_id, department_id, title, building, floor, room,"
        " description, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Waiting', ?, ?)",
        (student["user_id"], category["category_id"], category["department_id"], title, building,
         floor, room, description, stamp, stamp),
    )
    report_id = cur.lastrowid
    db.execute(
        "INSERT INTO work_updates (report_id, updated_by, old_status, new_status, note, created_at)"
        " VALUES (?, ?, NULL, 'Waiting', ?, ?)",
        (report_id, student["user_id"], f"Report submitted and sent to the {category['department_name']}.", stamp),
    )
    db.commit()
    return report_id, {}


def find_similar(db, building, floor, room, student_id=None):
    """Open reports at the same building, floor and room (duplicate check)."""
    building, room = clean(building), clean_room(room)
    if not building or not room or floor not in FLOORS:
        return []
    return db.execute(
        f"SELECT r.report_id, r.title, r.description, r.status, r.created_at, r.category_id,"
        f" c.name AS category_name, {AFFECTED_SQL} AS affected,"
        f" (r.student_user_id = :sid OR EXISTS (SELECT 1 FROM report_followers f2"
        f"   WHERE f2.report_id = r.report_id AND f2.student_user_id = :sid)) AS tracking"
        f" FROM reports r JOIN categories c ON c.category_id = r.category_id"
        f" WHERE r.building = :b AND r.floor = :f AND r.room = :r"
        f" AND r.status IN ('Waiting', 'On Work') ORDER BY r.created_at",
        {"sid": student_id or 0, "b": building, "f": floor, "r": room},
    ).fetchall()


def follow_report(db, report, student):
    """Student has the same problem: add them to the existing report."""
    if report["status"] not in OPEN_STATUSES:
        raise RuleError("This report is already completed. Submit a new report if the problem is back.")
    if report["student_user_id"] == student["user_id"]:
        raise RuleError("You submitted this report, so you already receive its updates.")
    db.execute(
        "INSERT OR IGNORE INTO report_followers (report_id, student_user_id, created_at) VALUES (?, ?, ?)",
        (report["report_id"], student["user_id"], now()),
    )
    db.commit()


def unfollow_report(db, report_id, student):
    db.execute("DELETE FROM report_followers WHERE report_id = ? AND student_user_id = ?",
               (report_id, student["user_id"]))
    db.commit()


def change_status(db, report, user, new_status, note=""):
    """Move a report forward: Waiting -> On Work -> Completed (FR-15, FR-16)."""
    note = (note or "").strip()
    if NEXT_STATUS.get(report["status"]) != new_status:
        raise RuleError(f"A report in '{report['status']}' cannot move to '{new_status}'.")
    if new_status == "Completed" and len(note) < 5:
        raise RuleError("Write a completion note (at least 5 characters) so the student knows what was done.")
    if len(note) > 1000:
        raise RuleError("Keep the note under 1000 characters.")
    stamp = now()
    db.execute("UPDATE reports SET status = ?, updated_at = ? WHERE report_id = ?",
               (new_status, stamp, report["report_id"]))
    db.execute(
        "INSERT INTO work_updates (report_id, updated_by, old_status, new_status, note, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (report["report_id"], user["user_id"], report["status"], new_status, note, stamp),
    )
    db.commit()


def add_note(db, report, user, note):
    """Progress note without a status change (use case: Add Work Update Note)."""
    note = (note or "").strip()
    if report["status"] != "On Work":
        raise RuleError("Notes can be added while the work is on going.")
    if not 3 <= len(note) <= 1000:
        raise RuleError("Write a note of 3 to 1000 characters.")
    stamp = now()
    db.execute("UPDATE reports SET updated_at = ? WHERE report_id = ?", (stamp, report["report_id"]))
    db.execute(
        "INSERT INTO work_updates (report_id, updated_by, old_status, new_status, note, created_at)"
        " VALUES (?, ?, 'On Work', 'On Work', ?, ?)",
        (report["report_id"], user["user_id"], note, stamp),
    )
    db.commit()


def report_timeline(db, report_id, show_student_names=False):
    """Status history of one report. Student names are hidden unless the viewer is the admin."""
    return db.execute(
        "SELECT w.*, u.role AS user_role,"
        " CASE WHEN u.role = 'student' AND NOT ? THEN 'Student' ELSE u.name END AS user_name"
        " FROM work_updates w JOIN users u ON u.user_id = w.updated_by"
        " WHERE w.report_id = ? ORDER BY w.created_at, w.update_id",
        (1 if show_student_names else 0, report_id),
    ).fetchall()


# ---------------------------------------------------------------- statistics

def status_counts(db, where="1 = 1", params=()):
    rows = db.execute(f"SELECT r.status, COUNT(*) AS n FROM reports r WHERE {where} GROUP BY r.status",
                      params).fetchall()
    counts = {status: 0 for status in STATUSES}
    for row in rows:
        counts[row["status"]] = row["n"]
    counts["total"] = sum(counts[s] for s in STATUSES)
    return counts


def department_stats(db, only_active=False):
    """Per-department figures for the admin dashboard and analysis (FR-19, FR-24)."""
    where = "WHERE d.is_active = 1" if only_active else ""
    return db.execute(
        "SELECT d.department_id, d.name, d.is_active,"
        " COUNT(r.report_id) AS received,"
        " COALESCE(SUM(r.status = 'Waiting'), 0) AS waiting,"
        " COALESCE(SUM(r.status = 'On Work'), 0) AS on_work,"
        " COALESCE(SUM(r.status = 'Completed'), 0) AS completed,"
        " (SELECT MAX(w.created_at) FROM work_updates w JOIN users u ON u.user_id = w.updated_by"
        "   JOIN reports r2 ON r2.report_id = w.report_id"
        "   WHERE r2.department_id = d.department_id AND u.role = 'department') AS last_update,"
        " (SELECT AVG((julianday(r3.updated_at) - julianday(r3.created_at)) * 24) FROM reports r3"
        "   WHERE r3.department_id = d.department_id AND r3.status = 'Completed') AS avg_hours"
        f" FROM departments d LEFT JOIN reports r ON r.department_id = d.department_id {where}"
        " GROUP BY d.department_id ORDER BY d.department_id"
    ).fetchall()


# ---------------------------------------------------------------- paging

class Page:
    """A slice of a query result plus the numbers needed for page links."""

    def __init__(self, items, page, per_page, total):
        self.items, self.page, self.per_page, self.total = items, page, per_page, total
        self.pages = max(1, math.ceil(total / per_page))

    @property
    def has_prev(self):
        return self.page > 1

    @property
    def has_next(self):
        return self.page < self.pages


def paginate(db, select_sql, count_sql, params, page, per_page):
    total = db.execute(count_sql, params).fetchone()[0]
    page = max(1, min(page, max(1, math.ceil(total / per_page))))
    offset = (page - 1) * per_page
    if isinstance(params, dict):
        items = db.execute(f"{select_sql} LIMIT :_limit OFFSET :_offset",
                           {**params, "_limit": per_page, "_offset": offset}).fetchall()
    else:
        items = db.execute(f"{select_sql} LIMIT ? OFFSET ?", (*params, per_page, offset)).fetchall()
    return Page(items, page, per_page, total)
