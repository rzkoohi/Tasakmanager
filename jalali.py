# -*- coding: utf-8 -*-
"""Self-contained Jalali (Shamsi) <-> Gregorian conversion and Persian formatting.

No external dependencies. The conversion algorithm is the well-known
jalaali algorithm (22-year-ish arithmetic breaks). Leap-year aware.
"""
import math
from datetime import date, datetime, timedelta, timezone

# Iran abolished DST; fixed UTC+03:30.
TEHRAN = timezone(timedelta(hours=3, minutes=30), name="Asia/Tehran (fixed +03:30)")


def _div(a, b):
    return int(math.floor(a / float(b)))


def _mod(a, b):
    return a - _div(a, b) * b


# Jalali year breaks (jalaali algorithm).
_BREAKS = [-61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210,
           1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178]


def jal_cal(jy):
    """Return dict with 'leap' (0 = leap year), 'gy' and 'march' for a Jalali year."""
    bl = len(_BREAKS)
    if jy < _BREAKS[0] or jy >= _BREAKS[-1]:
        raise ValueError("Jalali year out of supported range: %r" % (jy,))
    gy = jy + 621
    leap_j = -14
    jp = _BREAKS[0]
    jump = 0
    for i in range(1, bl):
        jm = _BREAKS[i]
        jump = jm - jp
        if jy < jm:
            break
        leap_j = leap_j + _div(jump, 33) * 8 + _div(_mod(jump, 33), 4)
        jp = jm
    n = jy - jp
    leap_j = leap_j + _div(n, 33) * 8 + _div(_mod(n, 33) + 3, 4)
    if _mod(jump, 33) == 4 and jump - n == 4:
        leap_j += 1
    leap_g = _div(gy, 4) - _div((_div(gy, 100) + 1) * 3, 4) - 150
    march = 20 + leap_j - leap_g
    if jump - n < 6:
        n = n - jump + _div(jump + 4, 33) * 33
    leap = _mod(_mod(n + 1, 33) - 1, 4)
    if leap == -1:
        leap = 4
    return {"leap": leap, "gy": gy, "march": march}


def is_leap(jy):
    return jal_cal(jy)["leap"] == 0


def g2d(gy, gm, gd):
    """Gregorian date -> Julian day number (Fliegel-Van Flandern)."""
    a = (14 - gm) // 12
    y = gy + 4800 - a
    m = gm + 12 * a - 3
    return (gd + (153 * m + 2) // 5 + 365 * y + y // 4
            - y // 100 + y // 400 - 32045)


def d2g(jdn):
    """Julian day number -> (gy, gm, gd)."""
    a = jdn + 32044
    b = (4 * a + 3) // 146097
    c = a - (146097 * b) // 4
    d = (4 * c + 3) // 1461
    e = c - (1461 * d) // 4
    m = (5 * e + 2) // 153
    day = e - (153 * m + 2) // 5 + 1
    month = m + 3 - 12 * (m // 10)
    year = 100 * b + d - 4800 + m // 10
    return year, month, day


def j2d(jy, jm, jd):
    """Jalali date -> Julian day number."""
    r = jal_cal(jy)
    return (g2d(r["gy"], 3, r["march"])
            + (jm - 1) * 31 - _div(jm, 7) * (jm - 7) + jd - 1)


def d2j(jdn):
    """Julian day number -> (jy, jm, jd)."""
    gy, _gm, _gd = d2g(jdn)
    jy = gy - 621
    r = jal_cal(jy)
    jdn1f = g2d(gy, 3, r["march"])
    kd = jdn - jdn1f
    if kd >= 0:
        if kd <= 185:
            jm = 1 + _div(kd, 31)
            if jm > 6:
                jm += 1
            jd = _mod(kd, 31) + 1
            return jy, jm, jd
        kd -= 186
    else:
        jy -= 1
        kd += 179
        if r["leap"] == 1:
            kd += 1
    jm = 7 + _div(kd, 30)
    jd = _mod(kd, 30) + 1
    return jy, jm, jd


def month_length(jy, jm):
    if 1 <= jm <= 6:
        return 31
    if 7 <= jm <= 11:
        return 30
    return 30 if is_leap(jy) else 29


def to_gregorian(jy, jm, jd):
    """Jalali (jy, jm, jd) -> datetime.date. Raises ValueError on invalid input."""
    if not (1 <= jm <= 12):
        raise ValueError("invalid Jalali month: %r" % (jm,))
    if not (1 <= jd <= month_length(jy, jm)):
        raise ValueError("invalid Jalali day: %r" % (jd,))
    gy, gm, gd = d2g(j2d(jy, jm, jd))
    return date(gy, gm, gd)


def to_jalali(gdate):
    """datetime.date (or datetime) -> (jy, jm, jd)."""
    return d2j(g2d(gdate.year, gdate.month, gdate.day))


# ---------------------------------------------------------------- formatting

_TO_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def fa_digits(value):
    """Convert ASCII digits of a value to Persian digits."""
    return str(value).translate(_TO_FA)


MONTHS_FA = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
             "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]
MONTHS_EN = ["Farvardin", "Ordibehesht", "Khordad", "Tir", "Mordad", "Shahrivar",
             "Mehr", "Aban", "Azar", "Dey", "Bahman", "Esfand"]
# Indexed by (python weekday - 5) % 7  => Saturday first.
WEEKDAYS_FA = ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه"]
WEEKDAYS_EN = ["Saturday", "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]


def weekday_index(gdate):
    """Weekday index with Saturday = 0."""
    return (gdate.weekday() - 5) % 7


def format_date(gdate, lang="fa"):
    """Format a datetime.date as Jalali string."""
    jy, jm, jd = to_jalali(gdate)
    if lang == "en":
        return "%s %d, %d" % (MONTHS_EN[jm - 1], jd, jy)
    return "%s %s %s" % (fa_digits(jd), MONTHS_FA[jm - 1], fa_digits(jy))


def format_datetime(dt_utc, lang="fa"):
    """Format an aware UTC datetime as Jalali string in Asia/Tehran.

    fa: «۱۵ آذر ۱۴۰۵، ساعت ۱۷:۳۰»   en: «Azar 15, 1405, 17:30»
    """
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    dt_t = dt_utc.astimezone(TEHRAN)
    jy, jm, jd = to_jalali(dt_t.date())
    clock = "%02d:%02d" % (dt_t.hour, dt_t.minute)
    if lang == "en":
        return "%s %d, %d, %s" % (MONTHS_EN[jm - 1], jd, jy, clock)
    return "%s %s %s، ساعت %s" % (fa_digits(jd), MONTHS_FA[jm - 1],
                                   fa_digits(jy), fa_digits(clock))


def tehran_now():
    return datetime.now(TEHRAN)


def parse_iso_dt(value):
    """Parse an ISO-8601 UTC string from the DB into an aware datetime."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(value)
