-- CampusFix database schema (SQLite)
-- Tables follow the ER diagram in the proposal (Section 6):
-- DEPARTMENT, USER, CATEGORY, REPORT and WORK_UPDATE.
-- REPORT_FOLLOWER is added to handle duplicate complaints: a student who
-- has the same problem joins the existing report instead of creating a new one.

DROP TABLE IF EXISTS reminders;
DROP TABLE IF EXISTS notifications;
DROP TABLE IF EXISTS report_followers;
DROP TABLE IF EXISTS work_updates;
DROP TABLE IF EXISTS reports;
DROP TABLE IF EXISTS categories;
DROP TABLE IF EXISTS users;
DROP TABLE IF EXISTS departments;

CREATE TABLE departments (
    department_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    description   TEXT    NOT NULL DEFAULT '',
    is_active     INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE users (
    user_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,
    email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    role          TEXT    NOT NULL CHECK (role IN ('student', 'admin', 'department')),
    student_id    TEXT    UNIQUE,            -- students only
    academic_dept TEXT,                      -- students only
    department_id INTEGER REFERENCES departments (department_id),  -- department accounts only
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT    NOT NULL
);

CREATE TABLE categories (
    category_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL UNIQUE,
    examples      TEXT    NOT NULL DEFAULT '',
    department_id INTEGER NOT NULL REFERENCES departments (department_id)
);

-- "location" from the ER diagram is a composite attribute: building, floor and room.
CREATE TABLE reports (
    report_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    student_user_id INTEGER NOT NULL REFERENCES users (user_id),
    category_id     INTEGER NOT NULL REFERENCES categories (category_id),
    department_id   INTEGER NOT NULL REFERENCES departments (department_id),
    title           TEXT    NOT NULL,
    building        TEXT    NOT NULL COLLATE NOCASE,
    floor           TEXT    NOT NULL,
    room            TEXT    NOT NULL COLLATE NOCASE,
    description     TEXT    NOT NULL,
    status          TEXT    NOT NULL DEFAULT 'Waiting'
                    CHECK (status IN ('Waiting', 'On Work', 'Completed')),
    created_at      TEXT    NOT NULL,
    updated_at      TEXT    NOT NULL
);

CREATE TABLE work_updates (
    update_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id  INTEGER NOT NULL REFERENCES reports (report_id) ON DELETE CASCADE,
    updated_by INTEGER NOT NULL REFERENCES users (user_id),
    old_status TEXT,
    new_status TEXT    NOT NULL,
    note       TEXT    NOT NULL DEFAULT '',
    created_at TEXT    NOT NULL
);

CREATE TABLE report_followers (
    report_id       INTEGER NOT NULL REFERENCES reports (report_id) ON DELETE CASCADE,
    student_user_id INTEGER NOT NULL REFERENCES users (user_id),
    created_at      TEXT    NOT NULL,
    PRIMARY KEY (report_id, student_user_id)
);

-- Filled by the StudentNotifier observer (Observer pattern): tells students about
-- changes to reports they submitted or joined.
CREATE TABLE notifications (
    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users (user_id),
    report_id       INTEGER NOT NULL REFERENCES reports (report_id) ON DELETE CASCADE,
    message         TEXT    NOT NULL,
    is_read         INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT    NOT NULL
);

-- Reminders the admin sends to a department about a report that is waiting too long.
CREATE TABLE reminders (
    reminder_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id     INTEGER NOT NULL REFERENCES reports (report_id) ON DELETE CASCADE,
    department_id INTEGER NOT NULL REFERENCES departments (department_id),
    sent_by       INTEGER NOT NULL REFERENCES users (user_id),
    message       TEXT    NOT NULL,
    created_at    TEXT    NOT NULL
);

CREATE INDEX idx_reports_department ON reports (department_id, status);
CREATE INDEX idx_reports_location   ON reports (building, floor, room, status);
CREATE INDEX idx_reports_student    ON reports (student_user_id);
CREATE INDEX idx_updates_report     ON work_updates (report_id);
CREATE INDEX idx_followers_student  ON report_followers (student_user_id);
CREATE INDEX idx_notifications_user ON notifications (user_id, is_read);
CREATE INDEX idx_reminders_report    ON reminders (report_id);
