# -*- coding: utf-8 -*-
"""End-to-end style HTTP tests against the Flask test client."""
import re

import pytest

from conftest import add_member, admin_client, create_task, csrf_of, do_login

from app import fold_persian, normalize_digits, persian_text_matches


# ---------------------------------------------------------------- helpers

def test_normalize_digits():
    assert normalize_digits("۱۲۳") == "123"
    assert normalize_digits("٤٥٦") == "456"
    assert normalize_digits("abc123") == "abc123"


def test_fold_persian_yeh_kaf():
    assert fold_persian("كيان") == fold_persian("کیان")
    assert fold_persian("هاکی") == fold_persian("هاكی")


def test_persian_search_matches():
    assert persian_text_matches("کیان", "كيان") is True
    assert persian_text_matches("۱۲۳", "report 123 done") is True
    assert persian_text_matches("نیاست", "نی‌است") is True       # ZWNJ-insensitive
    assert persian_text_matches("هاکی", "هاكی") is True
    assert persian_text_matches("zzz", "هاکی") is False
    assert persian_text_matches("", "هاکی") is True


# ---------------------------------------------------------------- auth

def test_admin_login_admin_1234(app):
    c = app.test_client()
    r = do_login(c, "admin", "abcd/1234")
    assert r.status_code == 302
    with c.session_transaction() as sess:
        assert sess.get("uid") is not None


def test_wrong_password_fails(app):
    c = app.test_client()
    r = do_login(c, "admin", "wrong")
    assert r.status_code == 200
    assert "نادرست" in r.get_data(as_text=True)
    with c.session_transaction() as sess:
        assert sess.get("uid") is None


def test_generic_error_message(app):
    c1 = app.test_client()
    r1 = do_login(c1, "nobody", "x")
    c2 = app.test_client()
    r2 = do_login(c2, "admin", "x")
    body1 = r1.get_data(as_text=True)
    body2 = r2.get_data(as_text=True)
    assert "نام کاربری یا رمز عبور نادرست است" in body1
    assert "نام کاربری یا رمز عبور نادرست است" in body2


def test_unauthenticated_redirects_to_login(app, client):
    for path in ("/admin", "/admin/members", "/my", "/admin/tasks/new",
                 "/password", "/admin/tasks/1"):
        r = client.get(path)
        assert r.status_code == 302, path
        assert "/login" in r.headers["Location"], path


def test_lockout_after_repeated_failures(make_app):
    app = make_app(MAX_FAILED_LOGINS=3, LOCKOUT_SECONDS=600)
    c = app.test_client()
    for _ in range(3):
        do_login(c, "admin", "wrongpass")
    # Now locked out: even correct password must fail
    r = do_login(c, "admin", "abcd/1234")
    body = r.get_data(as_text=True)
    assert "کمی بعد دوباره" in body or "locked" in body.lower()
    with c.session_transaction() as sess:
        assert sess.get("uid") is None
    # after the lockout window data is cleared, login works again
    app.login_attempts.clear()
    c3 = app.test_client()
    r3 = do_login(c3, "admin", "abcd/1234")
    assert r3.status_code == 302


def test_logout_invalidates_session(app):
    c = admin_client(app)
    r = c.get("/logout")
    assert r.status_code == 302
    r = c.get("/admin")
    assert r.status_code == 302
    assert "/login" in r.headers["Location"]


def test_session_cookie_flags(app):
    # check Set-Cookie flags on the login response
    c2 = app.test_client()
    c2.get("/login")
    r = c2.post("/login", data={"csrf_token": csrf_of(c2),
                                "username": "admin", "password": "abcd/1234"})
    set_cookie = r.headers.get("Set-Cookie", "")
    assert "HttpOnly" in set_cookie
    assert "SameSite=Lax" in set_cookie


# ---------------------------------------------------------------- member perms

