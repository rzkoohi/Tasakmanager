# -*- coding: utf-8 -*-
"""AI project report generator (OpenAI-compatible endpoint).

Builds a compact Persian snapshot of all tasks from the DB, asks the LLM
for a comprehensive manager report, and renders it as a styled HTML file
(email-friendly, inline styles, RTL) plus a plain-text version.

Usage:  python llm_report.py [--out report.html]
"""
import argparse
import json
import os
import re
import sqlite3
import sys
import html as H
import urllib.request
from datetime import datetime

import jalali

# ----------------------------------------------------------------- LLM config
# Settings come from (in order): environment variables, then the local
# git-ignored file llm_config.py (copy llm_config.example.py to llm_config.py).
def _load_local_config():
    try:
        import llm_config
        return (getattr(llm_config, "LLM_ENDPOINT", None),
                getattr(llm_config, "LLM_API_KEY", None),
                getattr(llm_config, "LLM_MODEL", None))
    except ImportError:
        return None, None, None


_cfg_endpoint, _cfg_key, _cfg_model = _load_local_config()
LLM_ENDPOINT = (os.environ.get("LLM_ENDPOINT") or _cfg_endpoint
                or "http://localhost:8000/v1")
LLM_API_KEY = os.environ.get("LLM_API_KEY") or _cfg_key or ""
LLM_MODEL = (os.environ.get("LLM_MODEL") or _cfg_model
             or "unsloth/Qwen4-35B-A3B-GGUF")

TEHRAN = jalali.TEHRAN
STATUS_FA = {"todo": "انجام نشده", "in_progress": "در حال انجام", "done": "انجام شده"}
PRIO_FA = {"low": "کم", "medium": "متوسط", "high": "زیاد", "critical": "فوری"}
KIND_FA = {"created": "ایجاد", "assigned": "واگذاری", "reassigned": "واگذاری مجدد",
           "status_change": "تغییر وضعیت", "progress": "پیشرفت", "comment": "نظر",
           "delay": "ثبت تأخیر", "delay_cleared": "رفع تأخیر"}


def now_t():
    return datetime.now(TEHRAN)


# ----------------------------------------------------------------- data build

