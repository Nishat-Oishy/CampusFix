"""Tests that show each design pattern doing its job (see DESIGN_PATTERNS.md).

Run with:  python -m pytest
"""
import pytest
from werkzeug.datastructures import MultiDict
from werkzeug.exceptions import Forbidden

from campusfix.db import get_db
from campusfix.patterns.builder import ReportQueryBuilder
from campusfix.patterns.facade import ReportService
from campusfix.patterns.factory import Admin, DepartmentUser, Student, UserFactory
from campusfix.patterns.observer import STATUS_CHANGED, ReportEvent, ReportObserver
from campusfix.patterns.strategy import MostStudentsFirst, NewestFirst, sort_strategy
from campusfix.security import USER_QUERY

from .conftest import REPORT, department, make_student


def load_user(email):
    return UserFactory.create(get_db().execute(f"{USER_QUERY} WHERE u.email = ?", (email,)).fetchone())


def form(data):
    """The same kind of object Flask gives as request.form."""
    return MultiDict(data)


# ---------------------------------------------------------------- Factory Method

def test_factory_builds_the_right_user_class(app, student):
    with app.app_context():
        assert isinstance(load_user("test@northsouth.edu"), Student)
        assert isinstance(load_user("it@northsouth.edu"), DepartmentUser)
        assert isinstance(load_user("admin@northsouth.edu"), Admin)
        assert load_user("it@northsouth.edu").home_endpoint == "department.dashboard"


def test_factory_rejects_unknown_role():
    with pytest.raises(ValueError):
        UserFactory.create({"role": "visitor"})


def test_department_user_cannot_log_in_when_department_is_off(app):
    with app.app_context():
        db = get_db()
        db.execute("UPDATE departments SET is_active = 0 WHERE department_id = 1")
        assert load_user("it@northsouth.edu").can_log_in() is False
        assert load_user("admin@northsouth.edu").can_log_in() is True


# ---------------------------------------------------------------- Strategy

def test_strategy_is_chosen_at_run_time():
    assert isinstance(sort_strategy("affected"), MostStudentsFirst)
    assert isinstance(sort_strategy("something else"), NewestFirst)


def test_most_students_strategy_puts_shared_problem_first(app, admin, student):
    student.post("/student/reports/new", REPORT)                                          # CF-00001
    student.post("/student/reports/new", dict(REPORT, title="Broken chair here", room="410",
                                              category_id="2"))                            # CF-00002
    make_student(app, 2).post("/student/reports/2/follow")
    newest = admin.get("/admin/reports?sort=newest").get_data(as_text=True)
    most = admin.get("/admin/reports?sort=affected").get_data(as_text=True)
    assert newest.index("CF-00002") < newest.index("CF-00001")
    assert most.index("CF-00002") < most.index("CF-00001")
    oldest = admin.get("/admin/reports?sort=oldest").get_data(as_text=True)
    assert oldest.index("CF-00001") < oldest.index("CF-00002")


# ---------------------------------------------------------------- Builder

def test_builder_assembles_query_step_by_step():
    query = (ReportQueryBuilder().in_department(2).with_status("Waiting").matching("CF-00007")
             .sorted_by(NewestFirst()).build())
    assert "r.department_id = :p0" in query.select_sql
    assert "r.status = :p1" in query.select_sql
    assert "r.report_id = :p2" in query.select_sql
    assert query.params == {"p0": 2, "p1": "Waiting", "p2": 7}
    assert query.select_sql.endswith(f"ORDER BY {NewestFirst().order_by()}")


def test_builder_for_department_leaves_out_student_identity(app, student):
    student.post("/student/reports/new", REPORT)
    with app.app_context():
        query = ReportQueryBuilder().for_department(1).build()
        row = get_db().execute(query.select_sql, query.params).fetchone()
        assert row["title"] == REPORT["title"]
        assert "student_user_id" not in row.keys()


# ---------------------------------------------------------------- Proxy