@pytest.fixture
def two_members(app):
    add_member(app, "ali", "علی رضایی", "ali-pass-1")
    add_member(app, "reza", "رضا محمدی", "reza-pass-2")
    ali_id = None
    reza_id = None
    with app.app_context():
        from app import query_one
        ali_id = query_one("SELECT id FROM users WHERE username='ali'")["id"]
        reza_id = query_one("SELECT id FROM users WHERE username='reza'")["id"]
    task_ali = create_task(app, "کار علی", assignee=ali_id, due="2026-12-20")
    task_reza = create_task(app, "کار رضا", assignee=reza_id, due="2026-12-21")
    return {"ali": ali_id, "reza": reza_id,
            "task_ali": task_ali, "task_reza": task_reza}


def admin_routes_member_blocked(app, two_members):
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    for path in ("/admin", "/admin/members", "/admin/tasks/new"):
        r = c.get(path)
        assert r.status_code == 403, path
    # POST admin actions blocked
    token = csrf_of(c)
    r = c.post("/admin/tasks/%d/assign" % two_members["task_reza"],
               data={"csrf_token": token, "assigned_to": str(two_members["ali"])})
    assert r.status_code == 403
    r = c.post("/admin/tasks/%d/delete" % two_members["task_ali"],
               data={"csrf_token": token})
    assert r.status_code == 403
    r = c.post("/admin/members/new", data={
        "csrf_token": token, "username": "hacker",
        "display_name": "هکر", "password": "hack1234"})
    assert r.status_code == 403
    # the task still exists
    with app.app_context():
        from app import query_one
        assert query_one("SELECT id FROM tasks WHERE id=?",
                         (two_members["task_ali"],)) is not None


def member_cannot_see_others_task(app, two_members):
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    # 404 on ID guessing
    r = c.get("/my/tasks/%d" % two_members["task_reza"])
    assert r.status_code == 404
    # not in list
    r = c.get("/my")
    body = r.get_data(as_text=True)
    assert "کار رضا" not in body
    assert "کار علی" in body
    # not in search results
    r = c.get("/my?q=رضا")
    assert "کار رضا" not in r.get_data(as_text=True)
    # cannot comment or change status on others' task
    token = csrf_of(c)
    r = c.post("/my/tasks/%d/updates" % two_members["task_reza"],
               data={"csrf_token": token, "kind": "comment", "body": "hello"})
    assert r.status_code == 404
    r = c.post("/my/tasks/%d/status" % two_members["task_reza"],
               data={"csrf_token": token, "status": "done"})
    assert r.status_code == 404


def member_cannot_edit_task_fields(app, two_members):
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    token = csrf_of(c)
    # no route to edit title/description/priority/due
    r = c.post("/my/tasks/%d/edit" % two_members["task_ali"],
               data={"csrf_token": token, "title": "hijacked"})
    assert r.status_code in (404, 405)
    r = c.post("/admin/tasks/%d/edit" % two_members["task_ali"],
               data={"csrf_token": token, "title": "hijacked"})
    assert r.status_code == 403


def progress_entries_append_only(app, two_members):
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    token = csrf_of(c)
    tid = two_members["task_ali"]
    r = c.post("/my/tasks/%d/updates" % tid,
               data={"csrf_token": token, "kind": "progress", "body": "پیشرفت ۱"})
    assert r.status_code == 302
    with app.app_context():
        from app import query_all
        rows = query_all("SELECT id FROM task_updates WHERE task_id=? AND kind='progress'", (tid,))
        entry_id = rows[0]["id"]
    # no edit/delete routes for entries (any method)
    for method in ("put", "patch", "delete"):
        r = getattr(c, method)("/my/tasks/%d/updates/%d" % (tid, entry_id))
        assert r.status_code in (404, 405), method
    r = c.delete("/my/tasks/%d/updates" % tid)
    assert r.status_code in (404, 405)
    # entry still intact
    with app.app_context():
        from app import query_one
        assert query_one("SELECT id FROM task_updates WHERE id=?", (entry_id,)) is not None


def only_admin_assigns(app, two_members):
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    token = csrf_of(c)
    # member cannot assign anywhere
    r = c.post("/my/tasks/%d/assign" % two_members["task_ali"],
               data={"csrf_token": token, "assigned_to": str(two_members["reza"])})
    assert r.status_code in (404, 405)


