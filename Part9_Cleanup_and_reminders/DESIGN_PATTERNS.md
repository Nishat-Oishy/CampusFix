# Design patterns in CampusFix

CampusFix uses **6 design patterns** from the CSE327 course. Each one is in its own file in
`campusfix/patterns/`, and every place that defines or uses a pattern is marked with the comment
`DESIGN PATTERN:`. In VS Code, press **Ctrl + Shift + F** and search for `DESIGN PATTERN` to see all of them.

| # | Pattern | Lecture | Problem it solves in CampusFix | Defined in | Used in |
| --- | --- | --- | --- | --- | --- |
| 1 | Strategy | 8 | Report lists need different orders, chosen at run time | `patterns/strategy.py` | admin "Sort by", department task lists, student lists |
| 2 | Observer | 9 | A status change must update the history **and** inform every affected student | `patterns/observer.py` | `ReportService` (facade); student dashboard |
| 3 | Factory Method | 11 | One `users` table, three kinds of user with different behaviour | `patterns/factory.py` | login (`auth.py`), session loading (`security.py`) |
| 4 | Facade | 12 | Report actions touch many subsystems; pages should call one method | `patterns/facade.py` | `student.py`, `department.py`, `admin.py` |
| 5 | Proxy | 15 | Report access rules and student privacy (NFR-11) must never be skipped | `patterns/proxy.py` | every report detail page and department action |
| 6 | Builder | 17 | Report search queries have many optional parts | `patterns/builder.py` | every report list |

The automated tests in `tests/test_design_patterns.py` show each pattern working (12 tests).

---

## 1. Strategy (Lecture 8)

**Problem.** Reports are listed in different orders: the admin picks *Newest*, *Oldest*, *Most students* or
*Last updated*; waiting tasks must show the oldest first; completed tasks the most recent first.
Without the pattern, every page would have its own `if sort == ...` chain.

**Solution.** Each ordering is a small class with the same method, `order_by()`. A page picks one strategy
at run time and hands it to the query builder, which uses it without knowing which one it got.
Adding a new order means adding one class.

| Role | Class |
| --- | --- |
| Strategy (interface) | `SortStrategy` |
| Concrete strategies | `NewestFirst`, `OldestFirst`, `MostStudentsFirst`, `RecentlyUpdatedFirst` |
| Context | `ReportQueryBuilder.sorted_by()` |

```mermaid
classDiagram
    class SortStrategy {
        +order_by()
    }
    SortStrategy <|-- NewestFirst
    SortStrategy <|-- OldestFirst
    SortStrategy <|-- MostStudentsFirst
    SortStrategy <|-- RecentlyUpdatedFirst
    ReportQueryBuilder o-- SortStrategy : uses
```

**Where:** `campusfix/patterns/strategy.py` (whole file). Chosen in `admin.py` (`reports()`, "Sort by"),
`department.py` (`tasks()`, `dashboard()`), `student.py` (`dashboard()`, `reports()`), and the "Sort by"
options in `templates/admin/reports.html` come from the strategy classes.

**Show it:** log in as admin → **All reports** → change **Sort by** to *Most students* → the report that
two students share moves to the top.

---

## 2. Observer (Lecture 9)

**Problem.** When a report is submitted, changes status or gets a note, two things must happen: the change is
saved in the status history (FR-17, FR-25), and the student who reported it **plus every student who
joined it** must be told (FR-11). New reactions (email, SMS) would otherwise mean editing the status code again.
Admin reminders show this: they needed a new reaction (tell the department), and it was added as one more
observer without changing the code that sends events.

**Solution.** `ReportSubject` keeps a list of observers. The facade sends one `ReportEvent` to the subject,
and every attached observer reacts in its own way.

| Role | Class |
| --- | --- |
| Subject | `ReportSubject` (`attach`, `detach`, `notify`) |
| Observer (interface) | `ReportObserver` (`update`) |
| Concrete observers | `StatusHistoryRecorder` (writes `work_updates`), `StudentNotifier` (tells students), `DepartmentNotifier` (tells the department about admin reminders) |
| Event | `ReportEvent` |

```mermaid
classDiagram
    class ReportSubject {
        +attach(observer)
        +detach(observer)
        +notify(event)
    }
    class ReportObserver {
        +update(event)
    }
    ReportSubject o-- "many" ReportObserver
    ReportObserver <|-- StatusHistoryRecorder
    ReportObserver <|-- StudentNotifier
    ReportObserver <|-- DepartmentNotifier
```

**Where:** `campusfix/patterns/observer.py` (whole file). Observers are attached in
`ReportService.__init__` (`patterns/facade.py`) and events are sent from `submit_report`, `add_note`,
`_change_status` and `send_reminder`. The `notifications` table was added for this pattern (`schema.sql`).

**Show it:** log in as `student2@northsouth.edu`, join CF-00001 → log in as the IT department, add a note
to CF-00001 → log in as both students: each sees **New updates on your reports** on the dashboard and a
**New update** badge in the report list. For reminders: log in as admin → Dashboard overview → **Send reminder**
next to a report in "Waiting too long" → log in as that department: the reminder is on its dashboard.

---

## 3. Factory Method (Lecture 11)

**Problem.** All accounts are in one `users` table, but a student, a department account and the admin
behave differently: different dashboard, and a department account must stop working when its
department is deactivated.

**Solution.** `UserFactory.create(row)` reads the role and builds the matching object. These are the
classes of the proposal's class diagram: `User`, `Student`, `DepartmentUser`, `Admin`.

