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

    print("קריאה דרך Apps Script (בלי Google Cloud)")

    class Resp:
        def __init__(self, code, body):
            self.status_code, self.body = code, body

        def json(self):
            if isinstance(self.body, str):
                raise ValueError("not json")
            return self.body
    calls = []
    rows = [["w1", iso(b3, 1), "Moodlenoreply@runi.ac.il", "מטלה 9", "עד 30.12", ""],
            ["w2", iso(b3, 2), "spam@gmail.com", "פרסומת", "", ""], ["", "", "", "", "", ""]]
    ws = SM.WebSheet("https://script.example/exec", get=lambda u: calls.append(u) or Resp(200, {"rows": rows}))
    check(ws.values("A2:B") == [["w1", rows[0][1]], ["w2", rows[1][1]], []], "values מהסקריפט")
    check(ws.batch(["A2:F2", "A3:F3", "A9:F9"]) == [[rows[0][:5]], [rows[1][:4]], []], "batch מהסקריפט (בלי תאים ריקים בסוף)")
    check(len(calls) == 1, "קריאה אחת לסקריפט בכל הרצה")
    e7 = make_env("2026-12-21 07:40")
    b7 = bot_of(e7)
    b7.load_state()
    b7.mail_sheet = SM.WebSheet("u", get=lambda u: Resp(200, {"rows": rows}))
    check(b7.sheet_sync() == 1 and json.loads(b7.store.mail[0])["subject"] == "מטלה 9", "מייל מהסקריפט נכנס לתור, רק מהאוניברסיטה")
    b3.mail_sheet = SM.WebSheet("u", get=lambda u: Resp(200, {"rows": rows}))
    check(health_line(b3).startswith("✅"), "בדיקת חיבורים: הסקריפט מחובר")
    b3.mail_sheet = SM.WebSheet("u", get=lambda u: Resp(200, "<html>Sign in</html>"))
    line = health_line(b3)
    check(line.startswith("❌") and "Anyone" in line, f"הסבר על הרשאת הפריסה: {line}")
    b3.mail_sheet = SM.WebSheet("u", get=lambda u: Resp(404, {}))
    check("לא נמצא" in health_line(b3), "הסבר על קישור שגוי")
    check(isinstance(SM.make_sheet("https://x/exec", "id", "{}"), SM.WebSheet), "MAIL_SHEET_URL קודם")
    check(SM.make_sheet("", "", "") is None, "בלי הגדרה: אין גיליון")

    print("build() מחבר את הגיליון")
    import bot.main as M
    saved = {k: os.environ.get(k) for k in ("MAIL_SHEET_URL", "MAIL_SHEET_ID", "UPSTASH_URL", "GITHUB_ACTIONS", "ANTHROPIC_API_KEY")}
    origs = (M.A.Telegram, M.A.Calendar, M.A.Feed)
    try:
        M.A.Telegram = lambda *a: type("T", (), {"chat_id": ""})()
        M.A.Calendar = lambda *a: object()
        M.A.Feed = lambda *a: object()
        for k in saved:
            os.environ.pop(k, None)
        os.environ["MAIL_SHEET_URL"] = "https://script.example/exec"
        bb = M.build()[0]
        check(isinstance(bb.mail_sheet, SM.WebSheet), "build: גיליון דרך הסקריפט")
        os.environ.pop("MAIL_SHEET_URL")
        check(M.build()[0].mail_sheet is None, "build: בלי הגדרה")
    finally:
        M.A.Telegram, M.A.Calendar, M.A.Feed = origs
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    print("במשך היום: מייל חשוב נשלח מיד")
    e4 = make_env("2026-12-21 13:10")
    b4 = bot_of(e4)
    b4.load_state()
    b4.st["bot"]["jobs"]["morning:2026-12-21"] = "done"
    sh4 = FakeSheet([["d1", iso(b4, 0.5), "Moodlenoreply@runi.ac.il", "מטלה 9 בחשבונאות", "להגיש עד 23.12 08:00", ""],
                     ["d2", iso(b4, 0.4), "news@runi.ac.il", "ניוזלטר", "אירועים", ""]])
    b4.mail_sheet = sh4
    e4["llm"].script.append({"items": [
        {"id": "sh:d1", "important": True, "summary": "חשבונאות: מטלה 9, הגשה עד 23.12 08:00",
         "actions": [{"action": "assignment", "course": "intro", "title": "מטלה 9", "due": "2026-12-23"}]},
        {"id": "sh:d2", "important": False, "summary": "ניוזלטר"}]})
    n0 = len(e4["tg"].sent)
    b4.mail_midday()
    out = e4["tg"].sent[n0:]
    msg = next((m for m in out if m["text"].startswith("📧 מייל חדש")), None)
    check(msg is not None and "מטלה 9" in msg["text"] and "ועוד 1" in msg["text"], "הודעה מיידית עם המייל החשוב")
    check(any(a.get("title") == "מטלה 9" for a in b4.st.get("assignments", [])), "המטלה נרשמה")
    check(b4.store.mail == [], "התור התרוקן")
    check({"sh:d1", "sh:d2"} <= set(b4.st["bot"]["mail_seen"]), "סומנו כנראו")

    print("במשך היום: לא בודק שוב לפני חצי שעה, ובלי חדשים לא שולח")
    sh4.rows.append(["d3", iso(b4, 0.1), "x@runi.ac.il", "שינוי חדר", "C110", ""])
    n1 = len(e4["tg"].sent)
    b4.mail_midday()
    check(len(e4["tg"].sent) == n1 and b4.store.mail == [], "פחות מחצי שעה: לא נבדק")

    print("במשך היום: רק מיילים לא חשובים, בלי הודעה")
    b4.now = b4.now + timedelta(minutes=31)
    e4["llm"].script.append({"items": [{"id": "sh:d3", "important": False, "summary": "כללי"}]})
    b4.mail_midday()
    check(len(e4["tg"].sent) == n1, "לא נשלחה הודעה")
    check(b4.store.mail == [] and "sh:d3" in b4.st["bot"]["mail_seen"], "טופל ונוקה")

    print("במשך היום: Claude לא עונה, המייל נשאר בתור בלי הודעה")
    sh4.rows.append(["d4", iso(b4, 0.1), "x@runi.ac.il", "בוחן", "ביום ראשון", ""])
    b4.now = b4.now + timedelta(minutes=31)
    e4["llm"].down = True
    b4.mail_midday()
    e4["llm"].down = False
    check(len(e4["tg"].sent) == n1 and len(b4.store.mail) == 1, "נשאר בתור, בלי הודעת כישלון")

    print("לפני הודעת הבוקר: לא בודקים (היא תסכם)")
    e5 = make_env("2026-12-21 07:20")
    b5 = bot_of(e5)
    b5.load_state()
    b5.mail_sheet = FakeSheet([["z1", iso(b5, 0.5), "x@runi.ac.il", "חשוב", "", ""]])
    b5.mail_midday()
    check(b5.store.mail == [] and not b5.st["bot"].get("sheet_check"), "לא נגע בגיליון")
    print("בשבת (בלי הודעת בוקר): בודקים")
    e6 = make_env("2026-12-19 11:00")
    b6 = bot_of(e6)
    b6.load_state()
    b6.mail_sheet = FakeSheet([["s1", iso(b6, 0.5), "x@runi.ac.il", "שינוי מועד", "", ""]])
    e6["llm"].script.append({"items": [{"id": "sh:s1", "important": True, "summary": "שינוי מועד", "actions": []}]})
    n6 = len(e6["tg"].sent)
    b6.mail_midday()
    check(any(m["text"].startswith("📧 מייל חדש") for m in e6["tg"].sent[n6:]), "נשלח")

    print("\nALL PASS" if not FAILS else f"\n{len(FAILS)} FAILURES")
    return not FAILS


if __name__ == "__main__":
    sys.exit(0 if run() else 1)
