"""Create (or reset) the CampusFix database.

    python init_db.py            fresh database with the admin and department accounts
    python init_db.py --demo     same, plus two demo students and sample reports
    python init_db.py --demo --yes   skip the "are you sure" question

Warning: this deletes every report and account already in the database.
"""
import argparse

from campusfix import create_app
from campusfix.db import (ADMIN_EMAIL, ADMIN_PASSWORD, DEMO_STUDENT_PASSWORD, DEPARTMENT_PASSWORD, DEPARTMENTS,
                          get_db, reset_database)


def main():
    parser = argparse.ArgumentParser(description="Create or reset the CampusFix database.")
    parser.add_argument("--demo", action="store_true", help="add demo students and sample reports")
    parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    args = parser.parse_args()

    # create_app() makes an empty database (admin and department accounts only) if
    # none exists, so only ask when the database already holds students or reports.
    app = create_app()
    with app.app_context():
        path = app.config["DATABASE"]
        has_data = get_db().execute(
            "SELECT (SELECT COUNT(*) FROM reports) + (SELECT COUNT(*) FROM users WHERE role = 'student')"
        ).fetchone()[0] > 0
        if has_data and not args.yes:
            answer = input("The database already has students or reports. This deletes all of them.\n"
                           "Type yes to continue: ")
            if answer.strip().lower() != "yes":
                print("Nothing changed.")
                return
        reset_database(demo=args.demo)

    print("Database ready:", path)
    print("\nLog in with these accounts (choose the matching tab on the login page):")
    print(f"  Admin       {ADMIN_EMAIL:<28} {ADMIN_PASSWORD}")
    for name, _, email, _, _ in DEPARTMENTS:
        print(f"  Department  {email:<28} {DEPARTMENT_PASSWORD}   ({name})")
    if args.demo:
        print(f"  Student     {'student@northsouth.edu':<28} {DEMO_STUDENT_PASSWORD}")
        print(f"  Student     {'student2@northsouth.edu':<28} {DEMO_STUDENT_PASSWORD}")


if __name__ == "__main__":
    main()
