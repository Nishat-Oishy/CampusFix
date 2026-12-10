<p align="center">
  <img src="campusfix/static/img/logo.svg" alt="CampusFix logo" width="96">
</p>

<h1 align="center">CampusFix</h1>
<p align="center"><b>University Campus Issue Reporting and Department-Based Maintenance Management System</b><br>
<i>Report directly, resolve efficiently.</i></p>

CampusFix is a web application where students report campus problems (a broken projector, a leaking AC,
a dirty washroom). Each report is sent automatically to the department that fixes it, the department
updates its progress, and the admin monitors everything from one dashboard.

**Group:** 09<br>
**Course:** CSE327.5 (Software Engineering), North South University<br>
**Instructor:** AKM Iqtidar Newaz [IqN]

| Group member | Student ID |
| --- | --- |
| Mst. Nishat Lubna Oishy | 2321105042 |
| Ahnaf Samir Seam | 2321191642 |
| Ahnaf Shahir Sami | 2321622642 |

---

## Features

### Login (FR-01 to FR-05)
- One login page with three options: **Student**, **Department** and **Admin**.
- The server checks the role stored on the account, not only the tab the user picked.
- Students register themselves. Department accounts are created by the admin.
- Every account uses an **@northsouth.edu** email address; other addresses are refused.
- Every page is protected by role: a student cannot open admin or department pages.

### Student panel (FR-06 to FR-12)
- **Dashboard** with the student's report counts (Waiting, On Work, Completed).
- **Submit new report**: title, category (IT Support, Maintenance, Cleaning), building, floor, room and description.
- Every report gets a unique **Report ID** (for example `CF-00012`) and the status **Waiting**.
- **Automatic routing**: the report goes straight to the department linked to its category.
- **Previous reports** with status filters, and a report page that shows the progress route and every work update.
- **New updates**: when a department changes a report or adds a note, the student (and everyone who joined
  the report) sees it on the dashboard, with a badge in the menu and on the report.
- **Profile**: edit name and academic department, change password.

### Department panel (FR-13 to FR-18)
- **Dashboard** with total assigned, waiting, ongoing and completed tasks.
- **Assigned reports**, **Waiting tasks**, **Ongoing tasks** and **Completed tasks** lists, with search.
- Change status **Waiting → On Work → Completed**, add progress notes, and write a completion note.
- **Task history** of every update made on the department's reports, and **Profile** with password change.
- **Reminders from admin** appear on the dashboard, with a badge in the menu and on the task, and as a
  banner on the task page.
- **Privacy (NFR-11):** a department never sees the student's name, student ID or email. It works with the Report ID only.

### Admin panel (FR-19 to FR-25)
- **Dashboard overview** with total, waiting, on-work and completed counts and department-wise statistics.
- **Waiting too long**: open reports with no update for over 48 hours are listed on the dashboard. The admin
  clicks **Send reminder** (also on "Reports and analysis" and on every open report, with an optional message),
  and the department's accounts receive it.
- **All reports** with search (Report ID, title, room, student name or ID), status and department filters, and sorting.
- **Department-wise reports** for one selected department.
- **Manage departments**: **Add department** opens one form that creates the department, the category whose
  reports it receives (a new category, or an existing one moved to it), and its login account. Departments can
  also be edited, deactivated or deleted, and **Category routing** moves a category to another department.
  A department can be deleted only if it receives no category and has never received a report; otherwise it is
  deactivated, so the history stays complete.
