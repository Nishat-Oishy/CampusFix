# =====================================================================================
# DESIGN PATTERN: FACTORY METHOD (Lecture 11)
#
# Problem:  every account is stored in one "users" table, but a student, a department
#           account and the admin behave differently (different dashboard, different
#           login rules, different data).
# Solution: UserFactory.create() looks at the role and builds the right object:
#           Student, DepartmentUser or Admin. The rest of the code asks the factory
#           for a user and never writes "if role == ..." to build one.
#
#   Product           -> User
#   Concrete products -> Student, DepartmentUser, Admin   (the classes in our class diagram)
#   Factory           -> UserFactory.create(row)
# =====================================================================================
from werkzeug.security import check_password_hash


class User:
    """Common data and behaviour of every account (Product)."""

    role = None
    home_endpoint = None
    panel_label = None

    def __init__(self, row):
        keys = row.keys()
        self.user_id = row["user_id"]
        self.name = row["name"]
        self.email = row["email"]
        self.password_hash = row["password_hash"]
        self.is_active = bool(row["is_active"])
        self.created_at = row["created_at"]
        # Optional columns: present only when the query joined the departments table.
        self.department_id = row["department_id"]
        self.department_name = row["department_name"] if "department_name" in keys else None
        self.department_active = bool(row["department_active"]) if "department_active" in keys else True
        self.student_id = row["student_id"]
        self.academic_dept = row["academic_dept"]

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def can_log_in(self):
        return self.is_active

    def __repr__(self):
        return f"<{type(self).__name__} {self.email}>"


class Student(User):
    role = "student"
    home_endpoint = "student.dashboard"
    panel_label = "Student"


class DepartmentUser(User):
    role = "department"
    home_endpoint = "department.dashboard"
    panel_label = "Department"

    def can_log_in(self):
        # A department account also stops working when its department is deactivated.
        return self.is_active and self.department_active


class Admin(User):
    role = "admin"
    home_endpoint = "admin.dashboard"
    panel_label = "Central admin"


class UserFactory:
    """Creates the right kind of user object from a database row (Factory)."""

    _products = {"student": Student, "department": DepartmentUser, "admin": Admin}

    @classmethod
    def create(cls, row):
        product = cls._products.get(row["role"])
        if product is None:
            raise ValueError(f"Unknown role: {row['role']}")
        return product(row)

    @classmethod
    def roles(cls):
        return list(cls._products)
