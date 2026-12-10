"""Database connection, creation and starting data.

CampusFix uses SQLite through Python's built-in sqlite3 module, so no extra
database software is needed. The database file lives in the "instance" folder.
"""
import os
import sqlite3
from datetime import datetime, timedelta

import click
from flask import current_app, g
from werkzeug.security import generate_password_hash

TIME_FORMAT = "%Y-%m-%d %H:%M:%S"

# Accounts created the first time the app starts. Change these passwords
# (or set the environment variables) before showing the site to anyone else.
ADMIN_EMAIL = "admin@northsouth.edu"
ADMIN_PASSWORD = os.environ.get("CAMPUSFIX_ADMIN_PASSWORD", "Admin@1234")
DEPARTMENT_PASSWORD = os.environ.get("CAMPUSFIX_DEPARTMENT_PASSWORD", "Dept@1234")
DEMO_STUDENT_PASSWORD = "Student@1234"

# Proposal Section 1.2: three categories, each linked to exactly one department.
DEPARTMENTS = [
    ("IT Department", "Handles Wi-Fi, computers, projectors, network and other technical problems.",
     "it@northsouth.edu", "IT Support",
     "Wi-Fi, computers, projectors, network and other technical problems"),
    ("Maintenance Department", "Handles furniture, AC, electricity, plumbing, lighting, elevators and supplies.",
     "maintenance@northsouth.edu", "Maintenance",
     "Furniture, AC, electricity, plumbing, lighting, elevators, supplies"),
    ("Cleaning Department", "Handles classrooms, washrooms and garbage.",
     "cleaning@northsouth.edu", "Cleaning",
     "Classrooms, washrooms, garbage"),
]


def now(offset=None):
    """Current local time as text, optionally moved back by a timedelta."""
    moment = datetime.now() - (offset or timedelta())
    return moment.strftime(TIME_FORMAT)


def get_db():
    """Open one connection per request and reuse it."""
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def create_schema(db):
    with current_app.open_resource("schema.sql") as f:
        db.executescript(f.read().decode("utf8"))


def seed_core(db):
    """Departments, categories, the admin and one account per department."""
    created = now()
    db.execute(
        "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?, ?, ?, 'admin', ?)",
        ("Central Admin", ADMIN_EMAIL, generate_password_hash(ADMIN_PASSWORD), created),
    )
    for dept_name, dept_desc, email, category, examples in DEPARTMENTS:
        cur = db.execute(
            "INSERT INTO departments (name, description) VALUES (?, ?)", (dept_name, dept_desc)
        )
        dept_id = cur.lastrowid
        db.execute(
            "INSERT INTO categories (name, examples, department_id) VALUES (?, ?, ?)",
            (category, examples, dept_id),
        )
        db.execute(
            "INSERT INTO users (name, email, password_hash, role, department_id, created_at)"
            " VALUES (?, ?, ?, 'department', ?, ?)",
            (f"{dept_name} Desk", email, generate_password_hash(DEPARTMENT_PASSWORD), dept_id, created),
        )
    db.commit()