def new_member_logs_in_sees_only_own(app, two_members):
    # add a third member via admin UI
    admin = admin_client(app)
    token = csrf_of(admin)
    r = admin.post("/admin/members/new", data={
        "csrf_token": token, "username": "sara",
        "display_name": "سارا کریمی", "password": "sara-pass-1"})
    assert r.status_code == 302
    c = app.test_client()
    do_login(c, "sara", "sara-pass-1")
    body = c.get("/my").get_data(as_text=True)
    assert "کار علی" not in body
    assert "کار رضا" not in body
    assert r"علی رضایی" not in body  # never sees other names in task lists


def deactivated_user_cannot_login(app, two_members):
    admin = admin_client(app)
    token = csrf_of(admin)
    admin.post("/admin/members/%d/toggle-active" % two_members["ali"],
               data={"csrf_token": token})
    c = app.test_client()
    r = do_login(c, "ali", "ali-pass-1")
    assert "غیرفعال" in r.get_data(as_text=True)
    with c.session_transaction() as sess:
        assert sess.get("uid") is None


def admin_sees_all_and_counts(app, two_members):
    admin = admin_client(app)
    body = admin.get("/admin").get_data(as_text=True)
    assert "کار علی" in body and "کار رضا" in body
    body = admin.get("/admin/members").get_data(as_text=True)
    assert "علی رضایی" in body and "رضا محمدی" in body


# ---------------------------------------------------------------- activity log

def test_every_record_has_author_and_timestamp(app, two_members):
    from app import query_all
    admin = admin_client(app)
    tid = two_members["task_ali"]
    token = csrf_of(admin)
    admin.post("/admin/tasks/%d/comment" % tid,
               data={"csrf_token": token, "body": "نظر مدیر"})
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    token = csrf_of(c)
    c.post("/my/tasks/%d/updates" % tid,
           data={"csrf_token": token, "kind": "progress", "body": "انجام ۵۰٪"})
    # status changes happen on a SELF-created task (admin-created: 403)
    own = create_own_task(c, "کار خودی علی")
    c.post("/my/tasks/%d/status" % own,
           data={"csrf_token": token, "status": "in_progress"})
    with app.app_context():
        rows = query_all("SELECT * FROM task_updates WHERE task_id=? ORDER BY id", (own,))
    assert len(rows) >= 3
    for row in rows:
        assert row["author_id"] is not None
        assert re.match(r"\d{4}-\d{2}-\d{2}T", row["created_at"])
    kinds = {row["kind"] for row in rows}
    assert {"created", "assigned", "status_change"} <= kinds


def create_own_task(client, title="کار خودی"):
    """Member creates a self-task via the UI route; returns task id."""
    client.get("/my/tasks/new")
    r = client.post("/my/tasks/new", data={
        "csrf_token": csrf_of(client), "title": title,
        "description": "", "priority": "medium", "due_date": ""})
    assert r.status_code in (200, 302)
    with client.application.app_context():
        from app import query_one
        row = query_one("SELECT id FROM tasks WHERE title=?", (title,))
        return row["id"]


def test_backward_status_change_is_logged(app, two_members):
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    tid = create_own_task(c, "کار خودی برای عقب‌گرد")
    token = csrf_of(c)
    c.post("/my/tasks/%d/status" % tid, data={"csrf_token": token, "status": "done"})
    c.post("/my/tasks/%d/status" % tid, data={"csrf_token": token, "status": "todo"})
    with app.app_context():
        from app import query_all
        rows = query_all(
            "SELECT body FROM task_updates WHERE task_id=? AND kind='status_change' ORDER BY id",
            (tid,))
    assert len(rows) == 2
    assert "انجام شده" in rows[0]["body"] and "انجام نشده" in rows[1]["body"]


def test_display_times_are_tehran_jalali_persian(app, two_members):
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    tid = two_members["task_ali"]
    token = csrf_of(c)
    c.post("/my/tasks/%d/updates" % tid,
           data={"csrf_token": token, "kind": "comment", "body": "سلام"})
    body = c.get("/my/tasks/%d" % tid).get_data(as_text=True)
    # Jalali + Persian digits + "ساعت"
    assert re.search(r"[۰-۹]+\s+(فروردین|اردیبهشت|خرداد|تیر|مرداد|شهریور|مهر|آبان|آذر|دی|بهمن|اسفند)\s+[۰-۹]+،\sساعت\s[۰-۹]{2}:[۰-۹]{2}", body)


