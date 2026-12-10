"""Admin panel: overview, all reports, department-wise reports, manage departments,
manage department accounts, reports and analysis, activity history (FR-19 to FR-25),
and the admin's own profile.

The admin monitors and manages the system. Reports are routed automatically,
so the admin does not assign them by hand.

Design patterns used here (search for "DESIGN PATTERN:"):
Builder + Strategy (report lists and "Sort by"), Proxy (report_detail),
Facade + Observer (send_reminder).
"""
import sqlite3

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from .db import get_db, now
from .patterns.builder import ReportQueryBuilder
from .patterns.facade import report_service
from .patterns.strategy import SORT_STRATEGIES, NewestFirst, sort_strategy
from .security import role_required
from .services import (AFFECTED_SQL, OVERDUE_HOURS, OVERDUE_SQL, RuleError, clean, department_stats, email_error,
                       paginate, report_code, status_counts)
from .student import change_password

bp = Blueprint("admin", __name__, url_prefix="/admin")

REPORT_COLUMNS = (f"r.*, c.name AS category_name, d.name AS department_name, u.name AS student_name,"
                  f" u.student_id AS student_code, {AFFECTED_SQL} AS affected")
REPORT_FROM = (" FROM reports r JOIN categories c ON c.category_id = r.category_id"
               " JOIN departments d ON d.department_id = r.department_id"
               " JOIN users u ON u.user_id = r.student_user_id")
REPORT_SELECT = f"SELECT {REPORT_COLUMNS}{REPORT_FROM}"
# Same, plus the time of the last reminder the admin sent about each report.
REMINDER_SELECT = (f"SELECT {REPORT_COLUMNS}, (SELECT MAX(m.created_at) FROM reminders m"
                   f" WHERE m.report_id = r.report_id) AS last_reminder{REPORT_FROM}")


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
    overdue = db.execute(
        f"{REMINDER_SELECT} WHERE {OVERDUE_SQL} ORDER BY r.updated_at LIMIT 8"
    ).fetchall()
    return render_template("admin/dashboard.html", counts=status_counts(db), stats=department_stats(db),
                           recent=recent, shared=shared, overdue=overdue, overdue_hours=OVERDUE_HOURS)


@bp.route("/reports/<int:report_id>/remind", methods=["POST"])
@role_required("admin")
def remind(report_id):
    """Send a reminder to the department that handles this report."""
    service = report_service()
    report = service.report_for(g.user, report_id)
    try:
        # DESIGN PATTERN: Facade - one call saves the reminder and notifies the department.
        service.send_reminder(g.user, report, request.form.get("message"))
        flash(f"Reminder about {report_code(report_id)} sent to the {report['department_name']}.", "success")
    except RuleError as error:
        flash(str(error), "warning")
    back = request.form.get("next", "")
    if not back.startswith("/admin/") or back.startswith("//"):
        back = url_for("admin.report_detail", report_id=report_id)
    return redirect(back)


@bp.route("/reports")
@role_required("admin")
def reports():
    db = get_db()
    args = request.args
    status = args.get("status", "")
    dept = args.get("department_id", type=int)
    query_text = args.get("q", "").strip()
    # DESIGN PATTERN: Strategy - the "Sort by" box chooses the ordering strategy at run time.
    strategy = sort_strategy(args.get("sort"))
    # DESIGN PATTERN: Builder - every filter the admin sets adds one step.
    query = (ReportQueryBuilder()
             .with_student_identity()
             .with_status(status)
             .in_department(dept)
             .matching(query_text, include_student=True)
             .sorted_by(strategy)
             .build())
    page = paginate(db, query.select_sql, query.count_sql, query.params,
                    args.get("page", 1, type=int), current_app.config["PER_PAGE"])
    return render_template("admin/reports.html", page=page, departments=all_departments(),
                           status=status, dept=dept, query=query_text, sort=strategy.key, strategies=SORT_STRATEGIES.values())


