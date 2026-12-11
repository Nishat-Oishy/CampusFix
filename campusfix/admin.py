"""Admin panel: overview, all reports, department-wise reports, manage departments,
manage department accounts, reports and analysis, activity history (FR-19 to FR-25).

The admin monitors and manages the system. Reports are routed automatically,
so the admin does not assign them by hand.
"""
import re
import sqlite3

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from .db import get_db, now
from .security import role_required
from .services import (AFFECTED_SQL, STATUSES, clean, department_stats, paginate, parse_report_code,
                       report_timeline, status_counts)

bp = Blueprint("admin", __name__, url_prefix="/admin")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SORTS = {
    "newest": "r.created_at DESC",
    "oldest": "r.created_at ASC",
    "affected": "affected DESC, r.created_at ASC",
    "updated": "r.updated_at DESC",
}
REPORT_SELECT = (
    f"SELECT r.*, c.name AS category_name, d.name AS department_name, u.name AS student_name,"
    f" u.student_id AS student_code, {AFFECTED_SQL} AS affected FROM reports r"
    f" JOIN categories c ON c.category_id = r.category_id"
    f" JOIN departments d ON d.department_id = r.department_id"
    f" JOIN users u ON u.user_id = r.student_user_id"
)
REPORT_COUNT = ("SELECT COUNT(*) FROM reports r JOIN users u ON u.user_id = r.student_user_id")


def all_departments(active_only=False):
    sql = "SELECT * FROM departments" + (" WHERE is_active = 1" if active_only else "") + " ORDER BY department_id"
    return get_db().execute(sql).fetchall()


# ---------------------------------------------------------------- overview

@bp.route("/")
@role_required("admin")
def dashboard():
    db = get_db()
    recent = db.execute(f"{REPORT_SELECT} ORDER BY r.created_at DESC LIMIT 6").fetchall()
    shared = db.execute(
        f"{REPORT_SELECT} WHERE r.status IN ('Waiting', 'On Work') AND {AFFECTED_SQL} > 1"
        f" ORDER BY affected DESC, r.created_at LIMIT 5"
    ).fetchall()
    return render_template("admin/dashboard.html", counts=status_counts(db), stats=department_stats(db),
                           recent=recent, shared=shared)


@bp.route("/reports")
@role_required("admin")
def reports():
    db = get_db()
    args = request.args
    where, params = ["1 = 1"], []
    status = args.get("status", "")
    if status in STATUSES:
        where.append("r.status = ?")
        params.append(status)
    dept = args.get("department_id", type=int)
    if dept:
        where.append("r.department_id = ?")
        params.append(dept)
    category = args.get("category_id", type=int)
    if category:
        where.append("r.category_id = ?")
        params.append(category)
    query = args.get("q", "").strip()
    if query:
        report_id = parse_report_code(query) if re.fullmatch(r"(?i)\s*cf-?\d+\s*", query) else None
        if report_id:
            where.append("r.report_id = ?")
            params.append(report_id)
        else:
            where.append("(r.title LIKE ? OR r.building LIKE ? OR r.room LIKE ? OR u.name LIKE ? OR u.student_id LIKE ?)")
            params += [f"%{query}%"] * 5
    sort = args.get("sort", "newest")
    if sort not in SORTS:
        sort = "newest"
    where_sql = " AND ".join(where)
    page = paginate(db, f"{REPORT_SELECT} WHERE {where_sql} ORDER BY {SORTS[sort]}",
                    f"{REPORT_COUNT} WHERE {where_sql}", tuple(params),
                    args.get("page", 1, type=int), current_app.config["PER_PAGE"])
    categories = db.execute("SELECT * FROM categories ORDER BY category_id").fetchall()
    return render_template("admin/reports.html", page=page, departments=all_departments(),
                           categories=categories, status=status, dept=dept, category=category,
                           query=query, sort=sort)


