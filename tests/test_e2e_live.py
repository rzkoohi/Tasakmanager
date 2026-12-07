# -*- coding: utf-8 -*-
"""End-to-end flow test against a REAL live HTTP server (threads + requests).

Full journey: admin login -> add member -> create task with Jalali due date
-> assign -> member login -> add progress -> change status (forward+back)
-> admin sees Jalali timestamps -> member cannot see anyone else's tasks.
"""
import os
import re
import socket
import sys
import threading
import time

import pytest
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

JALALI_TS_RE = (r"[۰-۹]+\s+(فروردین|اردیبهشت|خرداد|تیر|مرداد|شهریور|مهر|"
                r"آبان|آذر|دی|بهمن|اسفند)\s+[۰-۹]+،\sساعت\s[۰-۹]{2}:[۰-۹]{2}")


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    from app import create_app
    db = str(tmp_path_factory.mktemp("db") / "live.db")
    app = create_app({"DATABASE": db, "SECRET_KEY": "e2e-secret",
                      "TESTING": True})
    port = _free_port()
    threading.Thread(target=lambda: app.run(
        host="127.0.0.1", port=port, threaded=True,
        use_reloader=False), daemon=True).start()
    base = "http://127.0.0.1:%d" % port
    for _ in range(50):
        try:
            requests.get(base + "/login", timeout=1)
            break
        except requests.ConnectionError:
            time.sleep(0.1)
    return base


def login(base, sess, username, password):
    r = sess.get(base + "/login", timeout=5)
    token = re.search(r'name="csrf_token" value="([^"]+)"', r.text).group(1)
    return sess.post(base + "/login", data={
        "csrf_token": token, "username": username, "password": password,
    }, timeout=5)


def get_token(sess, path):
    """CSRF token from any page that renders a form (members/dashboard
    pages may be empty, /password always has one)."""
    r = sess.s.get(sess.base_url + path, timeout=5)
    m = re.search(r'name="csrf_token" value="([0-9a-f]+)"', r.text)
    return m.group(1)


class S:
    def __init__(self, base):
        self.s = requests.Session()
        self.base_url = base


