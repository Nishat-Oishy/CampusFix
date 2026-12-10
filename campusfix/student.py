"""Student panel: dashboard, submit report, previous reports, profile (FR-06 to FR-12).

Duplicate handling: before a report is saved, the student sees open reports
at the same building, floor and room. If it is the same problem, the student
joins that report instead of creating a new one, and receives its updates.
"""
from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db
from .security import role_required
from .services import (AFFECTED_SQL, RuleError, active_categories, clean, create_report, find_similar,
                       follow_report, known_buildings, paginate, report_code, report_timeline,
                       unfollow_report)

bp = Blueprint("student", __name__, url_prefix="/student")

# Reports a student tracks: the ones they submitted plus the ones they joined.
TRACKED = ("(r.student_user_id = :sid OR EXISTS (SELECT 1 FROM report_followers f"
           " WHERE f.report_id = r.report_id AND f.student_user_id = :sid))")
FILTERS = {"all": None, "waiting": "Waiting", "onwork": "On Work", "completed": "Completed"}


def tracked_report(report_id):
    """Load a report the current student submitted or joined, else 403/404."""
    db = get_db()
    report = db.execute(
        f"SELECT r.*, c.name AS category_name, d.name AS department_name, {AFFECTED_SQL} AS affected,"
        f" (r.student_user_id = :sid) AS is_owner FROM reports r"
        f" JOIN categories c ON c.category_id = r.category_id"
        f" JOIN departments d ON d.department_id = r.department_id WHERE r.report_id = :rid",
        {"sid": g.user["user_id"], "rid": report_id},
    ).fetchone()
    if report is None:
        abort(404)
    if not report["is_owner"]:
        joined = db.execute("SELECT 1 FROM report_followers WHERE report_id = ? AND student_user_id = ?",
                            (report_id, g.user["user_id"])).fetchone()
        if not joined:
            abort(403)
    return report


@bp.route("/")
@role_required("student")
def dashboard():
    db = get_db()
    params = {"sid": g.user["user_id"]}
    rows = db.execute(f"SELECT r.status, COUNT(*) AS n FROM reports r WHERE {TRACKED} GROUP BY r.status",
                      params).fetchall()
    counts = {"Waiting": 0, "On Work": 0, "Completed": 0}
    counts.update({row["status"]: row["n"] for row in rows})
    counts["total"] = sum(counts.values())
    recent = db.execute(
        f"SELECT r.*, c.name AS category_name, (r.student_user_id = :sid) AS is_owner"
        f" FROM reports r JOIN categories c ON c.category_id = r.category_id"
        f" WHERE {TRACKED} ORDER BY r.updated_at DESC LIMIT 5",
        params,
    ).fetchall()
    return render_template("student/dashboard.html", counts=counts, recent=recent,
                           categories=active_categories(db))


@bp.route("/reports/new", methods=["GET", "POST"])
@role_required("student")
def new_report():
    db = get_db()
    form = request.form
    errors, similar = {}, []

    if request.method == "POST":
        similar = find_similar(db, form.get("building"), form.get("floor"), form.get("room"),
                               g.user["user_id"])
        if similar and "1" not in form.getlist("confirm_new"):
            # Show existing reports at this location first. The student decides.
            flash("There are open reports at this location. If one is your problem, join it. "
                  "If not, submit yours as a new report.", "warning")
        else:
            report_id, errors = create_report(db, g.user, form)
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
    rows = find_similar(get_db(), request.args.get("building"), request.args.get("floor"),
                        request.args.get("room"), g.user["user_id"])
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
    db = get_db()
    current = request.args.get("status", "all")
    if current not in FILTERS:
        current = "all"
    where, params = TRACKED, {"sid": g.user["user_id"]}
    if FILTERS[current]:
        where += " AND r.status = :status"
        params["status"] = FILTERS[current]
    page = paginate(
        db,
        f"SELECT r.*, c.name AS category_name, (r.student_user_id = :sid) AS is_owner, {AFFECTED_SQL} AS affected"
        f" FROM reports r JOIN categories c ON c.category_id = r.category_id WHERE {where}"
        f" ORDER BY r.created_at DESC",
        f"SELECT COUNT(*) FROM reports r WHERE {where}",
        params, request.args.get("page", 1, type=int), current_app.config["PER_PAGE"],
    )
    return render_template("student/reports.html", page=page, current=current)


@bp.route("/reports/<int:report_id>")
@role_required("student")
def report_detail(report_id):
    report = tracked_report(report_id)
    return render_template("student/report_detail.html", report=report,
                           timeline=report_timeline(get_db(), report_id))


@bp.route("/reports/<int:report_id>/follow", methods=["POST"])
@role_required("student")
def follow(report_id):
    db = get_db()
    report = db.execute("SELECT * FROM reports WHERE report_id = ?", (report_id,)).fetchone()
    if report is None:
        abort(404)
    try:
        follow_report(db, report, g.user)
    except RuleError as error:
        flash(str(error), "warning")
        return redirect(url_for("student.new_report"))
    flash(f"You joined {report_code(report_id)}. Its status updates now appear in your reports.", "success")
    return redirect(url_for("student.report_detail", report_id=report_id))


@bp.route("/reports/<int:report_id>/unfollow", methods=["POST"])
@role_required("student")
def unfollow(report_id):
    unfollow_report(get_db(), report_id, g.user)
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
                           (name, academic_dept or None, g.user["user_id"]))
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
    """Shared by the student and department profile pages."""
    errors = {}
    if not check_password_hash(g.user["password_hash"], form.get("current", "")):
        errors["current"] = "Your current password is not correct."
    elif len(form.get("new", "")) < 8:
        errors["new"] = "Use at least 8 characters."
    elif form.get("new") != form.get("confirm"):
        errors["confirm"] = "The two passwords do not match."
    if not errors:
        db.execute("UPDATE users SET password_hash = ? WHERE user_id = ?",
                   (generate_password_hash(form["new"]), g.user["user_id"]))
        db.commit()
    return errors
