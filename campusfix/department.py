"""Department panel: dashboard, assigned reports, task lists, task history, profile
(FR-13 to FR-18).

Privacy (NFR-11): a department never sees the student's name, student ID or
email. The ReportQueryBuilder.for_department() step and the ReportAccessProxy
both leave those fields out. A department identifies each report by its Report ID.

Design patterns used here (search for "DESIGN PATTERN:"):
Builder + Strategy (task lists), Proxy (own_task), Facade (status changes).
"""
from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for

from .db import get_db
from .patterns.builder import ReportQueryBuilder
from .patterns.facade import report_service
from .patterns.strategy import OldestFirst, RecentlyUpdatedFirst
from .security import role_required
from .services import RuleError, paginate, report_code, status_counts
from .student import change_password

bp = Blueprint("department", __name__, url_prefix="/department")

LISTS = {
    "all": (None, "Assigned reports"),
    "waiting": ("Waiting", "Waiting tasks"),
    "ongoing": ("On Work", "Ongoing tasks"),
    "completed": ("Completed", "Completed tasks"),
}


def own_task(report_id):
    # DESIGN PATTERN: Proxy - 403 if the report belongs to another department,
    # and the student's identity is removed before we get it.
    return report_service().report_for(g.user, report_id)


def department_counts():
    return status_counts(get_db(), "r.department_id = ?", (g.user.department_id,))


@bp.route("/")
@role_required("department")
def dashboard():
    db = get_db()
    # DESIGN PATTERN: Builder + Strategy - same builder, two different ordering strategies.
    waiting = ReportQueryBuilder().for_department(g.user.department_id).with_status("Waiting") \
        .sorted_by(OldestFirst()).build()
    ongoing = ReportQueryBuilder().for_department(g.user.department_id).with_status("On Work") \
        .sorted_by(RecentlyUpdatedFirst()).build()
    service = report_service()
    return render_template(
        "department/dashboard.html", counts=department_counts(),
        waiting=db.execute(f"{waiting.select_sql} LIMIT 5", waiting.params).fetchall(),
        ongoing=db.execute(f"{ongoing.select_sql} LIMIT 5", ongoing.params).fetchall(),
        # Admin reminders, delivered by the DepartmentNotifier observer.
        reminders=service.unread_notifications(g.user),
        reminded=service.unread_report_ids(g.user),
    )


@bp.route("/reminders/read", methods=["POST"])
@role_required("department")
def mark_all_read():
    report_service().mark_read(g.user)
    return redirect(url_for("department.dashboard"))


@bp.route("/tasks")
@role_required("department")
def tasks():
    current = request.args.get("list", "all")
    if current not in LISTS:
        current = "all"
    status, heading = LISTS[current]
    query_text = request.args.get("q", "").strip()
    # DESIGN PATTERN: Strategy - open work oldest first, finished work most recent first.
    strategy = OldestFirst() if status in ("Waiting", "On Work") else RecentlyUpdatedFirst()
    # DESIGN PATTERN: Builder - the query is assembled step by step.
    query = (ReportQueryBuilder()
             .for_department(g.user.department_id)
             .with_status(status)
             .matching(query_text)
             .sorted_by(strategy)
             .build())
    page = paginate(get_db(), query.select_sql, query.count_sql, query.params,
                    request.args.get("page", 1, type=int), current_app.config["PER_PAGE"])
    return render_template("department/tasks.html", page=page, current=current, heading=heading,
                           counts=department_counts(), query=query_text,
                           reminded=report_service().unread_report_ids(g.user))


@bp.route("/tasks/<int:report_id>")
@role_required("department")
def task_detail(report_id):
    report = own_task(report_id)
    service = report_service()
    service.mark_read(g.user, report_id)  # the reminders for this task have now been seen
    return render_template("department/task_detail.html", report=report, timeline=service.timeline(report_id),
                           reminders=service.reminders_for(report_id))


@bp.route("/tasks/<int:report_id>/start", methods=["POST"])
@role_required("department")
def start(report_id):
    # DESIGN PATTERN: Facade - start_work() changes the status and informs the observers.
    return _act(report_id, lambda service, report: service.start_work(g.user, report, request.form.get("note")),
                "Work started on {code}. The student can see it now.")


@bp.route("/tasks/<int:report_id>/complete", methods=["POST"])
@role_required("department")
def complete(report_id):
    return _act(report_id, lambda service, report: service.complete_work(g.user, report, request.form.get("note")),
                "{code} marked as completed. The student and admin can see your note.")


@bp.route("/tasks/<int:report_id>/note", methods=["POST"])
@role_required("department")
def note(report_id):
    return _act(report_id, lambda service, report: service.add_note(g.user, report, request.form.get("note")),
                "Progress note added to {code}.")


def _act(report_id, action, message):
    report = own_task(report_id)
    try:
        action(report_service(), report)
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
        "SELECT w.*, r.title FROM work_updates w"
        " JOIN reports r ON r.report_id = w.report_id JOIN users u ON u.user_id = w.updated_by"
        " WHERE r.department_id = ? AND u.role = 'department' ORDER BY w.created_at DESC, w.update_id DESC",
        "SELECT COUNT(*) FROM work_updates w JOIN reports r ON r.report_id = w.report_id"
        " JOIN users u ON u.user_id = w.updated_by WHERE r.department_id = ? AND u.role = 'department'",
        (g.user.department_id,), request.args.get("page", 1, type=int), current_app.config["PER_PAGE"],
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