@bp.route("/reports/<int:report_id>")
@role_required("admin")
def report_detail(report_id):
    db = get_db()
    report = db.execute(
        f"SELECT r.*, c.name AS category_name, d.name AS department_name, u.name AS student_name,"
        f" u.student_id AS student_code, u.email AS student_email, u.academic_dept,"
        f" {AFFECTED_SQL} AS affected FROM reports r"
        f" JOIN categories c ON c.category_id = r.category_id"
        f" JOIN departments d ON d.department_id = r.department_id"
        f" JOIN users u ON u.user_id = r.student_user_id WHERE r.report_id = ?",
        (report_id,),
    ).fetchone()
    if report is None:
        abort(404)
    followers = db.execute(
        "SELECT u.name, u.student_id, f.created_at FROM report_followers f"
        " JOIN users u ON u.user_id = f.student_user_id WHERE f.report_id = ? ORDER BY f.created_at",
        (report_id,),
    ).fetchall()
    return render_template("admin/report_detail.html", report=report, followers=followers,
                           timeline=report_timeline(db, report_id, show_student_names=True))


@bp.route("/department-reports")
@role_required("admin")
def department_reports():
    db = get_db()
    departments = all_departments()
    if not departments:
        abort(404)
    dept_id = request.args.get("department_id", type=int) or departments[0]["department_id"]
    department = next((d for d in departments if d["department_id"] == dept_id), None)
    if department is None:
        abort(404)
    status = request.args.get("status", "")
    where, params = "r.department_id = ?", [dept_id]
    if status in STATUSES:
        where += " AND r.status = ?"
        params.append(status)
    page = paginate(db, f"{REPORT_SELECT} WHERE {where} ORDER BY r.created_at DESC",
                    f"{REPORT_COUNT} WHERE {where}", tuple(params),
                    request.args.get("page", 1, type=int), current_app.config["PER_PAGE"])
    counts = status_counts(db, "r.department_id = ?", (dept_id,))
    return render_template("admin/department_reports.html", departments=departments, department=department,
                           page=page, counts=counts, status=status)


# ---------------------------------------------------------------- departments

@bp.route("/departments")
@role_required("admin")
def departments():
    db = get_db()
    rows = db.execute(
        "SELECT d.*,"
        " (SELECT GROUP_CONCAT(c.name, ', ') FROM categories c WHERE c.department_id = d.department_id) AS categories,"
        " (SELECT COUNT(*) FROM users u WHERE u.department_id = d.department_id AND u.role = 'department') AS accounts,"
        " (SELECT COUNT(*) FROM reports r WHERE r.department_id = d.department_id"
        "   AND r.status IN ('Waiting', 'On Work')) AS open_reports"
        " FROM departments d ORDER BY d.department_id"
    ).fetchall()
    categories = db.execute(
        "SELECT c.*, d.name AS department_name FROM categories c"
        " JOIN departments d ON d.department_id = c.department_id ORDER BY c.category_id"
    ).fetchall()
    return render_template("admin/departments.html", departments=rows, categories=categories,
                           active=all_departments(active_only=True), form={}, errors={})


def validate_department(form, current_id=None):
    name, description = clean(form.get("name")), clean(form.get("description"))
    errors = {}
    if not 3 <= len(name) <= 60:
        errors["name"] = "Enter a name of 3 to 60 characters."
    elif get_db().execute("SELECT 1 FROM departments WHERE name = ? AND department_id != ?",
                          (name, current_id or 0)).fetchone():
        errors["name"] = "A department with this name already exists."
    if len(description) > 200:
        errors["description"] = "Keep the description under 200 characters."
    return name, description, errors


@bp.route("/departments/new", methods=["POST"])
@role_required("admin")
def new_department():
    name, description, errors = validate_department(request.form)
    if errors:
        flash(next(iter(errors.values())), "danger")
        return redirect(url_for("admin.departments"))
    db = get_db()
    db.execute("INSERT INTO departments (name, description) VALUES (?, ?)", (name, description))
    db.commit()
    flash(f"{name} created. Link a category to it and create its account so it can receive reports.", "success")
    return redirect(url_for("admin.departments"))


