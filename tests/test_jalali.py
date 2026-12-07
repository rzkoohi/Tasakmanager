# -*- coding: utf-8 -*-
import os
import sys
from datetime import date, datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jalali  # noqa: E402


def test_required_vectors():
    assert jalali.to_jalali(date(2026, 12, 6)) == (1405, 9, 15)
    assert jalali.to_jalali(date(2026, 3, 21)) == (1405, 1, 1)
    assert jalali.is_leap(1403) is True
    assert jalali.is_leap(1404) is False
    assert jalali.to_gregorian(1403, 12, 30) == date(2025, 3, 20)
    assert jalali.to_gregorian(1404, 12, 29) == date(2026, 3, 20)  # non-leap 1404


def test_leap_years():
    for jy, expected in [(1399, True), (1400, False), (1403, True),
                         (1408, True), (1391, True)]:
        assert jalali.is_leap(jy) is expected, jy


def test_roundtrip_1380_to_1420():
    cur = jalali.to_gregorian(1380, 1, 1)
    end = jalali.to_gregorian(1421, 1, 1)
    days = 0
    while cur < end:
        jy, jm, jd = jalali.to_jalali(cur)
        assert jalali.to_gregorian(jy, jm, jd) == cur
        days += 1
        cur += timedelta(days=1)
    assert days > 14900


def test_month_lengths():
    assert jalali.month_length(1403, 6) == 31
    assert jalali.month_length(1403, 7) == 30
    assert jalali.month_length(1403, 12) == 30   # leap
    assert jalali.month_length(1404, 12) == 29


def test_fa_digits():
    assert jalali.fa_digits("1405") == "۱۴۰۵"
    assert jalali.fa_digits("017:30") == "۰۱۷:۳۰"


def test_format_datetime_persian():
    # 2026-12-06 14:00 UTC == 17:30 Tehran
    out = jalali.format_datetime(datetime(2026, 12, 6, 14, 0,
                                          tzinfo=timezone.utc))
    assert out == "۱۵ آذر ۱۴۰۵، ساعت ۱۷:۳۰", out


def test_tehran_offset_is_fixed():
    assert jalali.TEHRAN.utcoffset(None) == timedelta(hours=3, minutes=30)


def test_weekday_index_saturday_first():
    assert jalali.weekday_index(date(2026, 12, 5)) == 0  # Saturday
    assert jalali.weekday_index(date(2026, 12, 11)) == 6  # Friday
