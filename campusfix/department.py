"""Department panel: dashboard, assigned reports, task lists, task history, profile
(FR-13 to FR-18).

Privacy (NFR-11): queries here never select the student's name, student ID or
email. A department identifies each report only by its Report ID.
"""
from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for

from .db import get_db
from .security import role_required
from .services import (AFFECTED_SQL, RuleError, add_note, change_status, paginate, parse_report_code,
                       report_code, report_timeline, status_counts)
from .student import change_password

bp = Blueprint("department", __name__, url_prefix="/department")

LISTS = {
    "all": (None, "Assigned reports"),
    "waiting": ("Waiting", "Waiting tasks"),
    "ongoing": ("On Work", "Ongoing tasks"),
    "completed": ("Completed", "Completed tasks"),
}
# Report columns a department may see. Student identity columns are left out on purpose.
REPORT_COLUMNS = ("r.report_id, r.title, r.building, r.floor, r.room, r.description, r.status,"
                  " r.created_at, r.updated_at, r.department_id, c.name AS category_name")


def department_id():
    return g.user["department_id"]


def own_task(report_id):
    report = get_db().execute(
        f"SELECT {REPORT_COLUMNS}, {AFFECTED_SQL} AS affected FROM reports r"
        f" JOIN categories c ON c.category_id = r.category_id WHERE r.report_id = ?",
        (report_id,),
    ).fetchone()
    if report is None:
        abort(404)
    if report["department_id"] != department_id():
        abort(403)
    return report


@bp.route("/")
@role_required("department")
def dashboard():
    db = get_db()
    counts = status_counts(db, "r.department_id = ?", (department_id(),))
    waiting = db.execute(
        f"SELECT {REPORT_COLUMNS}, {AFFECTED_SQL} AS affected FROM reports r"
        f" JOIN categories c ON c.category_id = r.category_id"
        f" WHERE r.department_id = ? AND r.status = 'Waiting' ORDER BY r.created_at LIMIT 5",
        (department_id(),),
    ).fetchall()
    ongoing = db.execute(
        f"SELECT {REPORT_COLUMNS}, {AFFECTED_SQL} AS affected FROM reports r"
        f" JOIN categories c ON c.category_id = r.category_id"
        f" WHERE r.department_id = ? AND r.status = 'On Work' ORDER BY r.updated_at LIMIT 5",
        (department_id(),),
    ).fetchall()
    return render_template("department/dashboard.html", counts=counts, waiting=waiting, ongoing=ongoing)


@bp.route("/tasks")
@role_required("department")
def tasks():
    db = get_db()
    current = request.args.get("list", "all")
    if current not in LISTS:
        current = "all"
    status, heading = LISTS[current]
    where, params = "r.department_id = ?", [department_id()]
    if status:
        where += " AND r.status = ?"
        params.append(status)
    query = request.args.get("q", "").strip()
    if query:
        report_id = parse_report_code(query) if query.upper().startswith("CF") else None
        if report_id:
            where += " AND r.report_id = ?"
            params.append(report_id)
        else:
            where += " AND (r.title LIKE ? OR r.building LIKE ? OR r.room LIKE ?)"
            params += [f"%{query}%"] * 3
    order = "r.created_at" if status in ("Waiting", "On Work") else "r.updated_at DESC"
    page = paginate(
        db,
        f"SELECT {REPORT_COLUMNS}, {AFFECTED_SQL} AS affected FROM reports r"
        f" JOIN categories c ON c.category_id = r.category_id WHERE {where} ORDER BY {order}",
        f"SELECT COUNT(*) FROM reports r WHERE {where}",
        tuple(params), request.args.get("page", 1, type=int), current_app.config["PER_PAGE"],
    )
    counts = status_counts(db, "r.department_id = ?", (department_id(),))
    return render_template("department/tasks.html", page=page, current=current, heading=heading,
                           counts=counts, query=query)


@bp.route("/tasks/<int:report_id>")
@role_required("department")
def task_detail(report_id):
    report = own_task(report_id)
    return render_template("department/task_detail.html", report=report,
                           timeline=report_timeline(get_db(), report_id))


@bp.route("/tasks/<int:report_id>/start", methods=["POST"])
@role_required("department")
def start(report_id):
    return _update(report_id, "On Work", "Work started on {code}. The student can see it now.")


@bp.route("/tasks/<int:report_id>/complete", methods=["POST"])
@role_required("department")
def complete(report_id):
    return _update(report_id, "Completed", "{code} marked as completed. The student and admin can see your note.")


@bp.route("/tasks/<int:report_id>/note", methods=["POST"])
@role_required("department")
def note(report_id):
    report = own_task(report_id)
    try:
        add_note(get_db(), report, g.user, request.form.get("note"))
        flash("Progress note added.", "success")
    except RuleError as error:
        flash(str(error), "danger")
    return redirect(url_for("department.task_detail", report_id=report_id))


def _update(report_id, new_status, message):
    report = own_task(report_id)
    try:
        change_status(get_db(), report, g.user, new_status, request.form.get("note"))
        flash(message.format(code=report_code(report_id)), "success")
    except RuleError as error:
        flash(str(error), "danger")
    return redirect(url_for("department.task_detail", report_id=report_id))


@bp.route("/history")
@role_required("department")
def history():
    """Every update made by this department's accounts (FR-17)."""
    page = paginate(
        get_db(),
        "SELECT w.*, r.title, u.name AS user_name FROM work_updates w"
        " JOIN reports r ON r.report_id = w.report_id JOIN users u ON u.user_id = w.updated_by"
        " WHERE r.department_id = ? AND u.role = 'department' ORDER BY w.created_at DESC, w.update_id DESC",
        "SELECT COUNT(*) FROM work_updates w JOIN reports r ON r.report_id = w.report_id"
        " JOIN users u ON u.user_id = w.updated_by WHERE r.department_id = ? AND u.role = 'department'",
        (department_id(),), request.args.get("page", 1, type=int), current_app.config["PER_PAGE"],
    )
    return render_template("department/history.html", page=page)


@bp.route("/profile", methods=["GET", "POST"])
@role_required("department")
def profile():
    errors = {}
    if request.method == "POST":
        errors = change_password(get_db(), request.form)
        if not errors:
            flash("Password changed.", "success")
            return redirect(url_for("department.profile"))
    return render_template("department/profile.html", errors=errors)
