"""Functional tests. Each test names the requirement from the proposal it checks.

Run with:  python -m pytest
"""
from campusfix.db import get_db

from .conftest import REPORT, STUDENT, Browser, department, make_student


def submit(browser, **changes):
    data = dict(REPORT, **changes)
    return browser.post("/student/reports/new", data, follow_redirects=True)


def report_row(app, report_id):
    with app.app_context():
        return get_db().execute("SELECT * FROM reports WHERE report_id = ?", (report_id,)).fetchone()


# ---------------------------------------------------------------- FR-01 to FR-05

def test_login_page_offers_three_login_options(browser):
    page = browser.get("/login").get_data(as_text=True)
    for role in ("student", "department", "admin"):
        assert f'value="{role}"' in page
    assert "North South University" not in page  # no footer line on the login page


def test_backend_checks_the_account_role(browser):
    # Correct admin password, but the Student tab was chosen (FR-02).
    response = browser.login("admin@northsouth.edu", "Admin@1234", "student")
    assert b"not correct" in response.data
    response = browser.login("admin@northsouth.edu", "Admin@1234", "admin")
    assert response.status_code == 302 and response.headers["Location"].endswith("/admin/")


def test_student_registration(browser):
    response = browser.post("/register", STUDENT)
    assert response.status_code == 302
    again = browser.post("/register", STUDENT)
    assert b"already exists" in again.data
    assert browser.login(STUDENT["email"], STUDENT["password"], "student").status_code == 302


def test_registration_validates_input(browser):
    bad = dict(STUDENT, email="not-an-email", password="short", confirm="short")
    page = browser.post("/register", bad).get_data(as_text=True)
    assert "valid email" in page and "at least 8 characters" in page


def test_registration_needs_a_northsouth_email(browser):
    page = browser.post("/register", dict(STUDENT, email="test@gmail.com")).get_data(as_text=True)
    assert "Use an @northsouth.edu email address." in page


def test_role_based_access_control(app, student):
    assert student.get("/admin/").status_code == 403
    assert student.get("/department/").status_code == 403
    anonymous = Browser(app)
    response = anonymous.get("/student/")
    assert response.status_code == 302 and "/login" in response.headers["Location"]


def test_logout_ends_session(student):
    student.logout()
    assert student.get("/student/").status_code == 302


def test_forms_need_csrf_token(app):
    client = app.test_client()
    response = client.post("/login", data={"email": "admin@northsouth.edu", "password": "Admin@1234", "role": "admin"})
    assert response.status_code == 400


# ---------------------------------------------------------------- FR-06 to FR-12

def test_report_is_saved_waiting_and_routed_automatically(app, student):
    page = submit(student).get_data(as_text=True)
    assert "CF-00001" in page and "Waiting" in page
    row = report_row(app, 1)
    assert row["status"] == "Waiting"
    assert row["department_id"] == 1  # IT Support -> IT Department (FR-09)
    maintenance = submit(student, title="AC leaking water", room="312", category_id="2")
    assert maintenance.status_code == 200
    assert report_row(app, 2)["department_id"] == 2


def test_report_validation(student):
    page = submit(student, title="", room="", category_id="99").get_data(as_text=True)
    assert "Write a title" in page and "Choose a category" in page


def test_student_sees_only_own_reports(app, student):
    submit(student)
    other = make_student(app, 2)
    assert other.get("/student/reports/1").status_code == 403
    assert "Projector" in student.get("/student/reports").get_data(as_text=True)


def test_student_profile_and_password(student):
    student.post("/student/profile", {"action": "details", "name": "New Name", "academic_dept": "EEE"})
    assert "New Name" in student.get("/student/profile").get_data(as_text=True)
    wrong = student.post("/student/profile", {"action": "password", "current": "nope", "new": "Another@123",
                                              "confirm": "Another@123"})
    assert b"not correct" in wrong.data
    ok = student.post("/student/profile", {"action": "password", "current": STUDENT["password"],
                                           "new": "Another@123", "confirm": "Another@123"})
    assert ok.status_code == 302


# ---------------------------------------------------------------- FR-13 to FR-18, NFR-11

def test_department_sees_only_its_reports_and_no_student_identity(app, student):
    submit(student)
    it_desk = department(app, "it@northsouth.edu")
    page = it_desk.get("/department/tasks/1").get_data(as_text=True)
    assert "Projector does not turn on" in page
    for private in (STUDENT["name"], STUDENT["student_id"], STUDENT["email"]):
        assert private not in page
    cleaning = department(app, "cleaning@northsouth.edu")
    assert cleaning.get("/department/tasks/1").status_code == 403
    assert "Projector" not in cleaning.get("/department/tasks").get_data(as_text=True)