def collect_data(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    users = {r["id"]: r["display_name"]
             for r in conn.execute("SELECT id, display_name FROM users")}
    tasks = [dict(r) for r in conn.execute("SELECT * FROM tasks")]
    updates = [dict(r) for r in conn.execute(
        "SELECT * FROM task_updates ORDER BY created_at")]
    conn.close()
    return users, tasks, updates


def build_snapshot(users, tasks, updates):
    """Compact Persian snapshot of all data for the LLM prompt."""
    today = now_t().date()
    lines = []
    lines.append("وضعیت کنونی کارها (امروز %s):" % jalali.format_date(today, "fa"))
    for t in tasks:
        due = t["due_date"]
        due_info = "بدون مهلت"
        if due:
            d = datetime.fromisoformat(due).date()
            delta = (d - today).days
            if t["status"] == "done":
                due_info = "مهلت: %s (انجام شد)" % jalali.format_date(d, "fa")
            elif delta < 0:
                due_info = "مهلت: %s — %d روز عقب‌افتاده" % (jalali.format_date(d, "fa"), -delta)
            elif delta == 0:
                due_info = "مهلت: امروز"
            else:
                due_info = "مهلت: %s — %d روز مانده" % (jalali.format_date(d, "fa"), delta)
        lines.append("- کار #%d «%s» | وضعیت: %s | اولویت: %s | %s | واگذارشده به: %s | ایجادکننده: %s%s" % (
            t["id"], t["title"], STATUS_FA.get(t["status"], t["status"]),
            PRIO_FA.get(t["priority"], t["priority"]), due_info,
            users.get(t["assigned_to"], "واگذارنشده"),
            users.get(t["created_by"], "?"),
            " | دارای تأخیر ثبت‌شده" if t["delayed"] else ""))
        if t["description"]:
            lines.append("  توضیح: %s" % t["description"])
    lines.append("")
    lines.append("فعالیت‌های ثبت‌شده (تاریخچه):")
    for u in updates:
        lines.append("- %s | %s | %s | کار #%d%s" % (
            jalali.format_datetime(jalali.parse_iso_dt(u["created_at"]), "fa"),
            users.get(u["author_id"], "?"),
            KIND_FA.get(u["kind"], u["kind"]), u["task_id"],
            (" — " + u["body"]) if u["body"] else ""))
    return "\n".join(lines)


# ----------------------------------------------------------------- LLM call

SYSTEM_PROMPT = """تو یک دستیار تحلیل مدیریت پروژه هستی. خروجی تو باید کاملاً به فارسی،
RTL و با ساختار Markdown باشد. لحن حرفه‌ای، شفاف و مدیریتی باشد.

گزارش تو باید این بخش‌ها را داشته باشد (با همین عنوان‌ها و ایموجی):
# گزارش وضعیت پروژه
## خلاصه مدیریتی
(۳-۵ جمله: تصویر کلی، چه چیز خوبی پیش رفته، چه چیزی نگران‌کننده است)
## انجام‌شده‌ها
## در حال انجام
## در انتظار انجام
## عقب‌افتاده‌ها و تأخیرها
(با تأکید بر اولویت و تعداد روز تأخیر)
## عملکرد اعضا
(چه کسی چه کاری پیش برده، چه کسی پیشرفت بیشتری داشته، چه کسی بار کاری بیشتری دارد)
## پیشنهادات و اقدام فوری
(۲-۴ پیشنهاد عملی و مشخص برای مدیر)

قواعد:
- فقط بر اساس داده‌های ارائه‌شده گزارش بده؛ چیزی از خودت نساز.
- تاریخ‌های جلالی را همان‌طور که در داده‌ها هست استفاده کن.
- نام اعضا را دقیقاً همان‌طور که هست بنویس.
- اگر بخشی داده ندارد، بنویس «داده‌ای موجود نیست».
- از جدول Markdown استفاده کن جایی که مناسب است."""


def call_llm(snapshot):
    payload = {
        "model": LLM_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content":
             "داده‌های زیر را تحلیل کن و گزارش کامل پروژه را بنویس:\n\n" + snapshot},
        ],
        "max_tokens": 4000,
        "temperature": 0.3,
    }
    req = urllib.request.Request(
        LLM_ENDPOINT + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + LLM_API_KEY,
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        data = json.load(resp)
    return data["choices"][0]["message"]["content"]


# ----------------------------------------------------------------- rendering

def _inline(s):
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"`(.+?)`",
               r'<code style="background:#eef1f9;padding:1px 5px;border-radius:4px">\1</code>', s)
    return s


def md_to_html_email(md_text):
    """Minimal Markdown -> email-friendly HTML (inline styles, RTL)."""
    out = []
    in_table = False
    first_row = True
    for raw in md_text.split("\n"):
        line = raw.rstrip()
        esc = H.escape(line)
        if line.strip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue
            if not in_table:
                out.append('<table style="border-collapse:collapse;width:100%;margin:10px 0" dir="rtl">')
                in_table = True
                first_row = True
            tag = "th" if first_row else "td"
            first_row = False
            row = "".join('<%s style="border:1px solid #d8dce8;padding:6px 10px;background:%s">%s</%s>'
                          % (tag, "#eef1f9" if tag == "th" else "transparent", _inline(c), tag)
                          for c in cells)
            out.append("<tr>%s</tr>" % row)
            continue
        if in_table:
            out.append("</table>")
            in_table = False
        if line.startswith("# "):
            out.append('<h1 style="font-size:22px;color:#4338ca;margin:6px 0">%s</h1>' % _inline(esc[2:]))
        elif line.startswith("## "):
            out.append('<h2 style="font-size:17px;color:#6d28d9;margin:16px 0 6px">%s</h2>' % _inline(esc[3:]))
        elif line.startswith("### "):
            out.append('<h3 style="font-size:15px;color:#1b2137;margin:12px 0 4px">%s</h3>' % _inline(esc[4:]))
        elif line.strip().startswith(("- ", "* ")):
            out.append('<div style="margin:3px 0;padding-inline-start:14px">• %s</div>' % _inline(esc[2:]))
        elif not line.strip():
            out.append('<div style="height:8px"></div>')
        else:
            out.append('<p style="margin:5px 0;line-height:1.9">%s</p>' % _inline(esc))
    if in_table:
        out.append("</table>")
    return "\n".join(out)