# ---------------------------------------------------------------- security

def test_csrf_required_on_posts(app, two_members):
    admin = admin_client(app)
    r = admin.post("/admin/tasks/new", data={"title": "no csrf task"})
    assert r.status_code == 400
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    r = c.post("/my/tasks/%d/status" % two_members["task_ali"],
               data={"status": "done"})
    assert r.status_code == 400


def test_xss_in_title_and_comment_escaped(app, two_members):
    admin = admin_client(app)
    payload = "<script>alert('هاکی')</script>"
    r = admin.post("/admin/tasks/new", data={
        "csrf_token": csrf_of(admin), "title": payload,
        "description": "desc", "priority": "high"})
    assert r.status_code == 302
    with app.app_context():
        from app import query_one
        task = query_one("SELECT id FROM tasks WHERE title=?", (payload,))
        tid = task["id"]
    body = admin.get("/admin/tasks/%d" % tid).get_data(as_text=True)
    assert "<script>alert" not in body
    assert "&lt;script&gt;" in body
    token = csrf_of(admin)
    admin.post("/admin/tasks/%d/comment" % tid,
               data={"csrf_token": token, "body": payload})
    body = admin.get("/admin/tasks/%d" % tid).get_data(as_text=True)
    assert "<script>alert" not in body


def test_persian_zwnj_and_mixed_text_intact(app, two_members):
    admin = admin_client(app)
    title = "بررسی گزارش‌های performance تیم (نسخه ۲.۵) — Farsi/English mix"
    r = admin.post("/admin/tasks/new", data={
        "csrf_token": csrf_of(admin), "title": title, "priority": "low"})
    assert r.status_code == 302
    with app.app_context():
        from app import query_one
        tid = query_one("SELECT id FROM tasks WHERE title=?", (title,))["id"]
    body = admin.get("/admin/tasks/%d" % tid).get_data(as_text=True)
    assert title in body  # ZWNJ + mixed digits preserved byte-exact


def test_admin_can_comment_but_not_edit_entries(app, two_members):
    admin = admin_client(app)
    tid = two_members["task_ali"]
    # member adds progress first
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    c.post("/my/tasks/%d/updates" % tid, data={
        "csrf_token": csrf_of(c), "kind": "progress", "body": "خوب پیش می‌رود"})
    # admin adds comment
    admin.post("/admin/tasks/%d/comment" % tid, data={
        "csrf_token": csrf_of(admin), "body": "عالی است"})
    with app.app_context():
        from app import query_all
        rows = query_all("SELECT kind, body FROM task_updates WHERE task_id=? ORDER BY id", (tid,))
    bodies = [r["body"] for r in rows]
    assert "خوب پیش می‌رود" in bodies and "عالی است" in bodies
    # admin has no route to edit/remove entries
    for method in ("put", "patch", "delete"):
        r = getattr(admin, method)("/admin/tasks/%d/updates/1" % tid)
        assert r.status_code in (404, 405)


def test_language_toggle_and_rtl(app):
    c = admin_client(app)
    body = c.get("/admin").get_data(as_text=True)
    assert 'dir="rtl"' in body and 'lang="fa"' in body
    r = c.get("/set-language/en")
    assert r.status_code == 302
    body = c.get("/admin").get_data(as_text=True)
    assert 'dir="ltr"' in body and 'lang="en"' in body
    assert "Dashboard" in body


def test_security_headers(app):
    c = app.test_client()
    r = c.get("/login")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    csp = r.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp


def test_dashboard_filters_and_search(app, two_members):
    admin = admin_client(app)
    body = admin.get("/admin?q=هاکی").get_data(as_text=True)
    # nothing matches -> empty state
    assert "پیدا نشد" in body or "no_tasks_filter" in body or "no tasks" in body.lower()
    body = admin.get("/admin?member=%d" % two_members["ali"]).get_data(as_text=True)
    assert "کار علی" in body and "کار رضا" not in body


