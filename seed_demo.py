# -*- coding: utf-8 -*-
"""Demo data seeder - OFF by default.

Run explicitly:   python seed_demo.py --yes
Creates 3 Persian-named members and a few tasks with Jalali due dates.
"""
import sys
from datetime import timedelta

from app import create_app, execute, now_iso, query_one
from werkzeug.security import generate_password_hash
import jalali

DEMO_MEMBERS = [
    ("ali.rezaei", "علی رضایی", "ali1234"),
    ("sara.karimi", "سارا کریمی", "sara1234"),
    ("m.ahmadi", "مهدی احمدی‌زاده", "mehdi1234"),
]

DEMO_TASKS = [
    ("طراحی صفحه ورود جدید", "طراحی UI صفحه ورود با پشتیبانی RTL و حالت تاریک.", "high", 3, 0),
    ("رفع باگ نیم‌فاصله در جستجو", "جستجوی «هاکی» باید «هاكی» و «هاکی» را پیدا کند.", "critical", 1, 1),
    ("استقرار نسخه ۲.۵ روی سرور", "استقرار روی سرور داخلی + پشتیبان‌گیری دیتابیس.", "medium", 7, 2),
    ("نوشتن مستندات API", "مستندات فارسی برای APIهای داخلی.", "low", 14, None),
    ("بازطراحی داشبورد مدیر", "کارت‌های خلاصه + فیلترها + جستجو.", "medium", -2, 1),
]


def seed(app):
    with app.app_context():
        members = {}
        for username, display, password in DEMO_MEMBERS:
            if not query_one("SELECT id FROM users WHERE username=?", (username,)):
                execute(
                    "INSERT INTO users (username, display_name, password_hash,"
                    " role, is_active, created_at) VALUES (?,?,?,?,1,?)",
                    (username, display, generate_password_hash(password),
                     "member", now_iso()))
            members[username] = query_one(
                "SELECT id FROM users WHERE username=?", (username,))["id"]
        admin_id = query_one(
            "SELECT id FROM users WHERE username='admin'")["id"]
        created = 0
        for title, desc, prio, days, mkey in DEMO_TASKS:
            if query_one("SELECT id FROM tasks WHERE title=?", (title,)):
                continue
            due = (jalali.tehran_now().date() + timedelta(days=days)).isoformat()
            assigned = members[DEMO_MEMBERS[mkey][0]] if mkey is not None else None
            cur = execute(
                "INSERT INTO tasks (title, description, priority, status,"
                " due_date, assigned_to, created_by, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (title, desc, prio, "todo", due, assigned, admin_id,
                 now_iso(), now_iso()))
            execute("INSERT INTO task_updates (task_id, author_id, kind, body,"
                    " created_at) VALUES (?,?,?,?,?)",
                    (cur.lastrowid, admin_id, "created", title, now_iso()))
            if assigned:
                assignee_name = query_one(
                    "SELECT display_name FROM users WHERE id=?",
                    (assigned,))["display_name"]
                execute("INSERT INTO task_updates (task_id, author_id, kind,"
                        " body, created_at) VALUES (?,?,?,?,?)",
                        (cur.lastrowid, admin_id, "assigned",
                         assignee_name, now_iso()))
            created += 1
        print("Demo data seeded: %d members, %d tasks." %
              (len(DEMO_MEMBERS), created))
        print("Member logins: ali.rezaei/ali1234  sara.karimi/sara1234"
              "  m.ahmadi/mehdi1234")


if __name__ == "__main__":
    if "--yes" not in sys.argv:
        print("This will add demo members/tasks to the database.")
        print("Run with --yes to confirm:  python seed_demo.py --yes")
        sys.exit(0)
    seed(create_app())
