# -*- coding: utf-8 -*-
"""CLI: reset a user's password.

Usage:  python reset_password.py <username> <new_password>
Example: python reset_password.py admin MyNewSecret-1
"""
import sys

from werkzeug.security import generate_password_hash

from app import create_app, execute, query_one


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    username, new_password = sys.argv[1], sys.argv[2]
    if len(new_password) < 4:
        print("Password must be at least 4 characters.")
        sys.exit(1)
    app = create_app()
    with app.app_context():
        user = query_one("SELECT * FROM users WHERE username = ?", (username,))
        if user is None:
            print("User %r not found." % username)
            sys.exit(1)
        execute("UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(new_password), user["id"]))
        print("Password for %r reset successfully." % username)


if __name__ == "__main__":
    main()