@bp.route("/reports/<int:report_id>")
@role_required("admin")
def report_detail(report_id):
    service = report_service()
    # DESIGN PATTERN: Proxy - the admin passes every check and receives the full report.
    report = service.report_for(g.user, report_id)
    followers = get_db().execute(
        "SELECT u.name, u.student_id, f.created_at FROM report_followers f"
        " JOIN users u ON u.user_id = f.student_user_id WHERE f.report_id = ? ORDER BY f.created_at",
        (report_id,),
    ).fetchall()
    return render_template("admin/report_detail.html", report=report, followers=followers,
                           timeline=service.timeline(report_id, show_student_names=True),
                           reminders=service.reminders_for(report_id))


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
    # DESIGN PATTERN: Builder + Strategy (newest first).
    query = (ReportQueryBuilder()
             .with_student_identity()
             .in_department(dept_id)
             .with_status(status)
             .sorted_by(NewestFirst())
             .build())
    page = paginate(db, query.select_sql, query.count_sql, query.params,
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
        " (SELECT GROUP_CONCAT(u.email, ', ') FROM users u WHERE u.department_id = d.department_id"
        "   AND u.role = 'department') AS accounts,"
        " (SELECT COUNT(*) FROM reports r WHERE r.department_id = d.department_id"
        "   AND r.status IN ('Waiting', 'On Work')) AS open_reports"
        " FROM departments d ORDER BY d.department_id"
    ).fetchall()
    # Ask for confirmation only when a department can really be deleted; otherwise the message explains why not.
    deletable = {d["department_id"] for d in rows if department_delete_problem(db, d["department_id"]) is None}
    categories = db.execute(
        "SELECT c.*, d.name AS department_name FROM categories c"
        " JOIN departments d ON d.department_id = c.department_id ORDER BY c.category_id"
    ).fetchall()
    return render_template("admin/departments.html", departments=rows, categories=categories,
                           active=all_departments(active_only=True), deletable=deletable)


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


@bp.route("/departments/new", methods=["GET", "POST"])
@role_required("admin")
def new_department():
    """One form: the department, the category whose reports it receives, and its login account."""
    db = get_db()
    form = request.form
    errors = {}
    if request.method == "POST":
        name, description, errors = validate_department(form)
        receives = form.get("receives", "new")
        category_name, examples = clean(form.get("category_name")), clean(form.get("category_examples"))
        category_id = form.get("category_id", type=int)
        if receives == "new":
            if not 3 <= len(category_name) <= 40:
                errors["category_name"] = "Enter a category name of 3 to 40 characters, for example Electrical."
            elif db.execute("SELECT 1 FROM categories WHERE name = ? COLLATE NOCASE", (category_name,)).fetchone():
                errors["category_name"] = "This category already exists. Choose it under \"An existing category\"."
            if len(examples) > 120:
                errors["category_examples"] = "Keep this under 120 characters."
        elif receives == "existing":
            if not db.execute("SELECT 1 FROM categories WHERE category_id = ?", (category_id,)).fetchone():
                errors["category_id"] = "Choose a category."
        else:
            receives = "none"
        account = {"name": clean(form.get("account_name")), "email": clean(form.get("account_email")).lower(),
                   "password": form.get("account_password", ""), "confirm": form.get("account_confirm", "")}
        errors.update({f"account_{key}": text for key, text in check_account_fields(**account).items()})

        if not errors:
            try:
                dept_id = db.execute("INSERT INTO departments (name, description) VALUES (?, ?)",
                                     (name, description)).lastrowid
                if receives == "new":
                    db.execute("INSERT INTO categories (name, examples, department_id) VALUES (?, ?, ?)",
                               (category_name, examples, dept_id))
                    routed = f"Students can now choose the category \"{category_name}\"."
                elif receives == "existing":
                    db.execute("UPDATE categories SET department_id = ? WHERE category_id = ?", (dept_id, category_id))
                    moved = db.execute("SELECT name FROM categories WHERE category_id = ?", (category_id,)).fetchone()
                    routed = f"New \"{moved['name']}\" reports now go to it."
                else:
                    routed = "It receives no reports until you link a category to it under Category routing."
                db.execute(
                    "INSERT INTO users (name, email, password_hash, role, department_id, created_at)"
                    " VALUES (?, ?, ?, 'department', ?, ?)",
                    (account["name"], account["email"], generate_password_hash(account["password"]), dept_id, now()),
                )
                db.commit()
            except sqlite3.IntegrityError:
                db.rollback()
                errors["name"] = "A department, category or account with these details already exists."
            else:
                flash(f"{name} created. {routed} It logs in with {account['email']}.", "success")
                return redirect(url_for("admin.departments"))

    categories = db.execute(
        "SELECT c.*, d.name AS department_name FROM categories c"
        " JOIN departments d ON d.department_id = c.department_id ORDER BY c.category_id").fetchall()
    return render_template("admin/department_new.html", form=form, errors=errors, categories=categories)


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


def department_delete_problem(db, department_id):
    """Why this department cannot be deleted, or None. Reports, categories and work history must stay correct."""
    if db.execute("SELECT 1 FROM categories WHERE department_id = ?", (department_id,)).fetchone():
        return "still receives a category. Move that category to another department under Category routing first."
    if db.execute("SELECT 1 FROM reports WHERE department_id = ?", (department_id,)).fetchone():
        return "has received reports, which must keep their department in the history. Deactivate it instead."
    if db.execute("SELECT 1 FROM work_updates w JOIN users u ON u.user_id = w.updated_by"
                  " WHERE u.department_id = ?", (department_id,)).fetchone():
        return "has an account with work in the history. Deactivate it instead."
    return None


