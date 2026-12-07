# -*- coding: utf-8 -*-
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import create_app  # noqa: E402


@pytest.fixture
def make_app(tmp_path):
    created = []

    def _make(**overrides):
        cfg = {
            "DATABASE": str(tmp_path / ("test-%d.db" % len(created))),
            "SECRET_KEY": "test-secret-key",
            "TESTING": True,
        }
        cfg.update(overrides)
        application = create_app(cfg)
        created.append(application)
        return application

    yield _make
    for application in created:
        try:
            with application.app_context():
                pass
        except Exception:
            pass


@pytest.fixture
def app(make_app):
    return make_app()


@pytest.fixture
def client(app):
    return app.test_client()


def csrf_of(client):
    with client.session_transaction() as sess:
        return sess.get("csrf_token")


def do_login(client, username, password):
    client.get("/login")
    return client.post("/login", data={
        "csrf_token": csrf_of(client),
        "username": username,
        "password": password,
    })


def admin_client(app):
    c = app.test_client()
    r = do_login(c, "admin", "abcd/1234")
    assert r.status_code in (200, 302)
    return c


def add_member(app, username="ali", display="علی رضایی", password="pass1234"):
    with app.app_context():
        from app import get_db, execute
        execute("INSERT INTO users (username, display_name, password_hash,"
                " role, is_active, created_at) VALUES (?,?,?,?,1,?)",
                (username, display, __import__("werkzeug.security",
                 fromlist=["generate_password_hash"]).generate_password_hash(password),
                 "member", __import__("app").now_iso()))
    return username


def create_task(app, title="تست کار", assignee=None, due=None, priority="medium"):
    with app.app_context():
        from app import execute, now_iso, query_one
        admin_id = query_one("SELECT id FROM users WHERE username='admin'")["id"]
        cur = execute(
            "INSERT INTO tasks (title, description, priority, status, due_date,"
            " assigned_to, created_by, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (title, "توضیح نمونه", priority, "todo", due, assignee,
             admin_id, now_iso(), now_iso()))
        from app import add_update
        add_update(cur.lastrowid, admin_id, "created", title)
        return cur.lastrowid
