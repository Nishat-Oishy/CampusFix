# =====================================================================================
# DESIGN PATTERN: BUILDER (Lecture 17)
#
# Problem:  the report lists (student "Previous reports", department task lists, admin
#           "All reports" and "Department-wise reports") all need an SQL query with many
#           optional parts: whose reports, which status, which department or category,
#           a search text, an order, and which columns may be shown. Building that text
#           by hand in every page is long and easy to get wrong.
# Solution: ReportQueryBuilder collects the parts one call at a time and build() puts
#           them together into a finished query (SELECT + COUNT + parameters).
#
#   Builder   -> ReportQueryBuilder (the methods return self, so calls can be chained)
#   Product   -> ReportQuery
#   Director  -> the panel views (student.py, department.py, admin.py) that call the steps
# =====================================================================================
import re
from dataclasses import dataclass, field

from ..services import AFFECTED_SQL, STATUSES
from .strategy import NewestFirst, SortStrategy

# Columns a department may see (NFR-11): nothing that identifies the student.
PRIVATE_SAFE_COLUMNS = ("r.report_id, r.title, r.building, r.floor, r.room, r.description, r.status,"
                        " r.created_at, r.updated_at, r.department_id, r.category_id")


@dataclass
class ReportQuery:
    """The finished product: SQL to fetch one page, SQL to count all rows, and the values."""

    select_sql: str
    count_sql: str
    params: dict = field(default_factory=dict)


class ReportQueryBuilder:
    def __init__(self):
        self._columns = "r.*"
        self._extra_columns = []
        self._conditions = []
        self._params = {}
        self._join_users = False
        self._order = NewestFirst()

    def _value(self, value):
        name = f"p{len(self._params)}"
        self._params[name] = value
        return f":{name}"

    # ---- steps -----------------------------------------------------------------

    def visible_to_student(self, user_id):
        """Reports the student submitted or joined."""
        me = self._value(user_id)
        self._conditions.append(
            f"(r.student_user_id = {me} OR EXISTS (SELECT 1 FROM report_followers f"
            f" WHERE f.report_id = r.report_id AND f.student_user_id = {me}))")
        self._extra_columns.append(f"(r.student_user_id = {me}) AS is_owner")
        return self

    def for_department(self, department_id):
        """Only this department's reports, without any student identity columns."""
        self._conditions.append(f"r.department_id = {self._value(department_id)}")
        self._columns = PRIVATE_SAFE_COLUMNS
        return self

    def with_student_identity(self):
        """Add the reporter's name and student ID (admin only)."""
        self._join_users = True
        self._extra_columns += ["u.name AS student_name", "u.student_id AS student_code"]
        return self

    def with_status(self, status):
        if status in STATUSES:
            self._conditions.append(f"r.status = {self._value(status)}")
        return self

    def in_department(self, department_id):
        if department_id:
            self._conditions.append(f"r.department_id = {self._value(department_id)}")
        return self

    def in_category(self, category_id):
        if category_id:
            self._conditions.append(f"r.category_id = {self._value(category_id)}")
        return self

    def matching(self, text, include_student=False):
        """Search by Report ID (CF-00012), title, building or room, and optionally student."""
        text = (text or "").strip()
        if not text:
            return self
        code = re.fullmatch(r"(?i)\s*cf-?0*(\d+)\s*", text)
        if code:
            self._conditions.append(f"r.report_id = {self._value(int(code.group(1)))}")
            return self
        like = self._value(f"%{text}%")
        fields = ["r.title", "r.building", "r.room"]
        if include_student:
            self._join_users = True
            fields += ["u.name", "u.student_id"]
        self._conditions.append("(" + " OR ".join(f"{f} LIKE {like}" for f in fields) + ")")
        return self

    def sorted_by(self, strategy: SortStrategy):
        self._order = strategy
        return self

    # ---- result ----------------------------------------------------------------

    def build(self):
        joins = (" JOIN categories c ON c.category_id = r.category_id"
                 " JOIN departments d ON d.department_id = r.department_id")
        if self._join_users:
            joins += " JOIN users u ON u.user_id = r.student_user_id"
        where = " AND ".join(self._conditions) or "1 = 1"
        columns = ", ".join([self._columns, "c.name AS category_name", "d.name AS department_name",
                             f"{AFFECTED_SQL} AS affected", *self._extra_columns])
        return ReportQuery(
            select_sql=f"SELECT {columns} FROM reports r{joins} WHERE {where} ORDER BY {self._order.order_by()}",
            count_sql=f"SELECT COUNT(*) FROM reports r{joins} WHERE {where}",
            params=dict(self._params),
        )
