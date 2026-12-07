# -*- coding: utf-8 -*-
"""Cross-check the date picker's JS weekday math against Python.

Uses node if available (skipped otherwise). Guards against column-alignment
bugs like 'Sunday shown under جمعه (Friday)'.
"""
import json
import os
import shutil
import subprocess
import sys
from datetime import date, timedelta

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DP = os.path.join(ROOT, "static", "js", "datepicker.js")

sys.path.insert(0, ROOT)
import jalali  # noqa: E402


def _core_source():
    src = open(DP, encoding="utf-8").read()
    start = src.index("var BREAKS")
    end = src.index("/* ---- Widget ---- */")
    return src[start:end]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_js_weekday_matches_python(tmp_path):
    # 60 days around the reported bug window (Dec 2026) + random anchors
    cases = []
    d = date(2026, 11, 15)
    for i in range(60):
        cur = d + timedelta(days=i)
        cases.append({"y": cur.year, "m": cur.month, "day": cur.day,
                      "expected": jalali.weekday_index(cur)})
    for iso in [(2026, 12, 5), (2026, 12, 6), (2026, 12, 11),
                (2026, 3, 21), (2026, 12, 1)]:
        cur = date(*iso)
        cases.append({"y": cur.year, "m": cur.month, "day": cur.day,
                      "expected": jalali.weekday_index(cur)})

    script = _core_source() + """
var cases = CASES;
for (var i = 0; i < cases.length; i++) {
  var c = cases[i];
  var got = gweekdaySat0({year: c.y, month: c.m, day: c.day});
  if (got !== c.expected) {
    console.error('MISMATCH ' + JSON.stringify(c) + ' got ' + got);
    process.exit(1);
  }
}
// explicit anchors: Sunday 2026-12-06 must be column 1 (یکشنبه), not 6 (جمعه)
if (gweekdaySat0({year:2026,month:12,day:6}) !== 1) { console.error('sunday anchor'); process.exit(1); }
if (gweekdaySat0({year:2026,month:12,day:5}) !== 0) { console.error('saturday anchor'); process.exit(1); }
if (gweekdaySat0({year:2026,month:12,day:11}) !== 6) { console.error('friday anchor'); process.exit(1); }
console.log('OK ' + cases.length);
""".replace("CASES", json.dumps(cases))

    js_file = tmp_path / "wd.js"
    js_file.write_text(script, encoding="utf-8")
    out = subprocess.run(["node", str(js_file)], capture_output=True, text=True,
                         timeout=30)
    assert out.returncode == 0, out.stderr
    assert out.stdout.startswith("OK")


def test_python_weekday_anchors():
    assert jalali.weekday_index(date(2026, 12, 6)) == 1   # Sunday != Friday
    assert jalali.weekday_index(date(2026, 12, 5)) == 0   # Saturday
    assert jalali.weekday_index(date(2026, 12, 11)) == 6  # Friday