def seed_demo(db):
    """Two students and a few reports in different states, for presentations."""
    def user_id(email):
        return db.execute("SELECT user_id FROM users WHERE email = ?", (email,)).fetchone()[0]

    def category(name):
        return db.execute("SELECT category_id, department_id FROM categories WHERE name = ?", (name,)).fetchone()

    students = [
        ("Demo Student", "student@northsouth.edu", "2321000001", "CSE"),
        ("Second Student", "student2@northsouth.edu", "2321000002", "EEE"),
    ]
    for name, email, sid, dept in students:
        db.execute(
            "INSERT INTO users (name, email, password_hash, role, student_id, academic_dept, created_at)"
            " VALUES (?, ?, ?, 'student', ?, ?, ?)",
            (name, email, generate_password_hash(DEMO_STUDENT_PASSWORD), sid, dept, now()),
        )
    s1, s2 = user_id("student@northsouth.edu"), user_id("student2@northsouth.edu")
    desks = {
        "IT Support": user_id("it@northsouth.edu"),
        "Maintenance": user_id("maintenance@northsouth.edu"),
        "Cleaning": user_id("cleaning@northsouth.edu"),
    }

    # (student, category, title, building, floor, room, description, age, steps)
    # steps: list of (status, note, hours_after_submission)
    samples = [
        (s1, "IT Support", "Projector does not turn on", "NAC", "5", "501",
         "The projector in room 501 shows no light when switched on. The remote also does not respond.",
         timedelta(days=2, hours=3),
         [("On Work", "Technician checking the power cable and lamp.", 5)]),
        (s1, "Maintenance", "AC is leaking water", "SAC", "3", "312",
         "Water is dripping from the AC unit onto the front desks.",
         timedelta(days=3, hours=6), []),
        (s2, "Cleaning", "Washroom needs cleaning", "Library", "Ground", "East washroom",
         "The east washroom on the ground floor has not been cleaned today and the bin is full.",
         timedelta(days=4), [("On Work", "", 2),
                             ("Completed", "Washroom cleaned and bins emptied.", 4)]),
        (s2, "IT Support", "Wi-Fi keeps disconnecting", "Library", "2", "Reading room",
         "The NSU Wi-Fi drops every few minutes in the reading room.",
         timedelta(hours=7), []),
        (s1, "Maintenance", "Broken chair in classroom", "NAC", "4", "410",
         "One chair in the second row has a broken leg and is unsafe to sit on.",
         timedelta(days=6), [("On Work", "Carpenter assigned.", 20),
                             ("Completed", "Chair leg replaced.", 30)]),
    ]
    for student, cat_name, title, building, floor, room, desc, age, steps in samples:
        cat = category(cat_name)
        created = datetime.now() - age
        stamp = created.strftime(TIME_FORMAT)
        cur = db.execute(
            "INSERT INTO reports (student_user_id, category_id, department_id, title, building, floor, room,"
            " description, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Waiting', ?, ?)",
            (student, cat["category_id"], cat["department_id"], title, building, floor, room, desc, stamp, stamp),
        )
        report_id = cur.lastrowid
        db.execute(
            "INSERT INTO work_updates (report_id, updated_by, old_status, new_status, note, created_at)"
            " VALUES (?, ?, NULL, 'Waiting', 'Report submitted.', ?)",
            (report_id, student, stamp),
        )
        status = "Waiting"
        for new_status, note, hours in steps:
            when = (created + timedelta(hours=hours)).strftime(TIME_FORMAT)
            db.execute(
                "INSERT INTO work_updates (report_id, updated_by, old_status, new_status, note, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (report_id, desks[cat_name], status, new_status, note, when),
            )
            db.execute("UPDATE reports SET status = ?, updated_at = ? WHERE report_id = ?",
                       (new_status, when, report_id))
            status = new_status
        if steps:
            # What the StudentNotifier observer would have created for the last change.
            message = f'CF-{report_id:05d} "{title}" is now {status}.'
            db.execute("INSERT INTO notifications (user_id, report_id, message, created_at) VALUES (?, ?, ?, ?)",
                       (student, report_id, message, when))
        if title == "AC is leaking water":
            # The second student had the same problem and joined this report.
            db.execute(
                "INSERT INTO report_followers (report_id, student_user_id, created_at) VALUES (?, ?, ?)",
                (report_id, s2, now(timedelta(days=2))),
            )
    db.commit()


# Tables added after the first version. Older databases get them on the next start.
UPGRADE_SQL = """
CREATE TABLE IF NOT EXISTS notifications (
    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users (user_id),
    report_id       INTEGER NOT NULL REFERENCES reports (report_id) ON DELETE CASCADE,
    message         TEXT    NOT NULL,
    is_read         INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications (user_id, is_read);
CREATE TABLE IF NOT EXISTS reminders (
    reminder_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id     INTEGER NOT NULL REFERENCES reports (report_id) ON DELETE CASCADE,
    department_id INTEGER NOT NULL REFERENCES departments (department_id),
    sent_by       INTEGER NOT NULL REFERENCES users (user_id),
    message       TEXT    NOT NULL,
    created_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reminders_report ON reminders (report_id);
"""


def ensure_database():
    """Create the database with its starting data if it does not exist yet."""
    if not os.path.exists(current_app.config["DATABASE"]):
        db = get_db()
        create_schema(db)
        seed_core(db)
    else:
        get_db().executescript(UPGRADE_SQL)


def reset_database(demo=False):
    """Delete everything and start again (used by init_db.py)."""
    close_db()
    path = current_app.config["DATABASE"]
    if os.path.exists(path):
        os.remove(path)
    db = get_db()
    create_schema(db)
    seed_core(db)
    if demo:
        seed_demo(db)


@click.command("init-db")
@click.option("--demo", is_flag=True, help="Also add demo students and sample reports.")
def init_db_command(demo):
    """flask --app run init-db [--demo]"""
    reset_database(demo)
    click.echo("Database created.")


def init_app(app):
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