def test_status_moves_forward_with_notes(app, student):
    submit(student)
    desk = department(app)
    desk.post("/department/tasks/1/start", {"note": "Technician on the way."})
    assert report_row(app, 1)["status"] == "On Work"
    desk.post("/department/tasks/1/note", {"note": "Waiting for a new lamp."})
    no_note = desk.post("/department/tasks/1/complete", {"note": ""}, follow_redirects=True)
    assert b"completion note" in no_note.data and report_row(app, 1)["status"] == "On Work"
    desk.post("/department/tasks/1/complete", {"note": "Lamp replaced."})
    assert report_row(app, 1)["status"] == "Completed"
    again = desk.post("/department/tasks/1/start", follow_redirects=True)
    assert b"cannot move" in again.data
    # The student sees every update (FR-11).
    page = student.get("/student/reports/1").get_data(as_text=True)
    for text in ("Technician on the way.", "Waiting for a new lamp.", "Lamp replaced.", "Completed"):
        assert text in page
    history = desk.get("/department/history").get_data(as_text=True)
    assert "Lamp replaced." in history


def test_department_dashboard_counts(app, student):
    submit(student)
    page = department(app).get("/department/").get_data(as_text=True)
    assert "assigned reports" in page and "CF-00001" in page


# ---------------------------------------------------------------- duplicate reports

def test_department_task_history_has_no_by_column(app, student):
    submit(student)
    desk = department(app)
    desk.post("/department/tasks/1/start", {"note": "On the way."})
    page = desk.get("/department/history").get_data(as_text=True)
    assert "On the way." in page and "<th>By</th>" not in page


def test_same_location_shows_existing_report_instead_of_duplicate(app, student):
    submit(student)
    second = make_student(app, 2)
    # Same place written differently: lowercase building, "Room" prefix.
    page = submit(second, building="nac", room="Room 501").get_data(as_text=True)
    assert "Open reports at this location" in page
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 1

    lookup = second.get("/student/reports/similar?building=NAC&floor=5&room=501").get_json()
    assert lookup[0]["code"] == "CF-00001" and lookup[0]["tracking"] is False

    second.post("/student/reports/1/follow")
    page = second.get("/student/reports/1").get_data(as_text=True)
    assert "you joined this report" in page
    assert "2" in department(app).get("/department/tasks/1").get_data(as_text=True)

    # Updates on the shared report reach the student who joined.
    desk = department(app)
    desk.post("/department/tasks/1/start", {"note": "On it."})
    assert "On it." in second.get("/student/reports/1").get_data(as_text=True)


def test_student_can_still_submit_a_different_problem_at_same_place(app, student):
    submit(student)
    second = make_student(app, 2)
    submit(second, title="Room is too dirty", category_id="3", confirm_new="1")
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 2


def test_cannot_join_completed_report(app, student):
    submit(student)
    desk = department(app)
    desk.post("/department/tasks/1/start")
    desk.post("/department/tasks/1/complete", {"note": "Fixed it."})
    second = make_student(app, 2)
    response = second.post("/student/reports/1/follow", follow_redirects=True)
    assert b"already completed" in response.data


# ---------------------------------------------------------------- FR-19 to FR-25

def test_admin_pages_open(app, admin, student):
    submit(student)
    for url in ("/admin/", "/admin/reports", "/admin/reports/1", "/admin/department-reports",
                "/admin/departments", "/admin/accounts", "/admin/analysis", "/admin/activity"):
        assert admin.get(url).status_code == 200, url
    detail = admin.get("/admin/reports/1").get_data(as_text=True)
    assert STUDENT["student_id"] in detail  # the admin sees the reporter (FR-20)
    search = admin.get("/admin/reports?q=CF-00001").get_data(as_text=True)
    assert "Projector does not turn on" in search
    assert 'name="category_id"' not in search  # All reports filters by department only


def test_admin_changes_category_routing(app, admin, student):
    # Send IT Support reports to the Maintenance Department (FR-22).
    admin.post("/admin/routing", {"category_1": "2", "category_2": "2", "category_3": "3"})
    submit(student)
    assert report_row(app, 1)["department_id"] == 2


NEW_DEPARTMENT = {"name": "Electrical Department", "description": "Wiring", "receives": "new",
                  "category_name": "Electrical", "category_examples": "Sockets, switches, wiring",
                  "account_name": "Electric Desk", "account_email": "electric@northsouth.edu",
                  "account_password": "Electric@1", "account_confirm": "Electric@1"}