def render_html(md_text):
    body = md_to_html_email(md_text)
    today = jalali.format_datetime(now_t(), "fa")
    return """<!doctype html>
<html lang="fa" dir="rtl">
<head><meta charset="utf-8"><title>گزارش پروژه</title></head>
<body style="margin:0;padding:0;background:#eef1f9;font-family:Tahoma,'Segoe UI',sans-serif;color:#1b2137">
<div style="max-width:760px;margin:20px auto;background:#fff;border-radius:14px;overflow:hidden;box-shadow:0 4px 24px rgba(80,90,160,.15)">
  <div style="background:linear-gradient(135deg,#6366f1,#8b5cf6);padding:18px 24px;color:#fff">
    <div style="font-size:15px;font-weight:bold">گزارش هوشمند وضعیت پروژه</div>
    <div style="font-size:12px;opacity:.85;margin-top:4px">تولیدشده توسط دستیار هوش مصنوعی — %s</div>
  </div>
  <div style="padding:20px 26px">%s</div>
  <div style="padding:12px 26px;background:#f6f7fb;color:#5f6a85;font-size:11px">
    این گزارش به‌صورت خودکار از داده‌های سامانه مدیریت کارها تولید شده است.
  </div>
</div>
</body></html>""" % (today, body)


# ----------------------------------------------------------------- Word export

def md_to_docx(md_text, path):
    """Render the Markdown report into a .docx file (RTL, styled)."""
    from docx import Document
    from docx.shared import Pt

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Tahoma"
    style.font.size = Pt(11)

    def set_rtl(par):
        from docx.oxml.ns import qn
        pPr = par._p.get_or_add_pPr()
        bidi = pPr.makeelement(qn("w:bidi"), {})
        pPr.append(bidi)

    in_table = False
    table_rows = []

    def flush_table():
        nonlocal table_rows, in_table
        if not table_rows:
            return
        rows = table_rows
        table = doc.add_table(rows=len(rows), cols=len(rows[0]))
        table.style = "Table Grid"
        for ri, row in enumerate(rows):
            for ci, cell in enumerate(row):
                c = table.cell(ri, ci)
                c.text = ""
                p = c.paragraphs[0]
                run = p.add_run(cell)
                run.font.size = Pt(9)
                if ri == 0:
                    run.bold = True
        table_rows = []
        in_table = False

    for raw in md_text.split("\n"):
        line = raw.rstrip()
        if line.strip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue
            table_rows.append(cells)
            in_table = True
            continue
        if in_table:
            flush_table()
        clean = re.sub(r"\*\*(.+?)\*\*", r"\1", line)
        clean = re.sub(r"`(.+?)`", r"\1", clean)
        if line.startswith("# "):
            h = doc.add_heading(clean[2:], level=0)
        elif line.startswith("## "):
            h = doc.add_heading(clean[3:], level=1)
        elif line.startswith("### "):
            h = doc.add_heading(clean[4:], level=2)
        elif line.strip().startswith(("- ", "* ")):
            p = doc.add_paragraph(clean[2:].strip(), style="List Bullet")
        elif not line.strip():
            continue
        else:
            p = doc.add_paragraph(clean)
        try:
            set_rtl(p)
        except Exception:
            pass
    if in_table:
        flush_table()
    doc.save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="report.html")
    ap.add_argument("--db", default=os.path.join("data", "tasks.db"))
    args = ap.parse_args()

    users, tasks, updates = collect_data(args.db)
    if not tasks:
        print("هیچ کاری در دیتابیس نیست؛ گزارشی تولید نمی‌شود.")
        sys.exit(1)
    snapshot = build_snapshot(users, tasks, updates)
    print("در حال ارسال به LLM (%s)…" % LLM_MODEL)
    md = call_llm(snapshot)
    html = render_html(md)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html)
    txt_path = args.out.rsplit(".", 1)[0] + ".txt"
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(md)
    print("گزارش ذخیره شد: %s (و %s)" % (args.out, txt_path))


if __name__ == "__main__":
    main()