@bp.route("/departments/<int:department_id>/edit", methods=["GET", "POST"])
@role_required("admin")
def edit_department(department_id):
    db = get_db()
    department = db.execute("SELECT * FROM departments WHERE department_id = ?", (department_id,)).fetchone()
    if department is None:
        abort(404)
    errors = {}
    if request.method == "POST":
        name, description, errors = validate_department(request.form, department_id)
        if not errors:
            db.execute("UPDATE departments SET name = ?, description = ? WHERE department_id = ?",
                       (name, description, department_id))
            db.commit()
            flash("Department saved.", "success")
            return redirect(url_for("admin.departments"))
    return render_template("admin/department_form.html", department=department, errors=errors,
                           form=request.form if request.method == "POST" else department)


@bp.route("/departments/<int:department_id>/toggle", methods=["POST"])
@role_required("admin")
def toggle_department(department_id):
    db = get_db()
    department = db.execute("SELECT * FROM departments WHERE department_id = ?", (department_id,)).fetchone()
    if department is None:
        abort(404)
    if department["is_active"]:
        linked = db.execute("SELECT COUNT(*) FROM categories WHERE department_id = ?", (department_id,)).fetchone()[0]
        open_reports = db.execute("SELECT COUNT(*) FROM reports WHERE department_id = ?"
                                  " AND status IN ('Waiting', 'On Work')", (department_id,)).fetchone()[0]
        if linked:
            flash(f"{department['name']} still handles a category. Link that category to another department first.",
                  "danger")
            return redirect(url_for("admin.departments"))
        if open_reports:
            flash(f"{department['name']} still has {open_reports} open report(s). They must be completed first.",
                  "danger")
            return redirect(url_for("admin.departments"))
    db.execute("UPDATE departments SET is_active = ? WHERE department_id = ?",
               (0 if department["is_active"] else 1, department_id))
    db.commit()
    state = "deactivated. Its accounts can no longer log in" if department["is_active"] else "activated"
    flash(f"{department['name']} {state}.", "success")
    return redirect(url_for("admin.departments"))


@bp.route("/routing", methods=["POST"])
@role_required("admin")
def routing():
    """Link each category to the department that receives its reports (FR-22)."""
    db = get_db()
    active_ids = {d["department_id"] for d in all_departments(active_only=True)}
    changed = 0
    for category in db.execute("SELECT * FROM categories").fetchall():
        new_dept = request.form.get(f"category_{category['category_id']}", type=int)
        if new_dept in active_ids and new_dept != category["department_id"]:
            db.execute("UPDATE categories SET department_id = ? WHERE category_id = ?",
                       (new_dept, category["category_id"]))
            changed += 1
    db.commit()
    flash("Routing saved. New reports follow the new links; existing reports stay with their department."
          if changed else "No routing changes to save.", "success" if changed else "info")
    return redirect(url_for("admin.departments"))


# ---------------------------------------------------------------- accounts

@bp.route("/accounts")
@role_required("admin")
def accounts():
    rows = get_db().execute(
        "SELECT u.*, d.name AS department_name, d.is_active AS department_active FROM users u"
        " JOIN departments d ON d.department_id = u.department_id"
        " WHERE u.role = 'department' ORDER BY d.department_id, u.name"
    ).fetchall()
    return render_template("admin/accounts.html", accounts=rows)


def save_account(form, account=None):
    """Validate and save a department account. Returns errors (empty when saved)."""
    db = get_db()
    name = clean(form.get("name"))
    email = clean(form.get("email")).lower()
    dept_id = form.get("department_id", type=int)
    password = form.get("password", "")
    errors = {}
    if not 3 <= len(name) <= 80:
        errors["name"] = "Enter the name of the responsible person or desk."
    if not EMAIL_RE.match(email):
        errors["email"] = "Enter a valid email address."
    elif db.execute("SELECT 1 FROM users WHERE email = ? AND user_id != ?",
                    (email, account["user_id"] if account else 0)).fetchone():
        errors["email"] = "Another account already uses this email."
    if dept_id not in {d["department_id"] for d in all_departments(active_only=True)}:
        errors["department_id"] = "Choose an active department."
    if account is None or password:
        if len(password) < 8:
            errors["password"] = "Use at least 8 characters."
        elif password != form.get("confirm", ""):
            errors["confirm"] = "The two passwords do not match."
    if errors:
        return errors
    try:
        if account is None:
            db.execute(
                "INSERT INTO users (name, email, password_hash, role, department_id, created_at)"
                " VALUES (?, ?, ?, 'department', ?, ?)",
                (name, email, generate_password_hash(password), dept_id, now()),
            )
        else:
            db.execute("UPDATE users SET name = ?, email = ?, department_id = ?, is_active = ? WHERE user_id = ?",
                       (name, email, dept_id, 1 if form.get("is_active") else 0, account["user_id"]))
            if password:
                db.execute("UPDATE users SET password_hash = ? WHERE user_id = ?",
                           (generate_password_hash(password), account["user_id"]))
        db.commit()
    except sqlite3.IntegrityError:
        return {"email": "Another account already uses this email."}
    return {}


