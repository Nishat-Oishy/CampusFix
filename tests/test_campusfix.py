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


def test_backend_checks_the_account_role(browser):
    # Correct admin password, but the Student tab was chosen (FR-02).
    response = browser.login("admin@campusfix.edu", "Admin@1234", "student")
    assert b"not correct" in response.data
    response = browser.login("admin@campusfix.edu", "Admin@1234", "admin")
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
    response = client.post("/login", data={"email": "admin@campusfix.edu", "password": "Admin@1234", "role": "admin"})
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
    it_desk = department(app, "it@campusfix.edu")
    page = it_desk.get("/department/tasks/1").get_data(as_text=True)
    assert "Projector does not turn on" in page
    for private in (STUDENT["name"], STUDENT["student_id"], STUDENT["email"]):
        assert private not in page
    cleaning = department(app, "cleaning@campusfix.edu")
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
    assert "reports assigned to your department" in page


# ---------------------------------------------------------------- duplicate reports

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


def test_admin_changes_category_routing(app, admin, student):
    # Send IT Support reports to the Maintenance Department (FR-22).
    admin.post("/admin/routing", {"category_1": "2", "category_2": "2", "category_3": "3"})
    submit(student)
    assert report_row(app, 1)["department_id"] == 2


def test_department_deactivation_rules(app, admin):
    blocked = admin.post("/admin/departments/1/toggle", follow_redirects=True)
    assert b"still handles a category" in blocked.data
    admin.post("/admin/departments/new", {"name": "Electrical Department", "description": "Wiring"})
    admin.post("/admin/accounts/new", {"name": "Electric Desk", "email": "electric@campusfix.edu",
                                       "department_id": "4", "password": "Electric@1", "confirm": "Electric@1"})
    desk = Browser(app)
    assert desk.login("electric@campusfix.edu", "Electric@1", "department").status_code == 302
    admin.post("/admin/departments/4/toggle")
    assert Browser(app).login("electric@campusfix.edu", "Electric@1", "department").status_code == 200
    assert desk.get("/department/").status_code == 302  # logged out once the department is deactivated


def test_admin_edits_department_account(app, admin):
    admin.post("/admin/accounts/2/edit", {"name": "IT Help Desk", "email": "it@campusfix.edu",
                                          "department_id": "1", "is_active": "1"})
    assert "IT Help Desk" in admin.get("/admin/accounts").get_data(as_text=True)
    admin.post("/admin/accounts/2/edit", {"name": "IT Help Desk", "email": "it@campusfix.edu",
                                          "department_id": "1"})  # switch off "can log in"
    assert Browser(app).login("it@campusfix.edu", "Dept@1234", "department").status_code == 200


def test_activity_history_records_every_change(app, admin, student):
    submit(student)
    department(app).post("/department/tasks/1/start", {"note": "Started."})
    page = admin.get("/admin/activity").get_data(as_text=True)
    assert "Submitted" in page and "Started." in page and "IT Department Desk" in page