@bp.route("/departments/<int:department_id>/delete", methods=["POST"])
@role_required("admin")
def delete_department(department_id):
    db = get_db()
    department = db.execute("SELECT * FROM departments WHERE department_id = ?", (department_id,)).fetchone()
    if department is None:
        abort(404)
    problem = department_delete_problem(db, department_id)
    if problem:
        flash(f"{department['name']} cannot be deleted: it {problem}", "danger")
        return redirect(url_for("admin.departments"))
    accounts = "SELECT user_id FROM users WHERE department_id = ?"
    db.execute(f"DELETE FROM notifications WHERE user_id IN ({accounts})", (department_id,))
    db.execute("DELETE FROM reminders WHERE department_id = ?", (department_id,))
    db.execute("DELETE FROM users WHERE department_id = ?", (department_id,))
    db.execute("DELETE FROM departments WHERE department_id = ?", (department_id,))
    db.commit()
    flash(f"{department['name']} and its login accounts were deleted.", "success")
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


def check_account_fields(name, email, password, confirm, user_id=None):
    """Checks shared by "New department" and "Department accounts". Returns errors by field."""
    errors = {}
    if not 3 <= len(name) <= 80:
        errors["name"] = "Enter the name of the responsible person or desk."
    if email_error(email):
        errors["email"] = email_error(email)
    elif get_db().execute("SELECT 1 FROM users WHERE email = ? AND user_id != ?", (email, user_id or 0)).fetchone():
        errors["email"] = "Another account already uses this email."
    if user_id is None or password:  # editing an account: an empty password keeps the old one
        if len(password) < 8:
            errors["password"] = "Use at least 8 characters."
        elif password != confirm:
            errors["confirm"] = "The two passwords do not match."
    return errors


def save_account(form, account=None):
    """Validate and save a department account. Returns errors (empty when saved)."""
    db = get_db()
    name = clean(form.get("name"))
    email = clean(form.get("email")).lower()
    dept_id = form.get("department_id", type=int)
    password = form.get("password", "")
    errors = check_account_fields(name, email, password, form.get("confirm", ""),
                                  account["user_id"] if account else None)
    if dept_id not in {d["department_id"] for d in all_departments(active_only=True)}:
        errors["department_id"] = "Choose an active department."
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
    # "Add account" links on other pages pass ?department_id= so the department is already chosen.
    form = request.form if request.method == "POST" else {"department_id": request.args.get("department_id", type=int)}
    return render_template("admin/account_form.html", account=None, form=form, errors=errors,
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
                           can_delete=not account_has_history(get_db(), user_id),
                           form=request.form if request.method == "POST" else account,
                           departments=all_departments(active_only=True))


def account_has_history(db, user_id):
    return db.execute("SELECT 1 FROM work_updates WHERE updated_by = ?", (user_id,)).fetchone() is not None


@bp.route("/accounts/<int:user_id>/delete", methods=["POST"])
@role_required("admin")
def delete_account(user_id):
    db = get_db()
    account = db.execute("SELECT * FROM users WHERE user_id = ? AND role = 'department'", (user_id,)).fetchone()
    if account is None:
        abort(404)
    if account_has_history(db, user_id):
        flash(f"{account['name']} cannot be deleted because its work is in the history."
              " Switch off \"Account can log in\" instead.", "danger")
        return redirect(url_for("admin.edit_account", user_id=user_id))
    db.execute("DELETE FROM notifications WHERE user_id = ?", (user_id,))
    db.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
    db.commit()
    flash(f"{account['name']} ({account['email']}) was deleted.", "success")
    return redirect(url_for("admin.accounts"))


# ---------------------------------------------------------------- profile

@bp.route("/profile", methods=["GET", "POST"])
@role_required("admin")
def profile():
    errors = {}
    if request.method == "POST":
        errors = change_password(get_db(), request.form)
        if not errors:
            flash("Password changed.", "success")
            return redirect(url_for("admin.profile"))
    return render_template("admin/profile.html", errors=errors)


# ---------------------------------------------------------------- analysis and history

@bp.route("/analysis")
@role_required("admin")
def analysis():
    db = get_db()
    longest = db.execute(
        f"{REMINDER_SELECT} WHERE r.status IN ('Waiting', 'On Work') ORDER BY r.created_at LIMIT 8"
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
    return render_template("admin/analysis.html", stats=department_stats(db), longest=longest,
                           by_category=by_category, hotspots=hotspots,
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