- **Department accounts**: one department can have several accounts. **Add account** (on this page, next to each
  department under Manage departments, and on each account's edit page) adds one; accounts can also be edited,
  given a new password, switched off without affecting the rest of the department, or deleted if they have
  no work in the history.
- **Reports and analysis**: received, waiting and completed per department, average time to complete,
  reports pending the longest, last update time, reports by category and problem hotspots.
- **Activity history**: every submission, status change and note, with who did it and when.
- **Profile**: the admin's account details and password change.

### Duplicate reports (extra feature)
When many students see the same problem, they used to file the same complaint again and again.
CampusFix stops this before it happens:

1. While a student types the **building, floor and room**, the form checks for open reports at that
   place and shows them (title, category, status, how many students are affected).
2. If it is the same problem, the student clicks **Join this report**. No duplicate is created; the
   student is added to the existing report and sees all of its updates.
3. If it is a different problem, the student submits a new report as usual.
4. Departments and the admin see **how many students** are affected, so problems that bother many
   people are easy to spot. The location is matched even when it is typed differently
   (`nac` and `NAC`, `Room 501` and `501`).

This needs one table that is not in the proposal's ER diagram: `report_followers (report_id, student_user_id, created_at)`.
The "New updates" feature adds a second one: `notifications (notification_id, user_id, report_id, message, is_read, created_at)`,
and admin reminders a third: `reminders (reminder_id, report_id, department_id, sent_by, message, created_at)`.

---

## Design patterns

CampusFix uses six design patterns from the course: **Strategy, Observer, Factory Method, Facade, Proxy and
Builder**. Each is in `campusfix/patterns/`, and every use is marked with the comment `DESIGN PATTERN:`.
See **[DESIGN_PATTERNS.md](DESIGN_PATTERNS.md)** for what each one does, where it is, and how to show it in the app.

---

## Technology

| Layer | Technology |
| --- | --- |
| Frontend | HTML, CSS, Bootstrap 5, a little JavaScript |
| Backend | Python, Flask |
| Database | SQLite (Python's built-in `sqlite3`) |
| Tests | pytest |

Passwords are stored as hashes (Werkzeug), every form is protected against cross-site request forgery,
and every page checks the user's role.

---

## Run it on your computer

You need **Python 3.10 or newer** ([python.org/downloads](https://www.python.org/downloads/)).
On Windows, tick **"Add Python to PATH"** during installation.

**1. Get the code.** On the GitHub page, click **Code → Download ZIP** and unzip it, or run:
```bash
git clone https://github.com/Nishat-Oishy/CampusFix.git
cd CampusFix
```

**2. Create a virtual environment and install Flask.**

Windows (Command Prompt or PowerShell):
```bat
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```
macOS or Linux:
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

**3. Create the database with demo data** (optional, but useful for a presentation):
```bash
python init_db.py --demo
```

**4. Start the website:**
```bash
python run.py
```
Open **http://127.0.0.1:5000** in your browser. Press `Ctrl + C` in the terminal to stop it.

If you skip step 3, the database is created automatically on the first start, with the admin and
department accounts but no students or reports.

### Demo accounts

Choose the matching tab on the login page.

| Login tab | Email | Password |
| --- | --- | --- |
| Admin | admin@northsouth.edu | Admin@1234 |
| Department (IT) | it@northsouth.edu | Dept@1234 |
| Department (Maintenance) | maintenance@northsouth.edu | Dept@1234 |
| Department (Cleaning) | cleaning@northsouth.edu | Dept@1234 |
| Student (with `--demo`) | student@northsouth.edu | Student@1234 |
| Student (with `--demo`) | student2@northsouth.edu | Student@1234 |

These passwords are public in this README. Change them before anyone else uses the site: the admin under
**Profile**, each department account under **Department accounts**.

---

## Run it on GitHub (Codespaces)

GitHub Pages only hosts static files and cannot run a Python/Flask app.
**GitHub Codespaces** can: it opens the repository in an online editor with Python already installed.

1. On the repository page, click **Code → Codespaces → Create codespace on main**.
2. Wait until setup finishes. The `.devcontainer` folder installs Flask and creates the demo database for you.
3. In the terminal at the bottom, run `python run.py`.
4. A pop-up offers to open port 5000. Click **Open in Browser** (or open the **Ports** tab and click the globe icon).

Codespaces is free for personal accounts up to a monthly limit. Stop the codespace when you finish
(**Code → Codespaces → ... → Stop codespace**) so it does not use up your free hours.

---

## Run the tests

```bash
python -m pytest
```
The 47 tests check the requirements from the proposal (login and roles, report submission and routing,
department privacy, status changes, duplicate handling, admin management, activity history) and show each
design pattern working.
GitHub also runs them automatically after every push (see the **Actions** tab).

---

## Project structure

```
CampusFix/
├── run.py                  start the website
├── init_db.py              create or reset the database (--demo adds sample data)
├── requirements.txt        Python packages to install
├── campusfix/
│   ├── __init__.py         creates the Flask app
│   ├── schema.sql          database tables
│   ├── db.py               database connection and starting data
│   ├── services.py         shared helpers: validation, routing lookup, duplicates, statistics
│   ├── security.py         login sessions, role checks, form protection
│   ├── auth.py             login, registration, logout
│   ├── student.py          student panel
│   ├── department.py       department panel
│   ├── admin.py            admin panel
│   ├── patterns/           the six design patterns (one file each)
│   ├── templates/          HTML pages (one folder per panel)
│   └── static/             CSS, JavaScript, logo
├── tests/                  automated tests
├── .devcontainer/          settings for GitHub Codespaces
└── .github/workflows/      runs the tests on GitHub
```

The database file (`instance/campusfix.sqlite3`) is created on each computer and is not uploaded to GitHub.