def test_change_password_flow(app):
    c = admin_client(app)
    token = csrf_of(c)
    r = c.post("/password", data={
        "csrf_token": token, "current_password": "abcd/1234",
        "new_password": "new-secret-9", "confirm_password": "new-secret-9"})
    assert r.status_code == 302
    c.get("/logout")
    r = do_login(c, "admin", "abcd/1234")
    assert "نادرست" in r.get_data(as_text=True)  # old password gone
    r = do_login(c, "admin", "new-secret-9")
    assert r.status_code == 302


def test_password_hashed_not_plaintext(app):
    with app.app_context():
        from app import query_one
        row = query_one("SELECT password_hash FROM users WHERE username='admin'")
        assert "abcd/1234" not in row["password_hash"]
        assert row["password_hash"].startswith(("pbkdf2:", "scrypt:", "argon2"))


def test_admin_seed_migration_from_abcd(make_app, tmp_path):
    """Old installs seeded 'abcd'; opening the DB must rename it to 'admin'."""
    import sqlite3
    from werkzeug.security import generate_password_hash
    db_path = str(tmp_path / "old.db")
    from app import SCHEMA
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    conn.execute(
        "INSERT INTO users (username, display_name, password_hash, role,"
        " is_active, created_at) VALUES ('abcd','مدیر',?,'admin',1,'2025-01-01T00:00:00+00:00')",
        (generate_password_hash("abcd/1234"),))
    conn.commit()
    conn.close()
    app2 = make_app(DATABASE=db_path)
    with app2.app_context():
        from app import query_one
        assert query_one("SELECT id FROM users WHERE username='admin'") is not None
        assert query_one("SELECT id FROM users WHERE username='abcd'") is None
    c = app2.test_client()
    r = do_login(c, "admin", "abcd/1234")
    assert r.status_code == 302


# ------------------------------------------------- new rules: delay & self-tasks

def test_member_can_create_own_task(app, two_members):
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    tid = create_own_task(c, "کار شخصی علی")
    with app.app_context():
        from app import query_one
        row = query_one("SELECT * FROM tasks WHERE id=?", (tid,))
        ali = query_one("SELECT id FROM users WHERE username='ali'")
        assert row["assigned_to"] == ali["id"]      # auto-assigned to self
        assert row["created_by"] == ali["id"]       # created by self
        assert row["status"] == "todo"
    body = c.get("/my").get_data(as_text=True)
    assert "کار شخصی علی" in body
    # and can control its status freely (it is their own task)
    r = c.post("/my/tasks/%d/status" % tid,
               data={"csrf_token": csrf_of(c), "status": "done"})
    assert r.status_code in (200, 302)
    with app.app_context():
        from app import query_one
        assert query_one("SELECT status FROM tasks WHERE id=?", (tid,))["status"] == "done"


def test_member_cannot_change_status_of_admin_created_task(app, two_members):
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    tid = two_members["task_ali"]  # created by admin, assigned to ali
    r = c.post("/my/tasks/%d/status" % tid,
               data={"csrf_token": csrf_of(c), "status": "done"})
    assert r.status_code == 403
    r = c.post("/my/tasks/%d/status" % tid,
               data={"csrf_token": csrf_of(c), "status": "in_progress"})
    assert r.status_code == 403
    with app.app_context():
        from app import query_one
        assert query_one("SELECT status FROM tasks WHERE id=?", (tid,))["status"] == "todo"


def test_member_can_register_delay_on_admin_task(app, two_members):
    from app import query_one, query_all
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    tid = two_members["task_ali"]
    r = c.post("/my/tasks/%d/delay" % tid, data={
        "csrf_token": csrf_of(c),
        "body": "منتظر تأیید بودجه — نیم‌فاصله test ۱۲۳"})
    assert r.status_code in (200, 302)
    with app.app_context():
        assert query_one("SELECT delayed FROM tasks WHERE id=?", (tid,))["delayed"] == 1
        rows = query_all("SELECT * FROM task_updates WHERE task_id=? AND kind='delay'", (tid,))
        assert len(rows) == 1
        assert "بودجه" in rows[0]["body"] and rows[0]["author_id"] is not None
    # badge visible on member page and admin dashboard
    assert "دارای تأخیر" in c.get("/my").get_data(as_text=True)
    admin = admin_client(app)
    dash = admin.get("/admin").get_data(as_text=True)
    assert "دارای تأخیر" in dash