def test_proxy_checks_access_and_hides_identity(app, student):
    student.post("/student/reports/new", REPORT)
    make_student(app, 2)
    with app.app_context():
        service = ReportService(get_db())
        full = service.report_for(load_user("admin@northsouth.edu"), 1)
        assert full["student_code"] == "2321000099"
        for_department = service.report_for(load_user("it@northsouth.edu"), 1)
        assert "student_code" not in for_department and "student_name" not in for_department
        with pytest.raises(Forbidden):
            service.report_for(load_user("cleaning@northsouth.edu"), 1)
        with pytest.raises(Forbidden):
            service.report_for(load_user("s2@northsouth.edu"), 1)
        assert service.report_for(load_user("test@northsouth.edu"), 1)["is_owner"] is True


# ---------------------------------------------------------------- Observer

def test_observer_notifies_reporter_and_followers_not_the_actor(app, student):
    student.post("/student/reports/new", REPORT)
    second = make_student(app, 2)
    second.post("/student/reports/1/follow")
    department(app).post("/department/tasks/1/start", {"note": "On the way."})
    with app.app_context():
        rows = get_db().execute("SELECT u.email, n.message FROM notifications n"
                                " JOIN users u ON u.user_id = n.user_id ORDER BY u.email").fetchall()
        assert [r["email"] for r in rows] == ["s2@northsouth.edu", "test@northsouth.edu"]
        assert "is now On Work" in rows[0]["message"]
        history = get_db().execute("SELECT new_status FROM work_updates WHERE report_id = 1"
                                   " ORDER BY update_id").fetchall()
        assert [h["new_status"] for h in history] == ["Waiting", "On Work"]
    # The student sees the update on the dashboard, and it is marked read after opening the report.
    assert "is now On Work" in student.get("/student/").get_data(as_text=True)
    student.get("/student/reports/1")
    assert "is now On Work" not in student.get("/student/").get_data(as_text=True)


def test_new_observers_can_be_attached_without_changing_the_facade(app, student):
    student.post("/student/reports/new", REPORT)

    class Spy(ReportObserver):
        def __init__(self):
            self.events = []

        def update(self, event):
            self.events.append(event)

    with app.app_context():
        service = ReportService(get_db())
        spy = Spy()
        service.events.attach(spy)
        desk = load_user("it@northsouth.edu")
        service.start_work(desk, service.report_for(desk, 1), "Started")
        assert len(spy.events) == 1 and isinstance(spy.events[0], ReportEvent)
        assert spy.events[0].kind == STATUS_CHANGED and spy.events[0].new_status == "On Work"


# ---------------------------------------------------------------- Facade

def test_facade_submit_report_does_everything_in_one_call(app, student):
    with app.app_context():
        service = ReportService(get_db())
        report_id, errors = service.submit_report(load_user("test@northsouth.edu"), form(REPORT))
        assert errors == {}
        report = get_db().execute("SELECT * FROM reports WHERE report_id = ?", (report_id,)).fetchone()
        assert report["status"] == "Waiting" and report["department_id"] == 1  # routed
        history = get_db().execute("SELECT COUNT(*) FROM work_updates WHERE report_id = ?",
                                   (report_id,)).fetchone()[0]
        assert history == 1  # recorded by the observer
        _, errors = service.submit_report(load_user("test@northsouth.edu"), form(dict(REPORT, category_id="")))
        assert "category_id" in errors


def test_department_notifier_was_added_as_a_new_observer(app, student):
    student.post("/student/reports/new", REPORT)
    with app.app_context():
        service = ReportService(get_db())
        admin = load_user("admin@northsouth.edu")
        service.send_reminder(admin, service.report_for(admin, 1), "Please check today.")
        rows = get_db().execute("SELECT u.email FROM notifications n JOIN users u ON u.user_id = n.user_id").fetchall()
        assert [r["email"] for r in rows] == ["it@northsouth.edu"]
        history = get_db().execute("SELECT COUNT(*) FROM work_updates WHERE report_id = 1").fetchone()[0]
        assert history == 1  # the reminder is not written into the status history