| Role | Class |
| --- | --- |
| Product | `User` |
| Concrete products | `Student`, `DepartmentUser`, `Admin` |
| Factory | `UserFactory.create()` |

```mermaid
classDiagram
    class User {
        +check_password()
        +can_log_in()
        +home_endpoint
    }
    User <|-- Student
    User <|-- DepartmentUser
    User <|-- Admin
    UserFactory ..> User : creates
    class UserFactory {
        +create(row) User
    }
```

**Where:** `campusfix/patterns/factory.py`. Used in `auth.py` (`login()`) and `security.py` (`load_user()`).
After login, every page receives `g.user` as one of these objects.

**Show it:** log in with each tab: each user lands on a different dashboard. Deactivate a new department
under **Manage departments**: its account can no longer log in (`DepartmentUser.can_log_in()`).

---

## 4. Facade (Lecture 12)

**Problem.** Submitting or updating a report involves form validation, category routing, the database, the
duplicate lookup, the access proxy, the status history and the notifications. Pages that called all of these
directly would be long and tightly coupled to every part.

**Solution.** `ReportService` is one simple front door. A page calls one method and the facade coordinates
the subsystems.

| Role | Class or module |
| --- | --- |
| Facade | `ReportService` (`submit_report`, `join_report`, `start_work`, `complete_work`, `add_note`, `send_reminder`, `report_for`, ...) |
| Subsystems | `validate_report_form`, `route_category`, `find_similar` (`services.py`); `ReportRepository`, `ReportAccessProxy`; `ReportSubject` and observers; the database |
| Clients | `student.py`, `department.py`, `admin.py` |

```mermaid
classDiagram
    class ReportService {
        +submit_report(student, form)
        +join_report(report_id, student)
        +start_work(user, report, note)
        +complete_work(user, report, note)
        +add_note(user, report, note)
        +report_for(user, report_id)
    }
    ReportService --> ReportAccessProxy
    ReportService --> ReportSubject
    ReportService ..> validate_report_form
    ReportService ..> route_category
```

**Where:** `campusfix/patterns/facade.py`. Called from `student.py` (`new_report`, `follow`, `unfollow`,
`report_detail`), `department.py` (`start`, `complete`, `note`, `task_detail`) and `admin.py` (`report_detail`).

**Show it:** in `student.py`, `new_report()` submits a report with one line,
`service.submit_report(g.user, form)`. Behind that line the report is validated, routed, saved and
recorded in the history.

---

## 5. Proxy: protection proxy (Lecture 15)

**Problem.** One report is opened by three kinds of users with different rights. A student may only open a
report they submitted or joined; a department only reports routed to it, and it must never see who reported
it (NFR-11); the admin sees everything. One forgotten check in one page would leak data.

**Solution.** Pages never read a report straight from the repository. They ask `ReportAccessProxy`, which has
the same `get()` method, checks the rights, removes the student's identity for departments, and only then
returns the report.

| Role | Class |
| --- | --- |
| Subject | the `get(report_id)` interface |
| Real subject | `ReportRepository` |
| Proxy | `ReportAccessProxy` |

```mermaid
classDiagram
    class ReportRepository {
        +get(report_id)
    }
    class ReportAccessProxy {
        -user
        +get(report_id)
    }
    ReportAccessProxy --> ReportRepository : checks, then calls
```

**Where:** `campusfix/patterns/proxy.py`. Used through `ReportService.report_for()` in
`student.py` (`report_detail`), `department.py` (`own_task`) and `admin.py` (`report_detail`).

**Show it:** log in as the Cleaning department and open `/department/tasks/1` (an IT report): **403**.
Log in as the IT department and open the same task: the reporter appears as "Hidden for privacy".
The admin's page for the same report shows the student's name, ID and email.

---

## 6. Builder (Lecture 17)

**Problem.** Report lists need an SQL query with many optional parts: whose reports, status, department,
search text, order, and whether student identity columns may be included. Writing that SQL by
hand in each page repeats code and invites mistakes.

**Solution.** `ReportQueryBuilder` collects the parts one call at a time; `build()` returns the finished
`ReportQuery` (page query, count query and values).

| Role | Class |
| --- | --- |
| Builder | `ReportQueryBuilder` |
| Product | `ReportQuery` |
| Director | the list pages in `student.py`, `department.py`, `admin.py` |

```python
query = (ReportQueryBuilder()
         .with_student_identity()
         .with_status(status)
         .in_department(dept)
         .matching(query_text, include_student=True)
         .sorted_by(strategy)
         .build())
```

**Where:** `campusfix/patterns/builder.py`. Used in `admin.py` (`reports`, `department_reports`),
`department.py` (`dashboard`, `tasks`) and `student.py` (`dashboard`, `reports`).

**Show it:** admin → **All reports** → combine a status, a department and a search word: each filter is one
builder step. The department's `for_department()` step only selects columns without student identity.

---

## Why not the other patterns from the course?

| Pattern | Reason it is not used |
| --- | --- |
| Singleton | Flask already creates one application, and each request needs its own database connection; a single shared connection would break this and the tests. |
| Abstract Factory | There is only one family of objects (users); the Factory Method covers it. |
| Adapter | CampusFix does not connect to any outside system with a different interface yet. It would fit an email or SMS service (see suggestions). |
| Composite | There is no tree structure of objects in the system. |
| Decorator | `@role_required` in `security.py` wraps every page function to add the login and role check, which is the same idea applied to Python functions. It was not counted among the six. |
