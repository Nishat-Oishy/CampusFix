"""Test setup: every test gets a fresh, empty CampusFix database."""
import pytest

from campusfix import create_app
from campusfix.db import ADMIN_EMAIL, ADMIN_PASSWORD, DEPARTMENT_PASSWORD

STUDENT = {"name": "Test Student", "student_id": "2321000099", "email": "test@northsouth.edu",
           "academic_dept": "CSE", "password": "Secret@123", "confirm": "Secret@123"}


@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "test.sqlite3"), "SECRET_KEY": "test"})
    yield app


class Browser:
    """A test client that adds the CSRF token to every form it posts."""

    def __init__(self, app):
        self.client = app.test_client()

    def token(self):
        self.client.get("/login")
        with self.client.session_transaction() as session:
            if "csrf_token" not in session:
                session["csrf_token"] = "test-token"
            return session["csrf_token"]

    def get(self, url, **kwargs):
        return self.client.get(url, **kwargs)

    def post(self, url, data=None, **kwargs):
        data = dict(data or {})
        data.setdefault("csrf_token", self.token())
        return self.client.post(url, data=data, **kwargs)

    def login(self, email, password, role):
        return self.post("/login", {"email": email, "password": password, "role": role})

    def logout(self):
        return self.post("/logout")


@pytest.fixture
def browser(app):
    return Browser(app)


@pytest.fixture
def student(app):
    b = Browser(app)
    b.post("/register", STUDENT)
    b.login(STUDENT["email"], STUDENT["password"], "student")
    return b


def make_student(app, n):
    b = Browser(app)
    b.post("/register", {"name": f"Student {n}", "student_id": f"23210001{n:02d}", "email": f"s{n}@northsouth.edu",
                         "password": "Secret@123", "confirm": "Secret@123"})
    b.login(f"s{n}@northsouth.edu", "Secret@123", "student")
    return b


@pytest.fixture
def admin(app):
    b = Browser(app)
    b.login(ADMIN_EMAIL, ADMIN_PASSWORD, "admin")
    return b


def department(app, email="it@northsouth.edu"):
    b = Browser(app)
    b.login(email, DEPARTMENT_PASSWORD, "department")
    return b


REPORT = {"title": "Projector does not turn on", "building": "NAC", "floor": "5", "room": "501",
          "category_id": "1", "description": "No light when switched on, remote does not respond."}
