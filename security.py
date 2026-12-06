"""Login sessions, role-based access control and form protection.

* load_user()      finds the logged-in user for every request (FR-02).
* role_required()  blocks pages that do not belong to the user's role (FR-04, NFR-03).
* CSRF tokens      stop other websites from submitting forms in the user's name.
"""
import secrets
from functools import wraps

from flask import abort, flash, g, redirect, request, session, url_for

from .db import get_db

HOME_PAGE = {
    "student": "student.dashboard",
    "department": "department.dashboard",
    "admin": "admin.dashboard",
}


def load_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = get_db().execute(
        "SELECT u.*, d.name AS department_name, d.is_active AS department_active"
        " FROM users u LEFT JOIN departments d ON d.department_id = u.department_id"
        " WHERE u.user_id = ?",
        (user_id,),
    ).fetchone()
    if user is None or not can_log_in(user):
        session.clear()  # account removed or deactivated while logged in
        return
    g.user = user


def can_log_in(user):
    if not user["is_active"]:
        return False
    if user["role"] == "department" and not user["department_active"]:
        return False
    return True


def role_required(role):
    """Decorator: only users with this role may open the page."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash("Log in to continue.", "info")
                return redirect(url_for("auth.login", next=request.path))
            if g.user["role"] != role:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def home_url():
    if g.get("user") is None:
        return url_for("auth.login")
    return url_for(HOME_PAGE[g.user["role"]])


# ---------------------------------------------------------------- CSRF

def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


def check_csrf():
    if request.method != "POST":
        return
    sent = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")
    if not sent or not expected or not secrets.compare_digest(sent, expected):
        abort(400, description="Your session expired. Go back, refresh the page and try again.")


def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


def init_app(app):
    app.before_request(load_user)
    app.before_request(check_csrf)
    app.after_request(add_security_headers)
    app.jinja_env.globals["csrf_token"] = csrf_token