def test_full_journey(live_server):
    base = live_server

    # ---------- admin ----------
    admin = S(base)
    r = login(base, admin.s, "admin", "abcd/1234")
    assert r.status_code == 200 and "داشبورد" in r.text
    atoken = get_token(admin, "/password")

    # add a member
    r = admin.s.post(base + "/admin/members/new", data={
        "csrf_token": atoken, "username": "minavi",
        "display_name": "زهرا ملکی", "password": "zahra1234"}, timeout=5)
    assert r.status_code == 200 and "زهرا ملکی" in r.text

    # create a task; due_date = what the Jalali picker submits (Gregorian ISO)
    # 2026-12-15 == ۲۴ آذر ۱۴۰۵
    r = admin.s.post(base + "/admin/tasks/new", data={
        "csrf_token": atoken,
        "title": "آماده‌سازی گزارش هفتگی",
        "description": "گزارش شامل پیشرفت کارهای تیم — نسخه ۲.۵",
        "priority": "high", "due_date": "2026-12-15"}, timeout=5)
    assert r.status_code == 200
    r = admin.s.get(base + "/admin", timeout=5)
    assert "آماده‌سازی گزارش هفتگی" in r.text
    assert "۲۴ آذر ۱۴۰۵" in r.text  # Jalali rendering on dashboard
    task_id = int(re.findall(r"/admin/tasks/(\d+)", r.text)[0])

    # assign to the new member (id 2)
    r = admin.s.post(base + "/admin/tasks/%d/assign" % task_id, data={
        "csrf_token": atoken, "assigned_to": "2"}, timeout=5)
    assert r.status_code == 200

    # ---------- member ----------
    member = S(base)
    r = login(base, member.s, "minavi", "zahra1234")
    assert r.status_code == 200 and "کارهای من" in r.text
    assert "آماده‌سازی گزارش هفتگی" in r.text
    mtoken = get_token(member, "/password")

    # progress update with Persian text, ZWNJ and mixed digits
    r = member.s.post(base + "/my/tasks/%d/updates" % task_id, data={
        "csrf_token": mtoken, "kind": "progress",
        "body": "۶۰٪ انجام شد — باقی‌مانده: تست‌ها ✅"}, timeout=5)
    assert r.status_code == 200 and "۶۰٪ انجام شد" in r.text

    # NEW RULE: member may NOT change status on an admin-created task -> 403
    r = member.s.post(base + "/my/tasks/%d/status" % task_id, data={
        "csrf_token": mtoken, "status": "done"}, timeout=5)
    assert r.status_code == 403

    # member CAN register a manual delay on it
    r = member.s.post(base + "/my/tasks/%d/delay" % task_id, data={
        "csrf_token": mtoken, "body": "منتظر تأیید مدیرعامل — نسخه ۲"}, timeout=5)
    assert r.status_code == 200 and "دارای تأخیر" in r.text

    # member creates a SELF task and controls its status freely
    member.s.get(base + "/my/tasks/new", timeout=5)
    r = member.s.post(base + "/my/tasks/new", data={
        "csrf_token": mtoken, "title": "کار شخصی زهرا",
        "description": "", "priority": "low", "due_date": ""}, timeout=5)
    assert r.status_code == 200 and "کار شخصی زهرا" in r.text
    own_ids = [int(i) for i in re.findall(r"/my/tasks/(\d+)\"", r.text)
               if int(i) != task_id]
    own_task = own_ids[0]
    r = member.s.post(base + "/my/tasks/%d/status" % own_task, data={
        "csrf_token": mtoken, "status": "in_progress"}, timeout=5)
    assert r.status_code == 200 and "در حال انجام" in r.text
    r = member.s.post(base + "/my/tasks/%d/status" % own_task, data={
        "csrf_token": mtoken, "status": "done"}, timeout=5)
    assert r.status_code == 200 and "انجام شده" in r.text

    # ---------- admin verifies log with Jalali timestamps ----------
    r = admin.s.get(base + "/admin/tasks/%d" % task_id, timeout=5)
    assert r.status_code == 200
    assert re.search(JALALI_TS_RE, r.text), "Jalali timestamp not found"
    assert "۶۰٪ انجام شد" in r.text
    assert "زهرا ملکی" in r.text
    # delay registered by member is visible + logged
    assert "دارای تأخیر" in r.text and "ثبت تأخیر" in r.text
    assert "منتظر تأیید مدیرعامل" in r.text

    # admin marks the admin-created task done via the admin-only route
    r = admin.s.post(base + "/admin/tasks/%d/status" % task_id, data={
        "csrf_token": atoken, "status": "done"}, timeout=5)
    assert r.status_code == 200 and "انجام شده" in r.text
    assert r.text.count("تغییر وضعیت") >= 1
    # admin clears the delay
    r = admin.s.post(base + "/admin/tasks/%d/clear-delay" % task_id, data={
        "csrf_token": atoken}, timeout=5)
    assert r.status_code == 200 and "رفع تأخیر" in r.text

    # ---------- isolation: second member's task is invisible ----------
    r = admin.s.post(base + "/admin/members/new", data={
        "csrf_token": atoken, "username": "dovom",
        "display_name": "کارمند دوم", "password": "dovom1234"}, timeout=5)
    r = admin.s.post(base + "/admin/tasks/new", data={
        "csrf_token": atoken, "title": "کار محرمانه دوم",
        "priority": "low", "due_date": ""}, timeout=5)
    r = admin.s.get(base + "/admin", timeout=5)
    task2 = int([i for i in re.findall(r"/admin/tasks/(\d+)", r.text)
                 if int(i) != task_id][0])
    r = admin.s.post(base + "/admin/tasks/%d/assign" % task2, data={
        "csrf_token": atoken, "assigned_to": "3"}, timeout=5)
    assert r.status_code == 200

    # member A: 404 by ID guessing, absent from lists, 403 on admin pages
    assert member.s.get(base + "/my/tasks/%d" % task2, timeout=5).status_code == 404
    body = member.s.get(base + "/my", timeout=5).text
    assert "کار محرمانه دوم" not in body and "کارمند دوم" not in body
    assert member.s.get(base + "/admin", timeout=5).status_code == 403
    assert member.s.get(base + "/admin/members", timeout=5).status_code == 403

    # member A still sees own task
    assert "آماده‌سازی گزارش هفتگی" in member.s.get(base + "/my", timeout=5).text

    # ---------- security headers ----------
    r = requests.get(base + "/login", timeout=5)
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert 'dir="rtl"' in r.text and 'lang="fa"' in r.text