@bp.route("/accounts/new", methods=["GET", "POST"])
@role_required("admin")
def new_account():
    errors = {}
    if request.method == "POST":
        errors = save_account(request.form)
        if not errors:
            flash("Department account created. Share the email and password with the department.", "success")
            return redirect(url_for("admin.accounts"))
    return render_template("admin/account_form.html", account=None, form=request.form, errors=errors,
                           departments=all_departments(active_only=True))


@bp.route("/accounts/<int:user_id>/edit", methods=["GET", "POST"])
@role_required("admin")
def edit_account(user_id):
    account = get_db().execute("SELECT * FROM users WHERE user_id = ? AND role = 'department'",
                               (user_id,)).fetchone()
    if account is None:
        abort(404)
    errors = {}
    if request.method == "POST":
        errors = save_account(request.form, account)
        if not errors:
            flash("Account saved.", "success")
            return redirect(url_for("admin.accounts"))
    return render_template("admin/account_form.html", account=account, errors=errors,
                           form=request.form if request.method == "POST" else account,
                           departments=all_departments(active_only=True))


# ---------------------------------------------------------------- analysis and history

@bp.route("/analysis")
@role_required("admin")
def analysis():
    db = get_db()
    longest = db.execute(
        f"{REPORT_SELECT} WHERE r.status IN ('Waiting', 'On Work') ORDER BY r.created_at LIMIT 8"
    ).fetchall()
    by_category = db.execute(
        "SELECT c.name, COUNT(r.report_id) AS total, COALESCE(SUM(r.status = 'Completed'), 0) AS completed"
        " FROM categories c LEFT JOIN reports r ON r.category_id = c.category_id"
        " GROUP BY c.category_id ORDER BY c.category_id"
    ).fetchall()
    hotspots = db.execute(
        "SELECT building, floor, room, COUNT(*) AS total FROM reports"
        " GROUP BY building, floor, room HAVING COUNT(*) > 0 ORDER BY total DESC, MAX(created_at) DESC LIMIT 5"
    ).fetchall()
    joined = db.execute("SELECT COUNT(*) FROM report_followers").fetchone()[0]
    return render_template("admin/analysis.html", stats=department_stats(db), longest=longest,
                           by_category=by_category, hotspots=hotspots, joined=joined,
                           counts=status_counts(db))


@bp.route("/activity")
@role_required("admin")
def activity():
    db = get_db()
    dept = request.args.get("department_id", type=int)
    where, params = "1 = 1", ()
    if dept:
        where, params = "r.department_id = ?", (dept,)
    page = paginate(
        db,
        "SELECT w.*, r.title, d.name AS department_name, u.name AS user_name, u.role AS user_role"
        " FROM work_updates w JOIN reports r ON r.report_id = w.report_id"
        " JOIN departments d ON d.department_id = r.department_id JOIN users u ON u.user_id = w.updated_by"
        f" WHERE {where} ORDER BY w.created_at DESC, w.update_id DESC",
        f"SELECT COUNT(*) FROM work_updates w JOIN reports r ON r.report_id = w.report_id WHERE {where}",
        params, request.args.get("page", 1, type=int), 20,
    )
    return render_template("admin/activity.html", page=page, departments=all_departments(), dept=dept)