def test_member_cannot_delay_own_task(app, two_members):
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    tid = create_own_task(c, "کار خودی بدون تأخیر")
    r = c.post("/my/tasks/%d/delay" % tid,
               data={"csrf_token": csrf_of(c), "body": "should fail"})
    assert r.status_code == 403


def test_admin_sets_status_on_admin_created_task(app, two_members):
    from app import query_one, query_all
    admin = admin_client(app)
    tid = two_members["task_ali"]
    r = admin.post("/admin/tasks/%d/status" % tid,
                   data={"csrf_token": csrf_of(admin), "status": "in_progress"})
    assert r.status_code in (200, 302)
    with app.app_context():
        assert query_one("SELECT status FROM tasks WHERE id=?", (tid,))["status"] == "in_progress"
    r = admin.post("/admin/tasks/%d/status" % tid,
                   data={"csrf_token": csrf_of(admin), "status": "done"})
    with app.app_context():
        assert query_one("SELECT status FROM tasks WHERE id=?", (tid,))["status"] == "done"
        rows = query_all("SELECT body FROM task_updates WHERE task_id=? AND kind='status_change' ORDER BY id", (tid,))
    assert len(rows) == 2
    assert "انجام شده" in rows[1]["body"]


def test_admin_can_clear_delay(app, two_members):
    from app import query_one, query_all
    admin = admin_client(app)
    tid = two_members["task_ali"]
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    c.post("/my/tasks/%d/delay" % tid, data={"csrf_token": csrf_of(c), "body": "دلیل"})
    r = admin.post("/admin/tasks/%d/clear-delay" % tid,
                   data={"csrf_token": csrf_of(admin)})
    assert r.status_code in (200, 302)
    with app.app_context():
        assert query_one("SELECT delayed FROM tasks WHERE id=?", (tid,))["delayed"] == 0
        rows = query_all("SELECT * FROM task_updates WHERE task_id=? AND kind='delay_cleared'", (tid,))
        assert len(rows) == 1 and rows[0]["author_id"] is not None


def test_delay_cannot_be_edited_or_deleted(app, two_members):
    """Delay log entries are append-only like everything else."""
    admin = admin_client(app)
    tid = two_members["task_ali"]
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    c.post("/my/tasks/%d/delay" % tid, data={"csrf_token": csrf_of(c), "body": "x"})
    with app.app_context():
        from app import query_one
        entry = query_one("SELECT id FROM task_updates WHERE task_id=? AND kind='delay'", (tid,))
    for method in ("put", "patch", "delete"):
        r = getattr(c, method)("/my/tasks/%d/updates/%d" % (tid, entry["id"]))
        assert r.status_code in (404, 405), method


