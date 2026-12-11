"""Login, student registration and logout (FR-01 to FR-05)."""
import re
import sqlite3

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db, now
from .security import HOME_PAGE, can_log_in, home_url
from .services import clean

bp = Blueprint("auth", __name__)

ROLES = {"student": "Student", "department": "Department", "admin": "Admin"}
PANEL_PREFIX = {"student": "/student", "department": "/department", "admin": "/admin"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
STUDENT_ID_RE = re.compile(r"^[A-Za-z0-9-]{5,20}$")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(home_url())

    role = request.values.get("role", "student")
    if role not in ROLES:
        role = "student"
    email = ""
    error = None

    if request.method == "POST":
        email = clean(request.form.get("email")).lower()
        password = request.form.get("password", "")
        user = get_db().execute(
            "SELECT u.*, d.is_active AS department_active FROM users u"
            " LEFT JOIN departments d ON d.department_id = u.department_id WHERE u.email = ?",
            (email,),
        ).fetchone()

        # The backend checks the account's own role, not only the tab the user picked (FR-02).
        if user is None or not check_password_hash(user["password_hash"], password) or user["role"] != role:
            error = f"The email, password or login type is not correct. Check that you chose the {ROLES[role]} tab."
        elif not can_log_in(user):
            error = "This account is deactivated. Contact the CampusFix admin."
        else:
            session.clear()
            session["user_id"] = user["user_id"]
            flash(f"Welcome, {user['name']}.", "success")
            next_page = request.args.get("next", "")
            if next_page.startswith(PANEL_PREFIX[role]) and not next_page.startswith("//"):
                return redirect(next_page)
            return redirect(url_for(HOME_PAGE[role]))

    return render_template("auth/login.html", role=role, roles=ROLES, email=email, error=error)


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(home_url())

    form = request.form
    errors = {}
    if request.method == "POST":
        name = clean(form.get("name"))
        student_id = clean(form.get("student_id"))
        email = clean(form.get("email")).lower()
        academic_dept = clean(form.get("academic_dept"))
        password = form.get("password", "")
        confirm = form.get("confirm", "")

        if not 3 <= len(name) <= 80:
            errors["name"] = "Enter your full name."
        if not STUDENT_ID_RE.match(student_id):
            errors["student_id"] = "Enter your student ID (5 to 20 letters or digits)."
        if not EMAIL_RE.match(email) or len(email) > 120:
            errors["email"] = "Enter a valid email address."
        if len(academic_dept) > 60:
            errors["academic_dept"] = "Keep this under 60 characters."
        if len(password) < 8:
            errors["password"] = "Use at least 8 characters."
        elif password != confirm:
            errors["confirm"] = "The two passwords do not match."

        if not errors:
            db = get_db()
            if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
                errors["email"] = "An account with this email already exists. Log in instead."
            elif db.execute("SELECT 1 FROM users WHERE student_id = ?", (student_id,)).fetchone():
                errors["student_id"] = "This student ID is already registered."
            else:
                try:
                    db.execute(
                        "INSERT INTO users (name, email, password_hash, role, student_id, academic_dept, created_at)"
                        " VALUES (?, ?, ?, 'student', ?, ?, ?)",
                        (name, email, generate_password_hash(password), student_id, academic_dept or None, now()),
                    )
                    db.commit()
                except sqlite3.IntegrityError:
                    errors["email"] = "This email or student ID is already registered."
                else:
                    flash("Your account is ready. Log in to submit your first report.", "success")
                    return redirect(url_for("auth.login", role="student"))

    return render_template("auth/register.html", form=form, errors=errors)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have logged out.", "info")
    return redirect(url_for("auth.login"))
