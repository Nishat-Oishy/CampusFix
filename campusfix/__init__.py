"""CampusFix: university campus issue reporting and department-based
maintenance management system (CSE327 project).

create_app() builds the Flask application. run.py calls it.
"""
import os
import secrets
from datetime import datetime

from flask import Flask, g, redirect, render_template, request, url_for

from . import db, security, services


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)

    app.config.from_mapping(
        DATABASE=os.path.join(app.instance_path, "campusfix.sqlite3"),
        SECRET_KEY=os.environ.get("CAMPUSFIX_SECRET_KEY") or _secret_key_file(app.instance_path),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PER_PAGE=12,
    )
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    security.init_app(app)

    from . import admin, auth, department, student
    app.register_blueprint(auth.bp)
    app.register_blueprint(student.bp)
    app.register_blueprint(department.bp)
    app.register_blueprint(admin.bp)

    _register_template_helpers(app)
    _register_error_pages(app)

    @app.route("/")
    def index():
        return redirect(security.home_url())

    with app.app_context():
        db.ensure_database()

    return app


def _secret_key_file(instance_path):
    """Keep one random secret key per computer so logins survive a restart."""
    path = os.path.join(instance_path, "secret_key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


def _parse(stamp):
    return datetime.strptime(stamp, db.TIME_FORMAT)


def _register_template_helpers(app):
    @app.template_filter("code")
    def code_filter(report_id):
        return services.report_code(report_id)

    @app.template_filter("when")
    def when_filter(stamp):
        if not stamp:
            return ""
        moment = _parse(stamp)
        return f"{moment.day} {moment:%b %Y}, {moment:%I:%M %p}".replace(" 0", " ")

    @app.template_filter("ago")
    def ago_filter(stamp):
        if not stamp:
            return "never"
        seconds = (datetime.now() - _parse(stamp)).total_seconds()
        if seconds < 60:
            return "just now"
        for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
            if seconds >= size:
                n = int(seconds // size)
                return f"{n} {unit}{'s' if n != 1 else ''} ago"
        return "just now"

    @app.template_filter("duration")
    def duration_filter(hours):
        if hours is None:
            return "No completed reports yet"
        if hours < 1:
            return "Under an hour"
        if hours < 48:
            return f"{hours:.0f} hours"
        return f"{hours / 24:.1f} days"

    @app.template_filter("floor")
    def floor_filter(floor):
        return services.floor_label(floor)

    @app.template_filter("location")
    def location_filter(row):
        return services.location_label(row)

    @app.template_filter("status_class")
    def status_class_filter(status):
        return {"Waiting": "waiting", "On Work": "onwork", "Completed": "done"}.get(status, "waiting")

    @app.template_filter("category_class")
    def category_class_filter(name):
        return {"IT Support": "it", "Maintenance": "maint", "Cleaning": "clean"}.get(name, "other")

    @app.template_filter("percent")
    def percent_filter(part, whole):
        return 0 if not whole else round(100 * (part or 0) / whole)

    def page_url(number):
        """Link to another page of the current list, keeping its filters."""
        args = request.args.to_dict()
        args["page"] = number
        return url_for(request.endpoint, **(request.view_args or {}), **args)

    app.jinja_env.globals.update(STATUSES=services.STATUSES, FLOORS=services.FLOORS, page_url=page_url)

    @app.context_processor
    def sidebar_counts():
        """Numbers beside menu items: open tasks and unread admin reminders for departments,
        unread updates for students."""
        user = g.get("user")
        if user is None:
            return {}
        from .patterns.facade import report_service
        if user.role == "department":
            return {"nav_counts": services.status_counts(db.get_db(), "r.department_id = ?", (user.department_id,)),
                    "nav_unread": report_service().unread_count(user)}
        if user.role == "student":
            return {"nav_unread": report_service().unread_count(user)}
        return {}


def _register_error_pages(app):
    @app.errorhandler(400)
    def bad_request(error):
        return render_template("errors/error.html", code=400, title="Request could not be completed",
                               message=error.description), 400

    @app.errorhandler(403)
    def forbidden(error):
        return render_template("errors/error.html", code=403, title="This page is not part of your panel",
                               message="Your account does not have access to this page."), 403

    @app.errorhandler(404)
    def not_found(error):
        return render_template("errors/error.html", code=404, title="Page not found",
                               message="Check the address, or go back to your dashboard."), 404