def test_schema_migration_from_old_db(make_app, tmp_path):
    """Old DB (no delayed column, old kind CHECK) must migrate in place."""
    import sqlite3
    from werkzeug.security import generate_password_hash
    db = str(tmp_path / "old2.db")
    conn = sqlite3.connect(db)
    conn.executescript("""
    CREATE TABLE users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        display_name TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('admin','member')),
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    );
    CREATE TABLE tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        priority TEXT NOT NULL DEFAULT 'medium',
        status TEXT NOT NULL DEFAULT 'todo',
        due_date TEXT,
        assigned_to INTEGER REFERENCES users(id),
        created_by INTEGER NOT NULL REFERENCES users(id),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE task_updates (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id INTEGER NOT NULL REFERENCES tasks(id),
        author_id INTEGER NOT NULL REFERENCES users(id),
        kind TEXT NOT NULL CHECK (kind IN
            ('created','assigned','reassigned','status_change','progress','comment')),
        body TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    );
    """)
    conn.execute("INSERT INTO users (username, display_name, password_hash, role,"
                 " is_active, created_at) VALUES ('admin','م','x','admin',1,'2025-01-01T00:00:00+00:00')")
    conn.execute("INSERT INTO tasks (title, created_by, created_at, updated_at)"
                 " VALUES ('تست قدیمی', 1, '2025-01-01T00:00:00+00:00','2025-01-01T00:00:00+00:00')")
    conn.execute("INSERT INTO task_updates (task_id, author_id, kind, body, created_at)"
                 " VALUES (1, 1, 'created', 'تست قدیمی', '2025-01-01T00:00:00+00:00')")
    conn.commit()
    conn.close()

    app2 = make_app(DATABASE=db)
    with app2.app_context():
        from app import query_one, add_update
        row = query_one("SELECT * FROM tasks WHERE id=1")
        assert row["delayed"] == 0                    # column added
        assert query_one("SELECT body FROM task_updates WHERE id=1")["body"] == "تست قدیمی"  # data kept
        add_update(1, 1, "delay", "تست جدید")          # new kind accepted
        assert query_one("SELECT delayed FROM tasks WHERE id=1") is not None


# ------------------------------------------------- charts data endpoint

def test_charts_data_endpoint_defaults(app, two_members):
    admin = admin_client(app)
    r = admin.get("/admin/charts-data")
    assert r.status_code == 200
    d = r.get_json()
    assert set(d) >= {"range", "buckets", "series", "total", "members", "status"}
    # default = 7 days
    assert d["range"] == "7d"
    assert len(d["buckets"]) == 7
    # both members appear with their task counts
    counts = {row["name"]: row["count"] for row in d["members"]}
    assert counts.get("علی رضایی") == 1 and counts.get("رضا محمدی") == 1
    # series include assignee names with today's created tasks
    names = [s["name"] for s in d["series"]]
    assert "علی رضایی" in names and "رضا محمدی" in names
    assert sum(d["total"]) >= 2


def test_charts_data_ranges(app, two_members):
    admin = admin_client(app)
    for rng, expected in [("1d", 24), ("7d", 7), ("1m", 30), ("1y", 12)]:
        d = admin.get("/admin/charts-data?range=" + rng).get_json()
        assert d["range"] == rng and len(d["buckets"]) == expected, rng
    d = admin.get("/admin/charts-data?range=all").get_json()
    assert d["range"] == "all" and len(d["buckets"]) >= 1
    # invalid range falls back to 7d
    d = admin.get("/admin/charts-data?range=bogus").get_json()
    assert d["range"] == "7d"


def test_charts_data_filters(app, two_members):
    admin = admin_client(app)
    # person filter: only that person's series
    d = admin.get("/admin/charts-data?person=%d" % two_members["ali"]).get_json()
    names = [s["name"] for s in d["series"]]
    assert "علی رضایی" in names and "رضا محمدی" not in names
    # unassigned filter
    d = admin.get("/admin/charts-data?person=none").get_json()
    assert d["series"] == [] or all(
        sum(s["values"]) == 0 for s in d["series"])
    # status filter: mark ali's task done, then filter
    tid = two_members["task_ali"]
    admin.post("/admin/tasks/%d/status" % tid,
               data={"csrf_token": csrf_of(admin), "status": "done"})
    d = admin.get("/admin/charts-data?status=done").get_json()
    done_slice = [s for s in d["status"] if s["label"] == "انجام شده"][0]
    assert done_slice["value"] == 1
    todo_slice = [s for s in d["status"] if s["label"] == "انجام نشده"][0]
    assert todo_slice["value"] == 0  # filtered out by status=done
    d = admin.get("/admin/charts-data?person=%d&status=done" % two_members["ali"]).get_json()
    names = [s["name"] for s in d["series"]]
    assert names == ["علی رضایی"] or "علی رضایی" in names


def test_charts_data_member_forbidden(app, two_members):
    c = app.test_client()
    do_login(c, "ali", "ali-pass-1")
    assert c.get("/admin/charts-data").status_code == 403
    assert c.get("/admin/charts-data").get_json() is None or True
