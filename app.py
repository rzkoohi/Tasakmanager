# -*- coding: utf-8 -*-
"""Team task manager - Flask + SQLite, fully offline, Persian-first UI."""
import os
import re
import secrets
import sqlite3
import unicodedata
from datetime import datetime, timedelta, timezone, date
from functools import wraps

from bisect import bisect_right

from flask import (Flask, abort, current_app, flash, g, jsonify,
                   make_response, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import i18n
import jalali

ROOT = os.path.dirname(os.path.abspath(__file__))
TEHRAN = jalali.TEHRAN

STATUSES = ("todo", "in_progress", "done")
PRIORITIES = ("low", "medium", "high", "critical")
STATUS_LABEL_KEY = {"todo": "todo", "in_progress": "in_progress", "done": "done"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin','member')),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    priority TEXT NOT NULL DEFAULT 'medium',
    status TEXT NOT NULL DEFAULT 'todo',
    due_date TEXT,
    assigned_to INTEGER REFERENCES users(id),
    created_by INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    delayed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS task_updates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES tasks(id),
    author_id INTEGER NOT NULL REFERENCES users(id),
    kind TEXT NOT NULL CHECK (kind IN
        ('created','assigned','reassigned','status_change','progress','comment',
         'delay','delay_cleared')),
    body TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_assigned ON tasks(assigned_to);
CREATE INDEX IF NOT EXISTS idx_updates_task ON task_updates(task_id);
"""

# --------------------------------------------------------------- Persian text

_FA_TO_ASCII = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def normalize_digits(value):
    """Convert Persian/Arabic-Indic digits in a string to ASCII digits."""
    return str(value).translate(_FA_TO_ASCII)


def normalize_int(value, field_name="id"):
    try:
        return int(normalize_digits(str(value).strip()))
    except (TypeError, ValueError):
        abort(400, "invalid number: %s" % field_name)


def fold_persian(text):
    """Fold Persian/Arabic variants for search comparison."""
    text = normalize_digits(text)
    for ch in ("\u200c", "\u200f", "\u200e", "\u200b", "\ufeff"):
        text = text.replace(ch, "")
    text = text.replace("\u064a", "\u06cc")  # ي -> ی
    text = text.replace("\u0643", "\u06a9")  # ك -> ک
    text = text.replace("\u0640", "")        # tatweel
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text.lower()


def persian_text_matches(query, *texts):
    q = fold_persian(query or "")
    if not q:
        return True
    for text in texts:
        if q in fold_persian(text or ""):
            return True
    return False


# ------------------------------------------------------------------- DB utils

def now_iso():
    return datetime.now(timezone.utc).isoformat()


def utcnow():
    return datetime.now(timezone.utc)


def get_db():
    if "db" not in g:
        from flask import current_app
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query_all(sql, args=()):
    return get_db().execute(sql, args).fetchall()


def query_one(sql, args=()):
    return get_db().execute(sql, args).fetchone()


def execute(sql, args=()):
    db = get_db()
    cur = db.execute(sql, args)
    db.commit()
    return cur


def _migrate(conn):
    """Bring older databases up to the current schema (in place)."""
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(tasks)")]
    if "delayed" not in cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN delayed INTEGER NOT NULL DEFAULT 0")
    ucols = [r["name"] for r in conn.execute("PRAGMA table_info(users)")]
    if "deleted_at" not in ucols:
        conn.execute("ALTER TABLE users ADD COLUMN deleted_at TEXT")
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='task_updates'").fetchone()
    sql = row["sql"] if row and row["sql"] else ""
    if sql and "'delay'" not in sql:
        # Old CHECK constraint lacks the delay kinds -> rebuild the table.
        conn.executescript("""
        CREATE TABLE task_updates_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id),
            author_id INTEGER NOT NULL REFERENCES users(id),
            kind TEXT NOT NULL CHECK (kind IN
                ('created','assigned','reassigned','status_change','progress','comment',
                 'delay','delay_cleared')),
            body TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        INSERT INTO task_updates_new (id, task_id, author_id, kind, body, created_at)
            SELECT id, task_id, author_id, kind, body, created_at FROM task_updates;
        DROP TABLE task_updates;
        ALTER TABLE task_updates_new RENAME TO task_updates;
        CREATE INDEX IF NOT EXISTS idx_updates_task ON task_updates(task_id);
        """)


def init_db(app):
    os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    row = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()
    if row["c"] == 0:
        conn.execute(
            "INSERT INTO users (username, display_name, password_hash, role,"
            " is_active, created_at) VALUES (?,?,?,?,?,?)",
            ("admin", "مدیر سیستم", generate_password_hash("abcd/1234"),
             "admin", 1, now_iso()))
    else:
        # Migration: old installs seeded 'abcd' - rename to 'admin' once.
        old = conn.execute("SELECT id FROM users WHERE username='abcd'").fetchone()
        new = conn.execute("SELECT id FROM users WHERE username='admin'").fetchone()
        if old and not new:
            conn.execute("UPDATE users SET username='admin' WHERE id=?",
                         (old["id"],))
    conn.commit()
    conn.close()


def load_or_make_secret(app):
    key = os.environ.get("SECRET_KEY")
    if key:
        return key
    path = os.path.join(app.instance_path, "secret_key")
    os.makedirs(app.instance_path, exist_ok=True)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read().strip()
    key = secrets.token_hex(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


# ---------------------------------------------------------------------- i18n

def current_lang():
    lang = session.get("lang") or request.cookies.get("lang") or "fa"
    return lang if lang in i18n.STRINGS else "fa"


def translate(key, **kwargs):
    lang = current_lang()
    text = i18n.STRINGS[lang].get(key) or i18n.STRINGS["fa"].get(key, key)
    if kwargs:
        try:
            text = text.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            pass
    return text


# ------------------------------------------------------------------- helpers

def current_user():
    uid = session.get("uid")
    if not uid:
        return None
    return query_one("SELECT * FROM users WHERE id = ?", (uid,))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("uid"):
            return redirect(url_for("login", next=request.path))
        user = current_user()
        if user is None or not user["is_active"]:
            session.clear()
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("uid"):
            return redirect(url_for("login", next=request.path))
        user = current_user()
        if user is None or not user["is_active"]:
            session.clear()
            return redirect(url_for("login"))
        if user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def get_user_or_404(user_id):
    user = query_one("SELECT * FROM users WHERE id = ?", (user_id,))
    if user is None:
        abort(404)
    return user


def get_visible_task(task_id, user):
    """404 for missing tasks and for other users' tasks (no IDOR oracle)."""
    task = query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
    if task is None:
        abort(404)
    if user["role"] != "admin" and task["assigned_to"] != user["id"]:
        abort(404)
    return task


def add_update(task_id, author_id, kind, body=""):
    execute(
        "INSERT INTO task_updates (task_id, author_id, kind, body, created_at)"
        " VALUES (?,?,?,?,?)",
        (task_id, author_id, kind, body, now_iso()))


def task_with_meta(task):
    data = dict(task)
    if task["assigned_to"]:
        member = query_one("SELECT id, username, display_name FROM users WHERE id = ?",
                           (task["assigned_to"],))
        data["assignee"] = member
    else:
        data["assignee"] = None
    creator = query_one("SELECT id, username, display_name FROM users WHERE id = ?",
                        (task["created_by"],))
    data["creator"] = creator
    return data


def due_info(task, lang="fa"):
    """Return (jalali_date_str, indicator_key, indicator_n) for a task."""
    if not task["due_date"]:
        return None, None, None
    due = date.fromisoformat(task["due_date"])
    today = jalali.tehran_now().date()
    delta = (due - today).days
    date_str = jalali.format_date(due, lang)
    if task["status"] != "done":
        if delta < 0:
            return date_str, "overdue", -delta
        if delta == 0:
            return date_str, "due_today", 0
        if delta <= 3:
            return date_str, "days_left", delta
    return date_str, None, None


CHART_COLORS = ["#4f46e5", "#06b6d4", "#10b981", "#f59e0b", "#ef4444",
                "#8b5cf6", "#ec4899", "#84cc16", "#f97316", "#64748b"]
CHART_RANGES = ("1d", "7d", "1m", "1y", "all")


def chart_buckets(range_key, now_t, earliest=None, lang="fa"):
    """Adaptive time buckets (Tehran-aware). Returns [(start, end, label)]."""
    buckets = []
    today = now_t.date()
    if range_key == "1d":
        base = now_t.replace(minute=0, second=0, microsecond=0)
        for i in range(23, -1, -1):
            s = base - timedelta(hours=i)
            label = jalali.fa_digits("%02d" % s.hour) if lang == "fa" \
                else "%02d" % s.hour
            buckets.append((s, s + timedelta(hours=1), label))
    elif range_key in ("7d", "1m"):
        n = 7 if range_key == "7d" else 30
        d0 = today - timedelta(days=n - 1)
        for i in range(n):
            d = d0 + timedelta(days=i)
            s = datetime(d.year, d.month, d.day, tzinfo=TEHRAN)
            jy, jm, jd = jalali.to_jalali(d)
            if lang == "fa":
                label = "%s %s" % (jalali.fa_digits(jd),
                                   jalali.MONTHS_FA[jm - 1])
            else:
                label = "%s %d" % (jalali.MONTHS_EN[jm - 1][:3], jd)
            buckets.append((s, s + timedelta(days=1), label))
    else:  # "1y" or "all": Jalali monthly buckets
        jy, jm, _ = jalali.to_jalali(today)
        if range_key == "all" and earliest is not None:
            ejy, ejm, _ = jalali.to_jalali(
                earliest.astimezone(TEHRAN).date())
            months = []
            y, m = ejy, ejm
            while (y, m) <= (jy, jm):
                months.append((y, m))
                m += 1
                if m == 13:
                    y, m = y + 1, 1
            months = months[-36:]
        else:
            months = []
            y, m = jy, jm
            for _ in range(12):
                months.append((y, m))
                m -= 1
                if m == 0:
                    y, m = y - 1, 12
            months.reverse()
        for (y, m) in months:
            nm, ny = (m + 1, y) if m < 12 else (1, y + 1)
            s_date = jalali.to_gregorian(y, m, 1)
            e_date = jalali.to_gregorian(ny, nm, 1)
            s = datetime(s_date.year, s_date.month, s_date.day, tzinfo=TEHRAN)
            e = datetime(e_date.year, e_date.month, e_date.day, tzinfo=TEHRAN)
            if lang == "fa":
                label = "%s %s" % (jalali.MONTHS_FA[m - 1],
                                   jalali.fa_digits(y))
            else:
                label = "%s %d" % (jalali.MONTHS_EN[m - 1], y)
            buckets.append((s, e, label))
    return buckets


def bucket_index(buckets, dt):
    starts = [b[0] for b in buckets]
    i = bisect_right(starts, dt) - 1
    return i if i >= 0 else None


def can_manage_status(task, user):
    """Members manage status only on tasks they created for themselves.
    Admin-created (or reassigned-from-others) tasks: admin-only status control.
    """
    return user["role"] == "admin" or task["created_by"] == user["id"]


def overdue_flag(task):
    if not task["due_date"] or task["status"] == "done":
        return False
    return date.fromisoformat(task["due_date"]) < jalali.tehran_now().date()


def fmt_dt(dt_iso, lang="fa"):
    return jalali.format_datetime(jalali.parse_iso_dt(dt_iso), lang)


def parse_due_date(form, require_future=False):
    """Parse the due-date field.

    Returns None when empty, False when invalid, or the ISO date string.
    With require_future=True an empty date or a date before today (Tehran)
    is treated as invalid (False) - used for new tasks: every task needs a
    real end date, and it must be in the future.
    """
    raw = normalize_digits((form.get("due_date") or "").strip())
    if not raw:
        return False if require_future else None
    try:
        parsed = date.fromisoformat(raw)
    except ValueError:
        return False
    # Gregorian sanity range (covers Jalali 1200..1700)
    if parsed.year < 1900 or parsed.year > 2200:
        return False
    if require_future and parsed < jalali.tehran_now().date():
        return False
    return parsed.isoformat()


def task_form_errors(form):
    """Validate title/description/due-date for task create forms.
    Returns (title, description, due_iso_or_None, error_key_or_None).
    Rules: title required; description required; due date required and
    must NOT be in the past (today or later is allowed) so every task
    has a meaningful end date."""
    title = (form.get("title") or "").strip()
    description = (form.get("description") or "").strip()
    if not title:
        return title, description, None, "required_field"
    if not description:
        return title, description, None, "description_required"
    due = parse_due_date(form, require_future=True)
    if due is False:
        return title, description, None, "due_date_required_future"
    return title, description, due, None


# ----------------------------------------------------------------- the app

def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.update(
        DATABASE=os.path.join(ROOT, "data", "tasks.db"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=False,  # set True behind HTTPS via env
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_FAILED_LOGINS=5,
        LOCKOUT_SECONDS=600,
    )
    if test_config:
        app.config.update(test_config)
    app.config["SECRET_KEY"] = load_or_make_secret(app)
    if os.environ.get("SESSION_COOKIE_SECURE"):
        app.config["SESSION_COOKIE_SECURE"] = True

    init_db(app)
    app.login_attempts = {}
    app.teardown_appcontext(close_db)

    # ---------------------------------------------------------- security glue

    @app.before_request
    def csrf_protect():
        if request.method == "POST":
            token = session.get("csrf_token")
            sent = (request.form.get("csrf_token")
                    or request.headers.get("X-CSRF-Token"))
            if not token or not sent or not secrets.compare_digest(str(token), str(sent)):
                abort(400, "CSRF token missing or invalid")

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault(
            "Referrer-Policy", "same-origin")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self';"
            " img-src 'self' data:; font-src 'self'; form-action 'self';"
            " base-uri 'self'; object-src 'none'; frame-ancestors 'none'")
        return resp

    @app.context_processor
    def inject_globals():
        lang = current_lang()
        user = current_user() if session.get("uid") else None
        ep = request.endpoint or ""
        lang2 = lang
        return dict(
            t_num=(lambda n: jalali.fa_digits(n) if lang2 == "fa" else str(n)),
            theme=("dark" if request.cookies.get("theme") == "dark"
                   else "light"),
            active_page=("members" if ep.startswith("admin_member")
                         else "dashboard" if ep.startswith("admin")
                         else "my" if ep.startswith("my") else ""),
            t=translate, L=lang, u=user,
            is_rtl=(lang == "fa"),
            is_admin=bool(user and user["role"] == "admin"),
            show_default_pw_banner=bool(
                user and user["role"] == "admin"
                and check_password_hash(user["password_hash"], "abcd/1234")),
            jalali=jalali,
        )

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("error.html", code=403,
                               message=translate("no_update_permission")), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("error.html", code=404,
                               message=translate("task_not_found")), 404

    # --------------------------------------------------------------- i18n

    @app.route("/set-language/<lang>")
    def set_language(lang):
        if lang not in i18n.STRINGS:
            abort(404)
        session["lang"] = lang
        resp = make_response(redirect(request.referrer or url_for("dashboard")))
        resp.set_cookie("lang", lang, max_age=60 * 60 * 24 * 365, samesite="Lax")
        return resp

    # ---------------------------------------------------------------- auth

    def _login_key():
        return (request.remote_addr or "?",
                normalize_digits(request.form.get("username") or "").strip().lower())

    def _locked_out(key):
        if app.config.get("DISABLE_RATE_LIMIT"):
            return False
        attempts = [ts for ts in app.login_attempts.get(key, [])
                    if (utcnow() - ts).total_seconds() < app.config["LOCKOUT_SECONDS"]]
        app.login_attempts[key] = attempts
        return len(attempts) >= app.config["MAX_FAILED_LOGINS"]

    def _record_failure(key):
        app.login_attempts.setdefault(key, []).append(utcnow())

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if session.get("uid"):
            return redirect(url_for("dashboard"))
        session.setdefault("csrf_token", secrets.token_hex(32))
        error = None
        if request.method == "POST":
            key = _login_key()
            if _locked_out(key):
                error = translate("locked_out")
            else:
                username = normalize_digits(
                    request.form.get("username") or "").strip()
                password = request.form.get("password") or ""
                user = query_one("SELECT * FROM users WHERE username = ?",
                                 (username,))
                if user and user["password_hash"] and check_password_hash(
                        user["password_hash"], password):
                    if not user["is_active"]:
                        error = translate("account_deactivated")
                    else:
                        session.clear()
                        session.permanent = True
                        session["uid"] = user["id"]
                        session["csrf_token"] = secrets.token_hex(32)
                        app.login_attempts.pop(key, None)
                        nxt = request.args.get("next")
                        if nxt and nxt.startswith("/") and not nxt.startswith("//"):
                            return redirect(nxt)
                        return redirect(url_for("dashboard"))
                else:
                    _record_failure(key)
                    error = translate("invalid_credentials")
        return render_template("login.html", error=error)

    @app.route("/admin/report", methods=["POST"])
    @admin_required
    def admin_report():
        """Generate an AI report (HTML + Word) and offer it for download."""
        fmt = request.form.get("fmt") or "both"
        try:
            import llm_report
        except ImportError:
            flash(translate("report_unavailable"), "error")
            return redirect(url_for("admin_dashboard"))
        try:
            users, tasks, updates = llm_report.collect_data(
                current_app.config["DATABASE"])
            if not tasks:
                flash(translate("report_no_tasks"), "error")
                return redirect(url_for("admin_dashboard"))
            snapshot = llm_report.build_snapshot(users, tasks, updates)
            md = llm_report.call_llm(snapshot)
        except Exception as exc:  # network/LLM errors
            app.logger.warning("report generation failed: %s", exc)
            flash(translate("report_failed"), "error")
            return redirect(url_for("admin_dashboard"))

        stamp = jalali.format_datetime(jalali.tehran_now(), "en").replace(
            ", ", "-").replace(":", "")
        import io
        import zipfile
        if fmt == "html":
            data = llm_report.render_html(md).encode("utf-8")
            return _send_download(data, "project-report-%s.html" % stamp,
                                  "text/html")
        if fmt == "docx":
            buf = io.BytesIO()
            _md_to_docx_buf(md, buf)
            return _send_download(buf.getvalue(),
                                  "project-report-%s.docx" % stamp,
                                  "application/vnd.openxmlformats-"
                                  "officedocument.wordprocessingml.document")
        # both -> zip
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("project-report-%s.html" % stamp,
                       llm_report.render_html(md))
            doc_buf = io.BytesIO()
            _md_to_docx_buf(md, doc_buf)
            z.writestr("project-report-%s.docx" % stamp, doc_buf.getvalue())
        return _send_download(buf.getvalue(),
                              "project-report-%s.zip" % stamp,
                              "application/zip")

    def _send_download(data, filename, mime):
        from flask import Response
        resp = Response(data, mimetype=mime)
        resp.headers["Content-Disposition"] = \
            "attachment; filename=%s" % filename
        resp.headers["Content-Length"] = str(len(data))
        return resp

    def _md_to_docx_buf(md_text, buf):
        """Reuse llm_report's docx renderer but write to a BytesIO buffer."""
        import llm_report
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
            llm_report.md_to_docx(md_text, tmp.name)
        with open(tmp.name, "rb") as f:
            buf.write(f.read())
        os.unlink(tmp.name)

    @app.route("/admin/tasks")
    @admin_required
    def admin_tasks():
        """Dedicated all-tasks list with filters (tiles link here)."""
        lang = current_lang()
        tasks = query_all("SELECT * FROM tasks")
        members = query_all(
            "SELECT * FROM users WHERE deleted_at IS NULL ORDER BY username")
        name_by_id = {m["id"]: m["display_name"] for m in members}

        q = (request.args.get("q") or "").strip()
        f_member = request.args.get("member") or ""
        f_status = request.args.get("status") or ""
        f_priority = request.args.get("priority") or ""
        f_delayed = request.args.get("delayed") == "1"
        f_overdue = request.args.get("overdue") == "1"
        members = query_all(
            "SELECT * FROM users WHERE deleted_at IS NULL ORDER BY username")

        filtered = []
        for task in tasks:
            if f_member:
                if f_member == "none" and task["assigned_to"] is not None:
                    continue
                if f_member != "none" and str(task["assigned_to"]) != f_member:
                    continue
            if f_status and task["status"] != f_status:
                continue
            if f_priority and task["priority"] != f_priority:
                continue
            if f_delayed and not (task["delayed"] and task["status"] != "done"):
                continue
            if f_overdue and not overdue_flag(task):
                continue
            if q and not persian_text_matches(
                    q, task["title"], task["description"],
                    name_by_id.get(task["assigned_to"], "")):
                continue
            filtered.append(task)

        def sort_key(x):
            # Soonest deadline first; no-due-date last; done tasks at the end.
            return (0 if x["status"] != "done" else 1,
                    0 if x["due_date"] else 1,
                    x["due_date"] or "9999-12-31", -x["id"])
        filtered.sort(key=sort_key)

        # --- pagination ---
        try:
            per_page = int(request.args.get("per_page") or "20")
        except ValueError:
            per_page = 20
        per_page = max(5, min(100, per_page))
        try:
            page = int(request.args.get("page") or "1")
        except ValueError:
            page = 1
        total_filtered = len(filtered)
        total_pages = max(1, (total_filtered + per_page - 1) // per_page)
        page = max(1, min(page, total_pages))
        start = (page - 1) * per_page
        page_rows = filtered[start:start + per_page]

        view_tasks = [task_with_meta(x) for x in page_rows]
        for x in view_tasks:
            x["due_jalali"], x["due_indicator"], x["due_n"] = due_info(x, lang)
            x["is_overdue"] = overdue_flag(x)
            x["is_delayed"] = bool(x["delayed"])
            x["can_manage_status"] = True

        # querystring for pagination links (keeps all filters)
        def page_url(p):
            args = request.args.to_dict(flat=False)
            args["page"] = [str(p)]
            return url_for("admin_tasks", **{
                k: (v[0] if len(v) == 1 else v) for k, v in args.items()})

        return render_template(
            "admin_tasks.html", tasks=view_tasks, members=members,
            statuses=STATUSES, priorities=PRIORITIES,
            q=q, f_member=f_member, f_status=f_status,
            f_priority=f_priority, f_delayed=f_delayed, f_overdue=f_overdue,
            total_count=len(tasks),
            page=page, per_page=per_page, total_pages=total_pages,
            total_filtered=total_filtered, page_url=page_url)

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.route("/password", methods=["GET", "POST"])
    @login_required
    def change_password():
        user = current_user()
        error = None
        if request.method == "POST":
            current = request.form.get("current_password") or ""
            new = request.form.get("new_password") or ""
            confirm = request.form.get("confirm_password") or ""
            if not check_password_hash(user["password_hash"], current):
                error = translate("password_wrong")
            elif len(new) < 4:
                error = translate("password_too_short")
            elif new != confirm:
                error = translate("password_mismatch")
            else:
                execute("UPDATE users SET password_hash = ? WHERE id = ?",
                        (generate_password_hash(new), user["id"]))
                flash(translate("password_changed"), "success")
                return redirect(url_for("dashboard"))
        return render_template("change_password.html", error=error)

    # ------------------------------------------------------------- routing

    @app.route("/")
    @login_required
    def dashboard():
        user = current_user()
        if user["role"] != "admin":
            return redirect(url_for("my_tasks"))
        return redirect(url_for("admin_dashboard"))

    # --------------------------------------------------------------- admin

    @app.route("/help")
    @login_required
    def help_page():
        """In-app help / how-it-works page (available to all users)."""
        user = current_user()
        return render_template("help.html", active_page="help",
                               is_admin=(user["role"] == "admin"))

    @app.route("/admin")
    @admin_required
    def admin_dashboard():
        lang = current_lang()
        tasks = query_all("SELECT * FROM tasks")
        members = query_all(
            "SELECT * FROM users WHERE deleted_at IS NULL ORDER BY username")

        total = len(tasks)
        in_progress = sum(1 for x in tasks if x["status"] == "in_progress")
        done = sum(1 for x in tasks if x["status"] == "done")
        overdue = sum(1 for x in tasks if overdue_flag(x))
        delayed = sum(1 for x in tasks if x["delayed"] and x["status"] != "done")

        q = (request.args.get("q") or "").strip()
        f_member = request.args.get("member") or ""
        f_status = request.args.get("status") or ""
        f_priority = request.args.get("priority") or ""
        f_overdue = request.args.get("overdue") == "1"

        name_by_id = {m["id"]: m["display_name"] for m in members}
        filtered = []
        for task in tasks:
            if f_member:
                if f_member == "none" and task["assigned_to"] is not None:
                    continue
                if f_member != "none" and str(task["assigned_to"]) != f_member:
                    continue
            if f_status and task["status"] != f_status:
                continue
            if f_priority and task["priority"] != f_priority:
                continue
            if f_overdue and not overdue_flag(task):
                continue
            if q and not persian_text_matches(
                    q, task["title"], task["description"],
                    name_by_id.get(task["assigned_to"], "")):
                continue
            filtered.append(task)
        # Sort by due date (the deadline is what matters most):
        # open tasks first, then by soonest deadline; no-due-date last.
        def _due_key(x):
            return (0 if x["status"] != "done" else 1,
                    0 if x["due_date"] else 1,
                    x["due_date"] or "9999-12-31", -x["id"])
        filtered.sort(key=_due_key)

        view_tasks = [task_with_meta(x) for x in filtered]
        for x in view_tasks:
            x["due_jalali"], x["due_indicator"], x["due_n"] = due_info(x, lang)
            x["is_overdue"] = overdue_flag(x)
            x["is_delayed"] = bool(x["delayed"])

        # Sidebar list: ALL tasks (any status) sorted by due date —
        # soonest deadline first, no-due-date last, done tasks after open ones.
        def due_sort_key(x):
            has_due = 0 if x["due_date"] else 1
            is_done = 0 if x["status"] != "done" else 1
            return (is_done, has_due, x["due_date"] or "9999-12-31", -x["id"])
        due_sorted = sorted(
            (task_with_meta(x) for x in tasks), key=due_sort_key)
        for x in due_sorted:
            x["due_jalali"], x["due_indicator"], x["due_n"] = due_info(x, lang)
            x["is_overdue"] = overdue_flag(x)
            x["is_delayed"] = bool(x["delayed"])

        member_counts = {}
        for m in members:
            member_counts[m["id"]] = query_one(
                "SELECT COUNT(*) c FROM tasks WHERE assigned_to = ?",
                (m["id"],))["c"]

        return render_template(
            "dashboard.html",
            total=total, in_progress=in_progress, done=done, overdue=overdue,
            delayed=delayed, view_tasks=view_tasks, due_sorted=due_sorted,
            tasks=view_tasks, members=members, member_counts=member_counts,
            statuses=STATUSES, priorities=PRIORITIES,
            q=q, f_member=f_member, f_status=f_status,
            f_priority=f_priority, f_overdue=f_overdue)

    @app.route("/admin/charts-data")
    @admin_required
    def admin_charts_data():
        """JSON chart data with person/status/range filters (admin only)."""
        lang = current_lang()
        range_key = request.args.get("range") or "7d"
        if range_key not in CHART_RANGES:
            range_key = "7d"
        person = request.args.get("person") or ""
        status = request.args.get("status") or ""
        if status and status not in STATUSES:
            status = ""
        now_t = jalali.tehran_now()
        tasks = query_all("SELECT * FROM tasks")
        members = query_all(
            "SELECT * FROM users WHERE role='member' AND deleted_at IS NULL"
            " ORDER BY display_name")
        name_by_id = {m["id"]: m["display_name"] for m in members}
        earliest = None
        for t in tasks:
            dt = jalali.parse_iso_dt(t["created_at"])
            if earliest is None or dt < earliest:
                earliest = dt
        buckets = chart_buckets(range_key, now_t, earliest, lang)
        start = buckets[0][0] if buckets else None

        def in_range(t):
            if range_key == "all":
                return True
            return start <= jalali.parse_iso_dt(t["created_at"]) <= now_t

        def match(t):
            if status and t["status"] != status:
                return False
            if person == "none":
                if t["assigned_to"] is not None:
                    return False
            elif person:
                if str(t["assigned_to"] or "") != person:
                    return False
            return True

        # --- row 1: timeseries of created tasks, one line per person ---
        series_map = {}
        for t in tasks:
            if not (match(t) and in_range(t)):
                continue
            key = name_by_id.get(t["assigned_to"], translate("unassigned"))
            series_map.setdefault(key, [0] * len(buckets))
            idx = bucket_index(buckets, jalali.parse_iso_dt(t["created_at"]))
            if idx is not None:
                series_map[key][idx] += 1
        series = []
        ordered = sorted(series_map.items(), key=lambda kv: -sum(kv[1]))[:10]
        for i, (name, vals) in enumerate(ordered):
            series.append({"name": name, "color": CHART_COLORS[i % len(CHART_COLORS)],
                           "values": vals})
        total = [sum(s["values"][i] for s in series)
                 for i in range(len(buckets))]

        # --- row 2: tasks per member ---
        member_rows = []
        for m in members:
            c = sum(1 for t in tasks
                    if t["assigned_to"] == m["id"] and match(t) and in_range(t))
            member_rows.append({"name": m["display_name"], "count": c})
        unassigned = sum(1 for t in tasks
                         if t["assigned_to"] is None and match(t) and in_range(t))
        if unassigned:
            member_rows.append({"name": translate("unassigned"),
                                "count": unassigned})

        # --- row 3: status distribution ---
        status_rows = []
        for s_key, s_color in zip(STATUSES, ("#4f46e5", "#f59e0b", "#10b981")):
            c = sum(1 for t in tasks
                    if t["status"] == s_key and match(t) and in_range(t))
            status_rows.append({"label": translate(s_key), "value": c,
                                "color": s_color})

        return jsonify({
            "range": range_key,
            "buckets": [b[2] for b in buckets],
            "series": series,
            "total": total,
            "members": member_rows,
            "status": status_rows,
            "total_label": translate("total"),
        })

    @app.route("/admin/tasks/new", methods=["GET", "POST"])
    @admin_required
    def admin_task_new():
        if request.method == "POST":
            title, description, due, err = task_form_errors(request.form)
            if err:
                flash(translate(err), "error")
            else:
                priority = request.form.get("priority") or "medium"
                if priority not in PRIORITIES:
                    priority = "medium"
                assigned = request.form.get("assigned_to") or ""
                assigned = normalize_int(assigned) if assigned else None
                if assigned is not None:
                    target = query_one(
                        "SELECT * FROM users WHERE id = ? AND role='member'"
                        " AND deleted_at IS NULL", (assigned,))
                    if target is None or not target["is_active"]:
                        flash(translate("cannot_assign_to_inactive"), "error")
                        assigned = None
                cur = execute(
                    "INSERT INTO tasks (title, description, priority, status,"
                    " due_date, assigned_to, created_by, created_at, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?)",
                    (title, description,
                     priority, "todo", due, assigned,
                     current_user()["id"], now_iso(), now_iso()))
                add_update(cur.lastrowid, current_user()["id"], "created", title)
                if assigned is not None:
                    add_update(cur.lastrowid, current_user()["id"], "assigned",
                               display_name_of(assigned))
                flash(translate("task_created"), "success")
                return redirect(url_for("admin_dashboard"))
        members = query_all(
            "SELECT * FROM users WHERE role='member' AND is_active=1"
            " AND deleted_at IS NULL ORDER BY display_name")
        return render_template("task_form.html", task=None, members=members,
                               priorities=PRIORITIES)

    @app.route("/admin/tasks/<int:task_id>/edit", methods=["GET", "POST"])
    @admin_required
    def admin_task_edit(task_id):
        task = get_visible_task(task_id, current_user())
        if request.method == "POST":
            title = (request.form.get("title") or "").strip()
            description = (request.form.get("description") or "").strip()
            if not title:
                flash(translate("required_field"), "error")
            elif not description:
                flash(translate("description_required"), "error")
            else:
                # Edit: keep the existing due date if the form leaves it
                # empty/invalid; only replace with a valid future date.
                due = parse_due_date(request.form, require_future=True)
                if due is False:
                    due = task["due_date"] or parse_due_date(
                        request.form, require_future=False) or None
                    if due is None:
                        flash(translate("due_date_required_future"), "error")
                        due = task["due_date"]
                priority = request.form.get("priority") or task["priority"]
                if priority not in PRIORITIES:
                    priority = task["priority"]
                execute(
                    "UPDATE tasks SET title=?, description=?, priority=?,"
                    " due_date=?, updated_at=? WHERE id=?",
                    (title, description,
                     priority, due, now_iso(), task_id))
                flash(translate("task_updated"), "success")
                return redirect(url_for("admin_task_detail", task_id=task_id))
        members = query_all(
            "SELECT * FROM users WHERE role='member' AND deleted_at IS NULL"
            " ORDER BY display_name")
        return render_template("task_form.html", task=task, members=members,
                               priorities=PRIORITIES)

    @app.route("/admin/tasks/<int:task_id>/delete", methods=["POST"])
    @admin_required
    def admin_task_delete(task_id):
        get_visible_task(task_id, current_user())
        # Task deletion removes its log rows atomically; individual entries
        # can never be edited or deleted otherwise (no such code path exists).
        execute("DELETE FROM task_updates WHERE task_id = ?", (task_id,))
        execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        flash(translate("task_deleted"), "success")
        return redirect(url_for("admin_dashboard"))

    @app.route("/admin/tasks/<int:task_id>")
    @admin_required
    def admin_task_detail(task_id):
        task = get_visible_task(task_id, current_user())
        return render_task_detail(task)

    @app.route("/admin/tasks/<int:task_id>/assign", methods=["POST"])
    @admin_required
    def admin_task_assign(task_id):
        task = get_visible_task(task_id, current_user())
        raw = request.form.get("assigned_to") or ""
        if raw in ("", "none"):
            new_assignee = None
        else:
            target = get_user_or_404(normalize_int(raw))
            if target["role"] != "member" or not target["is_active"]:
                flash(translate("cannot_assign_to_inactive"), "error")
                return redirect(url_for("admin_dashboard"))
            new_assignee = target["id"]
        if new_assignee == task["assigned_to"]:
            return redirect(url_for("admin_dashboard"))
        kind = "assigned" if task["assigned_to"] is None else "reassigned"
        body = "%s ← %s" % (display_name_of(new_assignee) if new_assignee
                            else translate("unassigned"),
                            display_name_of(task["assigned_to"])
                            if task["assigned_to"] else translate("unassigned"))
        execute("UPDATE tasks SET assigned_to=?, updated_at=? WHERE id=?",
                (new_assignee, now_iso(), task_id))
        add_update(task_id, current_user()["id"], kind, body)
        flash(translate("assigned" if kind == "assigned" else "reassigned"),
              "success")
        return redirect(request.referrer or url_for("admin_dashboard"))

    @app.route("/admin/tasks/<int:task_id>/comment", methods=["POST"])
    @admin_required
    def admin_task_comment(task_id):
        get_visible_task(task_id, current_user())
        body = (request.form.get("body") or "").strip()
        if not body:
            flash(translate("required_field"), "error")
        else:
            add_update(task_id, current_user()["id"], "comment", body)
            flash(translate("comment_added"), "success")
        return redirect(url_for("admin_task_detail", task_id=task_id))

    @app.route("/admin/members")
    @admin_required
    def admin_members():
        members = query_all(
            "SELECT * FROM users ORDER BY (deleted_at IS NOT NULL), id")
        counts = {}
        for m in members:
            counts[m["id"]] = query_one(
                "SELECT COUNT(*) c FROM tasks WHERE assigned_to = ?",
                (m["id"],))["c"]
        return render_template("members.html", members=members, counts=counts)

    @app.route("/admin/members/new", methods=["POST"])
    @admin_required
    def admin_member_new():
        username = normalize_digits(
            request.form.get("username") or "").strip()
        display = (request.form.get("display_name") or "").strip()
        password = request.form.get("password") or ""
        if not username or not display or len(password) < 4:
            flash(translate("required_field"), "error")
        elif query_one("SELECT id FROM users WHERE username = ?", (username,)):
            flash(translate("username_taken"), "error")
        else:
            execute(
                "INSERT INTO users (username, display_name, password_hash,"
                " role, is_active, created_at) VALUES (?,?,?,?,1,?)",
                (username, display, generate_password_hash(password),
                 "member", now_iso()))
            flash(translate("member_created"), "success")
        return redirect(url_for("admin_members"))

    @app.route("/admin/members/<int:user_id>/reset-password", methods=["POST"])
    @admin_required
    def admin_member_reset(user_id):
        user = get_user_or_404(user_id)
        if user["deleted_at"]:
            flash(translate("member_deleted"), "error")
            return redirect(url_for("admin_members"))
        new_password = request.form.get("password") or ""
        if len(new_password) < 4:
            flash(translate("password_too_short"), "error")
        else:
            execute("UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(new_password), user_id))
            flash(translate("member_updated"), "success")
        return redirect(url_for("admin_members"))

    @app.route("/admin/members/<int:user_id>/toggle-active", methods=["POST"])
    @admin_required
    def admin_member_toggle(user_id):
        user = get_user_or_404(user_id)
        if user["role"] == "admin" or user["deleted_at"]:
            flash(translate("no_update_permission"), "error")
        else:
            execute("UPDATE users SET is_active = ? WHERE id = ?",
                    (0 if user["is_active"] else 1, user_id))
            flash(translate("member_updated"), "success")
        return redirect(url_for("admin_members"))

    @app.route("/admin/members/<int:user_id>/delete", methods=["POST"])
    @admin_required
    def admin_member_delete(user_id):
        """Soft-delete a member: the account can never log in again and the
        username is released for reuse, but their tasks are KEPT (unassigned,
        ready for reassignment) and their activity-log entries stay intact
        with their name, so history remains truthful."""
        user = get_user_or_404(user_id)
        if user["role"] == "admin":
            flash(translate("cannot_delete_admin"), "error")
            return redirect(url_for("admin_members"))
        if user["id"] == current_user()["id"]:
            flash(translate("cannot_delete_self"), "error")
            return redirect(url_for("admin_members"))
        # 1) Keep their tasks: unassign so they can be reassigned later.
        execute("UPDATE tasks SET assigned_to = NULL, updated_at = ?"
                " WHERE assigned_to = ?", (now_iso(), user_id))
        # 2) Kill the account: release the username for reuse, destroy the
        #    password, mark deleted. The row stays so task_updates keeps
        #    valid author references and the history shows their name.
        execute("UPDATE users SET username = ?, display_name = ?,"
                " password_hash = '', is_active = 0, deleted_at = ?"
                " WHERE id = ?",
                ("deleted-%d" % user_id, user["display_name"],
                 now_iso(), user_id))
        flash(translate("member_deleted"), "success")
        return redirect(url_for("admin_members"))

    # -------------------------------------------------------------- member

    @app.route("/my")
    @login_required
    def my_tasks():
        user = current_user()
        if user["role"] == "admin":
            return redirect(url_for("admin_dashboard"))
        q = (request.args.get("q") or "").strip()
        tasks = query_all(
            "SELECT * FROM tasks WHERE assigned_to = ? ORDER BY"
            " CASE status WHEN 'todo' THEN 0 WHEN 'in_progress' THEN 1 ELSE 2 END,"
            " COALESCE(due_date,'9999-12-31')",
            (user["id"],))
        if q:
            tasks = [x for x in tasks
                     if persian_text_matches(q, x["title"], x["description"])]
        lang = current_lang()
        grouped = {"todo": [], "in_progress": [], "done": []}
        for task in tasks:
            data = task_with_meta(task)
            data["due_jalali"], data["due_indicator"], data["due_n"] = \
                due_info(task, lang)
            data["is_overdue"] = overdue_flag(task)
            data["is_delayed"] = bool(task["delayed"])
            data["is_self_task"] = (task["created_by"] == user["id"])
            data["can_manage_status"] = (user["role"] == "admin"
                                         or task["created_by"] == user["id"])
            grouped[task["status"]].append(data)
        return render_template("my_tasks.html", grouped=grouped, q=q,
                               statuses=STATUSES)

    @app.route("/my/tasks/<int:task_id>")
    @login_required
    def my_task_detail(task_id):
        task = get_visible_task(task_id, current_user())
        return render_task_detail(task)

    @app.route("/my/tasks/new", methods=["GET", "POST"])
    @login_required
    def my_task_new():
        user = current_user()
        if user["role"] == "admin":
            return redirect(url_for("admin_task_new"))
        if request.method == "POST":
            title, description, due, err = task_form_errors(request.form)
            if err:
                flash(translate(err), "error")
            else:
                priority = request.form.get("priority") or "medium"
                if priority not in PRIORITIES:
                    priority = "medium"
                cur = execute(
                    "INSERT INTO tasks (title, description, priority, status,"
                    " due_date, assigned_to, created_by, created_at, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?)",
                    (title, description,
                     priority, "todo", due, user["id"], user["id"],
                     now_iso(), now_iso()))
                add_update(cur.lastrowid, user["id"], "created", title)
                add_update(cur.lastrowid, user["id"], "assigned",
                           user["display_name"])
                flash(translate("task_created"), "success")
                return redirect(url_for("my_tasks"))
        return render_template("task_form_member.html", priorities=PRIORITIES)

    @app.route("/my/tasks/<int:task_id>/delay", methods=["POST"])
    @login_required
    def my_task_delay(task_id):
        user = current_user()
        task = get_visible_task(task_id, user)
        if user["role"] == "admin":
            abort(403)
        if can_manage_status(task, user):
            # Own self-created tasks: status control instead of delay.
            abort(403)
        reason = (request.form.get("body") or "").strip()
        execute("UPDATE tasks SET delayed=1, updated_at=? WHERE id=?",
                (now_iso(), task_id))
        add_update(task_id, user["id"], "delay", reason)
        flash(translate("delay_registered"), "success")
        return redirect(url_for("my_task_detail", task_id=task_id))

    @app.route("/admin/tasks/<int:task_id>/status", methods=["POST"])
    @admin_required
    def admin_task_status(task_id):
        user = current_user()
        task = get_visible_task(task_id, user)
        new_status = request.form.get("status") or ""
        if new_status not in STATUSES:
            abort(400)
        if new_status != task["status"]:
            old_label = translate(STATUS_LABEL_KEY[task["status"]])
            new_label = translate(STATUS_LABEL_KEY[new_status])
            execute("UPDATE tasks SET status=?, updated_at=? WHERE id=?",
                    (new_status, now_iso(), task_id))
            add_update(task_id, user["id"], "status_change",
                       "%s ← %s" % (new_label, old_label))
            flash(translate("status_updated"), "success")
        nxt = request.form.get("next") or ""
        if nxt.startswith("/admin/tasks") and not nxt.startswith("//"):
            return redirect(nxt)
        return redirect(url_for("admin_task_detail", task_id=task_id))

    @app.route("/admin/tasks/<int:task_id>/clear-delay", methods=["POST"])
    @admin_required
    def admin_task_clear_delay(task_id):
        task = get_visible_task(task_id, current_user())
        if not task["delayed"]:
            return redirect(url_for("admin_task_detail", task_id=task_id))
        execute("UPDATE tasks SET delayed=0, updated_at=? WHERE id=?",
                (now_iso(), task_id))
        add_update(task_id, current_user()["id"], "delay_cleared", "")
        flash(translate("delay_cleared"), "success")
        return redirect(url_for("admin_task_detail", task_id=task_id))

    @app.route("/my/tasks/<int:task_id>/status", methods=["POST"])
    @login_required
    def my_task_status(task_id):
        user = current_user()
        task = get_visible_task(task_id, user)
        if user["role"] != "admin" and task["created_by"] != user["id"]:
            # Admin-created tasks: members may not change status (only delay).
            abort(403)
        new_status = request.form.get("status") or ""
        if new_status not in STATUSES:
            abort(400)
        if new_status != task["status"]:
            old_label = translate(STATUS_LABEL_KEY[task["status"]])
            new_label = translate(STATUS_LABEL_KEY[new_status])
            execute("UPDATE tasks SET status=?, updated_at=? WHERE id=?",
                    (new_status, now_iso(), task_id))
            # Every transition (forward or backward) is recorded immutably.
            add_update(task_id, user["id"], "status_change",
                       "%s ← %s" % (new_label, old_label))
            flash(translate("status_updated"), "success")
        nxt = request.form.get("next") or ""
        if nxt.startswith("/my") and not nxt.startswith("//"):
            return redirect(nxt)
        return redirect(url_for("my_task_detail", task_id=task_id))

    @app.route("/my/tasks/<int:task_id>/updates", methods=["POST"])
    @login_required
    def my_task_update(task_id):
        user = current_user()
        get_visible_task(task_id, user)
        kind = request.form.get("kind") or "progress"
        if kind not in ("progress", "comment"):
            abort(400)
        body = (request.form.get("body") or "").strip()
        if not body:
            flash(translate("required_field"), "error")
        else:
            add_update(task_id, user["id"], kind, body)
            flash(translate("progress_added" if kind == "progress"
                            else "comment_added"), "success")
        return redirect(url_for("my_task_detail", task_id=task_id))

    # -------------------------------------------------------------- detail

    def render_task_detail(task):
        lang = current_lang()
        user = current_user()
        updates = query_all(
            "SELECT tu.*, u.display_name AS author_name, u.username AS author_username"
            " FROM task_updates tu JOIN users u ON u.id = tu.author_id"
            " WHERE tu.task_id = ? ORDER BY tu.created_at DESC, tu.id DESC",
            (task["id"],))
        data = task_with_meta(task)
        data["due_jalali"], data["due_indicator"], data["due_n"] = \
            due_info(task, lang)
        data["is_overdue"] = overdue_flag(task)
        data["is_delayed"] = bool(task["delayed"])
        data["is_self_task"] = (task["created_by"] == user["id"])
        data["can_manage_status"] = can_manage_status(task, user)
        data["can_delay"] = (user["role"] != "admin"
                             and not can_manage_status(task, user))
        data["created_at_fmt"] = fmt_dt(task["created_at"], lang)
        data["updated_at_fmt"] = fmt_dt(task["updated_at"], lang)
        updates = [dict(row) for row in updates]
        for upd in updates:
            upd["created_at_fmt"] = fmt_dt(upd["created_at"], lang)
        members_all = query_all(
            "SELECT * FROM users WHERE role='member' AND deleted_at IS NULL"
            " ORDER BY display_name")
        return render_template(
            "task_detail.html", task=data, updates=updates,
            members_all=members_all,
            can_edit=(user["role"] == "admin"),
            can_comment=True)

    def display_name_of(user_id):
        if user_id is None:
            return translate("unassigned")
        row = query_one("SELECT display_name FROM users WHERE id = ?", (user_id,))
        return row["display_name"] if row else str(user_id)

    return app


app = create_app()

if __name__ == "__main__":
    # Default port 5005. Override: set PORT=xxxx
    port = int(os.environ.get("PORT", "5005"))
    app.run(host="0.0.0.0", port=port, threaded=True)