def test_new_department_form_creates_department_category_and_login(app, admin, student):
    response = admin.post("/admin/departments/new", NEW_DEPARTMENT, follow_redirects=True)
    assert b"Electrical Department created" in response.data
    # Students see the new category, and its reports are routed to the new department.
    assert "Electrical" in student.get("/student/reports/new").get_data(as_text=True)
    submit(student, title="Socket sparks near desk", category_id="4")
    assert report_row(app, 1)["department_id"] == 4
    desk = Browser(app)
    assert desk.login("electric@northsouth.edu", "Electric@1", "department").status_code == 302
    assert "Socket sparks" in desk.get("/department/tasks").get_data(as_text=True)


def test_new_department_form_validates_every_part(app, admin):
    bad = dict(NEW_DEPARTMENT, name="IT Department", category_name="Cleaning",
               account_email="it@northsouth.edu", account_confirm="different")
    page = admin.post("/admin/departments/new", bad).get_data(as_text=True)
    assert "already exists" in page and "already uses this email" in page and "do not match" in page
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM departments").fetchone()[0] == 3


def test_new_department_can_take_over_an_existing_category(app, admin, student):
    admin.post("/admin/departments/new", dict(NEW_DEPARTMENT, receives="existing", category_id="1"))
    submit(student)  # IT Support report
    assert report_row(app, 1)["department_id"] == 4


def test_department_deactivation_rules(app, admin):
    blocked = admin.post("/admin/departments/1/toggle", follow_redirects=True)
    assert b"still handles a category" in blocked.data
    admin.post("/admin/departments/new", dict(NEW_DEPARTMENT, receives="none"))
    desk = Browser(app)
    assert desk.login("electric@northsouth.edu", "Electric@1", "department").status_code == 302
    admin.post("/admin/departments/4/toggle")
    assert Browser(app).login("electric@northsouth.edu", "Electric@1", "department").status_code == 200
    assert desk.get("/department/").status_code == 302  # logged out once the department is deactivated


def test_admin_edits_department_account(app, admin):
    admin.post("/admin/accounts/2/edit", {"name": "IT Help Desk", "email": "it@northsouth.edu",
                                          "department_id": "1", "is_active": "1"})
    assert "IT Help Desk" in admin.get("/admin/accounts").get_data(as_text=True)
    admin.post("/admin/accounts/2/edit", {"name": "IT Help Desk", "email": "it@northsouth.edu",
                                          "department_id": "1"})  # switch off "can log in"
    assert Browser(app).login("it@northsouth.edu", "Dept@1234", "department").status_code == 200


def test_admin_adds_a_second_account_to_a_department(app, admin, student):
    assert "/admin/accounts/new?department_id=1" in admin.get("/admin/departments").get_data(as_text=True)
    assert "/admin/accounts/new?department_id=1" in admin.get("/admin/accounts/2/edit").get_data(as_text=True)
    form = admin.get("/admin/accounts/new?department_id=1").get_data(as_text=True)
    assert '<option value="1" selected' in form  # IT Department is already chosen
    admin.post("/admin/accounts/new", {"name": "IT Night Desk", "email": "it-night@northsouth.edu",
                                       "department_id": "1", "password": "Night@1234", "confirm": "Night@1234"})
    page = admin.get("/admin/departments").get_data(as_text=True)
    assert "it@northsouth.edu" in page and "it-night@northsouth.edu" in page
    submit(student)
    night = Browser(app)
    night.login("it-night@northsouth.edu", "Night@1234", "department")  # the new account sees the IT report too
    assert "CF-00001" in night.get("/department/tasks").get_data(as_text=True)


def test_account_emails_must_be_northsouth(admin):
    page = admin.post("/admin/accounts/new", {"name": "Outside Desk", "email": "desk@gmail.com", "department_id": "1",
                                              "password": "Desk@12345", "confirm": "Desk@12345"}).get_data(as_text=True)
    assert "Use an @northsouth.edu email address." in page


def test_admin_deletes_an_account_only_without_work_history(app, admin, student):
    admin.post("/admin/accounts/new", {"name": "Spare Desk", "email": "spare@northsouth.edu", "department_id": "1",
                                       "password": "Spare@1234", "confirm": "Spare@1234"})
    with app.app_context():
        spare = get_db().execute("SELECT user_id FROM users WHERE email = 'spare@northsouth.edu'").fetchone()[0]
    edit = admin.get(f"/admin/accounts/{spare}/edit").get_data(as_text=True)
    assert "Delete account" in edit and 'data-confirm="Delete Spare Desk' in edit
    assert "was deleted" in admin.post(f"/admin/accounts/{spare}/delete", follow_redirects=True).get_data(as_text=True)
    assert "spare@northsouth.edu" not in admin.get("/admin/accounts").get_data(as_text=True)
    # An account whose work is in the activity history is kept (FR-25).
    submit(student)
    department(app).post("/department/tasks/1/start", {"note": "Started."})
    page = admin.post("/admin/accounts/2/delete", follow_redirects=True).get_data(as_text=True)
    assert "cannot be deleted" in page
    assert "it@northsouth.edu" in admin.get("/admin/accounts").get_data(as_text=True)


