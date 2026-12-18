"""
מייל האוניברסיטה מגיליון גוגל (bot/sheetmail.py), בלי רשת:
  שורות חדשות נכנסות לתור פעם אחת; שולחים מחוץ לאוניברסיטה ושורות ישנות לא נכנסים; גיליון שלא נקרא
  לא מפיל את הודעת הבוקר; ובדיקת החיבורים מסבירה מה לתקן.
הרצה: python3 -m tests.sheetmail_test
"""
from __future__ import annotations

import json
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from bot import sheetmail as SM  # noqa: E402
from bot import health  # noqa: E402
from bot.adapters import Permanent  # noqa: E402
from tests.features_test import bot_of, make_env  # noqa: E402

FAILS: list[str] = []


def check(cond, msg):
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


class FakeSheet:
    email = "study-bot@proj.iam.gserviceaccount.com"

    def __init__(self, rows=None):
        self.rows = rows or []
        self.error = None
        self.batches = 0

    def values(self, rng):
        if self.error:
            raise self.error
        assert rng == "A2:B"
        return [r[:2] for r in self.rows]

    def batch(self, ranges):
        self.batches += 1
        out = []
        for r in ranges:
            n = int(r.split(":")[0][1:])
            out.append([self.rows[n - 2]] if n - 2 < len(self.rows) else [])
        return out


def iso(b, hours_ago):
    return (b.now - timedelta(hours=hours_ago)).astimezone().isoformat()


def queue(b):
    return [json.loads(x) for x in b.store.mail]


def run():
    print("address_of / is_uni")
    check(SM.is_uni("מודל <Moodlenoreply@runi.ac.il>"), "שם + כתובת בסוגריים")
    check(SM.is_uni("lecturer@post.runi.ac.il"), "תת-דומיין של האוניברסיטה")
    check(SM.is_uni("x@idc.ac.il"), "idc")
    check(not SM.is_uni("someone@gmail.com"), "gmail לא")
    check(not SM.is_uni("evil@runi.ac.il.example.com"), "דומיין שמתחזה")
    check(not SM.is_uni(""), "ריק")

    e = make_env("2026-12-21 07:40")
    b = bot_of(e)
    b.load_state()
    sh = FakeSheet()
    b.mail_sheet = sh
    sh.rows = [
        ["m1", iso(b, 2), "Moodle <Moodlenoreply@runi.ac.il>", "מטלה 8 בחשבונאות", "להגיש עד 24.12 11:00", "מטלה8.pdf, נספח.xlsx"],
        ["m2", iso(b, 1), "promo@gmail.com", "מבצע", "לא רלוונטי", ""],
        ["m3", iso(b, 24 * 5), "x@runi.ac.il", "ישן", "ישן מדי", ""],
        ["", iso(b, 1), "x@runi.ac.il", "בלי מזהה", "", ""],
        ["m4", "", "מרצה <lect@post.runi.ac.il>", "שינוי חדר", "החדר עובר ל-C110", ""],
    ]
    print("סריקה ראשונה")
    n = b.sheet_sync()
    q = queue(b)
    check(n == 2, f"שתי שורות נכנסו ({n})")
    check([m["id"] for m in q] == ["sh:m1", "sh:m4"], "רק שולחים של האוניברסיטה, לא ישנים ולא בלי מזהה")
    check(q[0]["attachments"] == ["מטלה8.pdf", "נספח.xlsx"], "קבצים מצורפים מופרדים")
    check(q[0]["subject"] == "מטלה 8 בחשבונאות" and "24.12" in q[0]["body"], "נושא ותוכן")
    check(set(b.st["bot"]["sheet_seen"]) == {"sh:m1", "sh:m2", "sh:m4"}, "גם שורה שסוננה מסומנת כנראתה")

    print("סריקה שנייה: בלי כפילויות")
    batches = sh.batches
    check(b.sheet_sync() == 0, "אין חדשים")
    check(sh.batches == batches, "לא קורא שורות מלאות כשאין חדשים")
    check(len(b.store.mail) == 2, "התור לא גדל")

    print("מה שכבר בתור לא נכנס שוב, גם אם sheet_seen אבד")
    b.st["bot"]["sheet_seen"] = []
    check(b.sheet_sync() == 0 and len(b.store.mail) == 2, "לא נכנס פעמיים")

    print("שורה חדשה בהמשך")
    sh.rows.append(["m5", iso(b, 0.5), "Moodlenoreply@runi.ac.il", "תרגיל 9 באקסל", "עד 25.12", ""])
    check(b.sheet_sync() == 1 and queue(b)[-1]["id"] == "sh:m5", "נכנסה")

    print("הודעת בוקר: גיליון שנופל לא מפיל את הסיכום")
    e2 = make_env("2026-12-21 07:40")
    b2 = bot_of(e2)
    b2.load_state()
    b2.llm = None
    bad = FakeSheet()
    bad.error = Permanent("sheets: 403 The caller does not have permission")
    b2.mail_sheet = bad
    b2.store.mail = [json.dumps({"id": "g1", "from": "x@runi.ac.il", "subject": "מהתור הקיים", "body": ""})]
    lines = b2.process_mail()
    check(any("גיליון המייל" in l for l in lines), "שורת אזהרה בהודעת הבוקר")
    check(any("מהתור הקיים" in l for l in lines), "מה שבתור עדיין מסוכם")
    check(any("mail sheet: Permanent" in l for l in b2.log), "נרשם בלוג")

    print("הודעת בוקר: מהגיליון עד הסיכום")
    e3 = make_env("2026-12-21 07:40")
    b3 = bot_of(e3)
    b3.load_state()
    b3.llm = None
    b3.mail_sheet = FakeSheet([["k1", iso(b3, 1), "Moodlenoreply@runi.ac.il", "מטלה 8 בחשבונאות", "עד 24.12", ""]])
    lines = b3.process_mail()
    check(any("מטלה 8 בחשבונאות" in l for l in lines), "המייל מהגיליון בהודעת הבוקר")

    print("בדיקת חיבורים")

    def health_line(bot):
        res = health.run(e3["tg"], e3["cal"], e3["feed"], bot.store, None, {"REVIEWS_CAL": "r", "PERSONAL_CAL": "p"}, b3.now, bot=bot)
        return next((r for r in res if "גיליון המייל" in r), "")
    b3.mail_sheet = None
    check("לא הוגדר" in health_line(b3), "לא הוגדר")
    b3.mail_sheet = FakeSheet([["k1", iso(b3, 1), "a@runi.ac.il", "", "", ""]])
    line = health_line(b3)
    check(line.startswith("✅") and "1 שורות" in line, f"מחובר: {line}")
    b3.mail_sheet = FakeSheet([["k1", iso(b3, 24 * 6), "a@runi.ac.il", "", "", ""]])
    check("כמה ימים" in health_line(b3), "אזהרה כשאין שורות חדשות")
    s = FakeSheet()
    s.error = Permanent("sheets: 403 The caller does not have permission")
    b3.mail_sheet = s
    line = health_line(b3)
    check(line.startswith("❌") and s.email in line, f"הסבר על שיתוף: {line}")
    s.error = Permanent("sheets: 403 Google Sheets API has not been used in project 1 before or it is disabled")
    check("Google Sheets API" in health_line(b3), "הסבר על הפעלת ה-API")

    print("\nALL PASS" if not FAILS else f"\n{len(FAILS)} FAILURES")
    return not FAILS


if __name__ == "__main__":
    sys.exit(0 if run() else 1)
