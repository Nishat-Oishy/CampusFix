"""Student panel: dashboard, submit report, previous reports, profile (FR-06 to FR-12).

Duplicate handling: before a report is saved, the student sees open reports
at the same building, floor and room. If it is the same problem, the student
joins that report instead of creating a new one, and receives its updates.

Design patterns used here (search for "DESIGN PATTERN:"):
Facade (report_service), Proxy (report_for), Builder + Strategy (report lists).
"""
from flask import Blueprint, current_app, flash, g, jsonify, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from .db import get_db
from .patterns.builder import ReportQueryBuilder
from .patterns.facade import report_service
from .patterns.strategy import NewestFirst, RecentlyUpdatedFirst
from .security import role_required
from .services import RuleError, active_categories, clean, known_buildings, paginate, report_code

bp = Blueprint("student", __name__, url_prefix="/student")

FILTERS = {"all": None, "waiting": "Waiting", "onwork": "On Work", "completed": "Completed"}


@bp.route("/")
@role_required("student")
def dashboard():
    db = get_db()
    service = report_service()
    # DESIGN PATTERN: Builder + Strategy - the five most recently updated reports.
    query = ReportQueryBuilder().visible_to_student(g.user.user_id).sorted_by(RecentlyUpdatedFirst()).build()
    recent = db.execute(f"{query.select_sql} LIMIT 5", query.params).fetchall()
    rows = db.execute(f"SELECT status, COUNT(*) AS n FROM ({query.select_sql}) GROUP BY status",
                      query.params).fetchall()
    counts = {"Waiting": 0, "On Work": 0, "Completed": 0}
    counts.update({row["status"]: row["n"] for row in rows})
    counts["total"] = sum(counts.values())
    return render_template("student/dashboard.html", counts=counts, recent=recent,
                           categories=active_categories(db),
                           notifications=service.unread_notifications(g.user),
                           unread=service.unread_report_ids(g.user))


@bp.route("/notifications/read", methods=["POST"])
@role_required("student")
def mark_all_read():
    report_service().mark_read(g.user)
    return redirect(url_for("student.dashboard"))


@bp.route("/reports/new", methods=["GET", "POST"])
@role_required("student")
def new_report():
    db = get_db()
    service = report_service()
    form = request.form
    errors, similar = {}, []

    if request.method == "POST":
        similar = service.similar_reports(form.get("building"), form.get("floor"), form.get("room"), g.user)
        if similar and "1" not in form.getlist("confirm_new"):
            # Show existing reports at this location first. The student decides.
            flash("There are open reports at this location. If one is your problem, join it. "
                  "If not, submit yours as a new report.", "warning")
        else:
            # DESIGN PATTERN: Facade - one call validates, routes, saves and notifies observers.
            report_id, errors = service.submit_report(g.user, form)
            if report_id:
                flash(f"Report {report_code(report_id)} submitted. It has been sent to the right department.",
                      "success")
                return redirect(url_for("student.report_detail", report_id=report_id))

    return render_template("student/new_report.html", form=form, errors=errors, similar=similar,
                           categories=active_categories(db), buildings=known_buildings(db))


@bp.route("/reports/similar")
@role_required("student")
def similar_reports():
    """Called by the report form while the student types the location."""
    rows = report_service().similar_reports(request.args.get("building"), request.args.get("floor"),
                                            request.args.get("room"), g.user)
    return jsonify([{
        "id": row["report_id"],
        "code": report_code(row["report_id"]),
        "title": row["title"],
        "summary": row["description"][:140] + ("..." if len(row["description"]) > 140 else ""),
        "category": row["category_name"],
        "category_id": row["category_id"],
        "status": row["status"],
        "affected": row["affected"],
        "tracking": bool(row["tracking"]),
        "detail_url": url_for("student.report_detail", report_id=row["report_id"]),
        "follow_url": url_for("student.follow", report_id=row["report_id"]),
    } for row in rows])


@bp.route("/reports")
@role_required("student")
def reports():
    current = request.args.get("status", "all")
    if current not in FILTERS:
        current = "all"
    # DESIGN PATTERN: Builder (steps) + Strategy (NewestFirst ordering).
    query = (ReportQueryBuilder()
             .visible_to_student(g.user.user_id)
             .with_status(FILTERS[current])
             .sorted_by(NewestFirst())
             .build())
    page = paginate(get_db(), query.select_sql, query.count_sql, query.params,
                    request.args.get("page", 1, type=int), current_app.config["PER_PAGE"])
    return render_template("student/reports.html", page=page, current=current,
                           unread=report_service().unread_report_ids(g.user))


@bp.route("/reports/<int:report_id>")
@role_required("student")
def report_detail(report_id):
    service = report_service()
    # DESIGN PATTERN: Proxy - only returns the report if this student submitted or joined it.
    report = service.report_for(g.user, report_id)
    service.mark_read(g.user, report_id)
    return render_template("student/report_detail.html", report=report, timeline=service.timeline(report_id))


@bp.route("/reports/<int:report_id>/follow", methods=["POST"])
@role_required("student")
def follow(report_id):
    try:
        report_service().join_report(report_id, g.user)
    except RuleError as error:
        flash(str(error), "warning")
        return redirect(url_for("student.new_report"))
    flash(f"You joined {report_code(report_id)}. Its status updates now appear in your reports.", "success")
    return redirect(url_for("student.report_detail", report_id=report_id))


@bp.route("/reports/<int:report_id>/unfollow", methods=["POST"])
@role_required("student")
def unfollow(report_id):
    report_service().leave_report(report_id, g.user)
    flash(f"You stopped following {report_code(report_id)}.", "info")
    return redirect(url_for("student.reports"))


@bp.route("/profile", methods=["GET", "POST"])
@role_required("student")
def profile():
    db = get_db()
    errors = {}
    if request.method == "POST":
        action = request.form.get("action")
        if action == "details":
            name = clean(request.form.get("name"))
            academic_dept = clean(request.form.get("academic_dept"))
            if not 3 <= len(name) <= 80:
                errors["name"] = "Enter your full name."
            if len(academic_dept) > 60:
                errors["academic_dept"] = "Keep this under 60 characters."
            if not errors:
                db.execute("UPDATE users SET name = ?, academic_dept = ? WHERE user_id = ?",
                           (name, academic_dept or None, g.user.user_id))
                db.commit()
                flash("Profile saved.", "success")
                return redirect(url_for("student.profile"))
        elif action == "password":
            errors = change_password(db, request.form)
            if not errors:
                flash("Password changed.", "success")
                return redirect(url_for("student.profile"))
    return render_template("student/profile.html", errors=errors, form=request.form)


def change_password(db, form):
    """Shared by the student, department and admin profile pages."""
    errors = {}
    if not g.user.check_password(form.get("current", "")):
        errors["current"] = "Your current password is not correct."
    elif len(form.get("new", "")) < 8:
        errors["new"] = "Use at least 8 characters."
    elif form.get("new") != form.get("confirm"):
        errors["confirm"] = "The two passwords do not match."
    if not errors:
        db.execute("UPDATE users SET password_hash = ? WHERE user_id = ?",
                   (generate_password_hash(form["new"]), g.user.user_id))
        db.commit()
    return errors