def test_admin_deletes_a_department_only_when_nothing_depends_on_it(app, admin, student):
    submit(student)
    page = admin.post("/admin/departments/1/delete", follow_redirects=True).get_data(as_text=True)
    assert "cannot be deleted" in page and "Category routing" in page  # still receives IT Support
    admin.post("/admin/routing", {"category_1": "2", "category_2": "2", "category_3": "3"})
    page = admin.post("/admin/departments/1/delete", follow_redirects=True).get_data(as_text=True)
    assert "has received reports" in page  # CF-00001 keeps its department
    # A department that receives nothing is deleted together with its login account.
    admin.post("/admin/departments/new", dict(NEW_DEPARTMENT, receives="none"))
    with app.app_context():
        new_id = get_db().execute("SELECT department_id FROM departments"
                                  " WHERE name = 'Electrical Department'").fetchone()[0]
    assert 'data-confirm="Delete Electrical Department' in admin.get("/admin/departments").get_data(as_text=True)
    assert "were deleted" in admin.post(f"/admin/departments/{new_id}/delete", follow_redirects=True).get_data(as_text=True)
    assert "Electrical Department" not in admin.get("/admin/departments").get_data(as_text=True)  # table and routing
    assert Browser(app).login("electric@northsouth.edu", "Electric@1", "department").status_code == 200  # refused


def test_admin_profile_changes_password(app, admin):
    assert "Central admin" in admin.get("/admin/profile").get_data(as_text=True)
    admin.post("/admin/profile", {"current": "Admin@1234", "new": "NewAdmin@99", "confirm": "NewAdmin@99"})
    assert Browser(app).login("admin@northsouth.edu", "NewAdmin@99", "admin").status_code == 302


def test_activity_history_records_every_change(app, admin, student):
    submit(student)
    department(app).post("/department/tasks/1/start", {"note": "Started."})
    page = admin.get("/admin/activity").get_data(as_text=True)
    assert "Submitted" in page and "Started." in page and "IT Department Desk" in page
    submitted = page[page.index("Submitted"):][:400]
    assert "Waiting" in submitted  # a new report starts as Waiting (FR-08)


# ---------------------------------------------------------------- admin reminders

def test_admin_reminder_reaches_the_department_only(app, admin, student):
    submit(student)
    response = admin.post("/admin/reports/1/remind", {"message": "Projector needed for exams tomorrow."},
                          follow_redirects=True)
    assert b"Reminder about CF-00001 sent" in response.data
    it_desk = department(app, "it@northsouth.edu")
    dashboard = it_desk.get("/department/").get_data(as_text=True)
    assert "Reminders from admin" in dashboard and "Projector needed for exams tomorrow." in dashboard
    assert "Reminder</span>" in it_desk.get("/department/tasks").get_data(as_text=True)
    task = it_desk.get("/department/tasks/1").get_data(as_text=True)
    assert "Admin reminder" in task
    assert "Reminders from admin" not in it_desk.get("/department/").get_data(as_text=True)  # read now
    assert "Projector needed" not in department(app, "cleaning@northsouth.edu").get("/department/").get_data(as_text=True)
    assert "Projector needed" not in student.get("/student/").get_data(as_text=True)
    assert "Projector needed" in admin.get("/admin/reports/1").get_data(as_text=True)


def test_reminder_rules(app, admin, student):
    submit(student)
    admin.post("/admin/reports/1/remind", {})
    again = admin.post("/admin/reports/1/remind", {}, follow_redirects=True)
    assert b"less than 10 minutes ago" in again.data
    desk = department(app)
    desk.post("/department/tasks/1/start")
    desk.post("/department/tasks/1/complete", {"note": "Fixed it."})
    done = admin.post("/admin/reports/1/remind", {}, follow_redirects=True)
    assert b"already completed" in done.data
    assert student.post("/admin/reports/1/remind", {}).status_code == 403


def test_waiting_too_long_list_on_admin_dashboard(app, admin, student):
    submit(student)
    assert "Waiting too long" not in admin.get("/admin/").get_data(as_text=True)
    with app.app_context():
        db = get_db()
        db.execute("UPDATE reports SET created_at = '2026-01-01 09:00:00', updated_at = '2026-01-01 09:00:00'")
        db.commit()
    page = admin.get("/admin/").get_data(as_text=True)
    assert "Waiting too long" in page and "Send reminder" in page
