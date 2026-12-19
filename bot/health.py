"""בדיקת חיבורים. רצה מ-Actions (check), מפקודה בטלגרם ("בדיקה"), ופעם אחת אחרי כל עדכון קוד."""
from __future__ import annotations

from datetime import datetime, timedelta

import planner as P


def run(tg, cal, feed, store, llm, cfg: dict, now: datetime, bot=None) -> list[str]:
    res = []

    def step(name, fn):
        try:
            res.append(f"✅ {name}: {fn()}")
        except Exception as e:  # noqa: BLE001
            res.append(f"❌ {name}: {str(e)[:160]}")

    if hasattr(tg, "_call"):
        step("טלגרם", lambda: "@" + tg._call("getMe")["username"])
    step("Google (חשבון שירות)", lambda: getattr(cal, "email", "") or "?")
    step("יומן חזרות", lambda: f"{len(cal.list(cfg['REVIEWS_CAL'], now.isoformat(), (now + timedelta(days=14)).isoformat()))} אירועים בשבועיים הקרובים")
    step("יומן אישי", lambda: f"{len(cal.list(cfg['PERSONAL_CAL'], now.isoformat(), (now + timedelta(days=14)).isoformat()))} אירועים" if cfg.get("PERSONAL_CAL") else "לא הוגדר")

    def role():
        if not cfg.get("PERSONAL_CAL"):
            return "לא הוגדר"
        r = cal.access_role(cfg["PERSONAL_CAL"])
        if r in ("writer", "owner"):
            return "כתיבה (רק אחרי ✅ שלך)"
        raise RuntimeError(f"קריאה בלבד ({r}): הוספה מתמונות ושינויים שאישרת ייכשלו. "
                           "צריך לשנות את השיתוף של חשבון study-bot ל\"ביצוע שינויים באירועים\"")
    step("הרשאה ליומן האישי", role)

    def rev_write():
        body = {"summary": "בדיקת חיבור (נמחק מיד)", "start": {"dateTime": (now + timedelta(days=30)).isoformat()},
                "end": {"dateTime": (now + timedelta(days=30, minutes=5)).isoformat()}}
        eid = cal.create(cfg["REVIEWS_CAL"], body)["id"]
        cal.delete(cfg["REVIEWS_CAL"], eid)
        return "יצירה ומחיקה עובדות"
    step("כתיבה ליומן חזרות", rev_write)

    def feed_ok():
        evs = P.classify(P._parse_ics(feed.fetch()))
        if not evs.lessons:
            raise RuntimeError("הפיד הגיע אבל לא זיהיתי בו שיעורים")
        return f"{len(evs.lessons)} שיעורים בסמסטר"
    step("פיד האוניברסיטה", feed_ok)

    def up():
        if not hasattr(store, "KEY"):
            raise RuntimeError("UPSTASH_URL לא הוגדר")
        return "יש מצב שמור" if store.load() else "ריק (ייטען מצב התחלתי)"
    step("Upstash", up)

    def mail_sheet():
        sh = getattr(bot, "mail_sheet", None) if bot is not None else None
        if not sh:
            return "לא הוגדר (חסר MAIL_SHEET_URL)"
        from bot.sheetmail import parse_when
        try:
            rows = sh.values("A2:B")
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if "sheet web app" in msg:
                if " 401" in msg or " 403" in msg or "JSON" in msg:
                    raise RuntimeError("הסקריפט בגיליון לא פתוח לבוט: בפריסה צריך Who has access = Anyone (SETUP.md, סעיף 6)")
                if " 404" in msg:
                    raise RuntimeError("הקישור ב-MAIL_SHEET_URL לא נמצא: להעתיק שוב את כתובת ה-Web app מהפריסה")
                raise RuntimeError(f"לא הצלחתי לקרוא את הסקריפט בגיליון: {msg[:120]}")
            if " 403" in msg and "has not been used" in msg or "SERVICE_DISABLED" in msg:
                raise RuntimeError("צריך להפעיל את Google Sheets API בפרויקט של חשבון השירות (SETUP.md, סעיף 6)")
            if " 403" in msg or " 404" in msg:
                raise RuntimeError(f"אין גישה לגיליון: לשתף אותו לצפייה עם {getattr(sh, 'email', '') or 'חשבון השירות'}")
            raise
        dates = [d for d in (parse_when(r[1]) for r in rows if len(r) > 1) if d]
        if not dates:
            return f"מחובר, {len(rows)} שורות"
        last = max(dates)
        days = (now - last).days
        warn = " ⚠️ לא נוספו שורות כבר כמה ימים: כדאי לבדוק שהמשימה המתוזמנת רצה" if days >= 4 else ""
        return f"מחובר, {len(rows)} שורות, האחרונה מ-{last.astimezone(now.tzinfo):%d.%m %H:%M}{warn}"
    step("גיליון המייל", mail_sheet)

    def claude_ping():
        if not llm:
            return "לא הוגדר (כפתורים ופקודות בלבד)"
        from bot.adapters import Truncated
        try:
            return llm.complete("ענה במילה אחת", "אמור: תקין", 10).strip() or "?"
        except Truncated:
            return "מגיב"      # הפלט נחתך במגבלה הקטנה של הבדיקה: החיבור עצמו תקין
    step("Claude", claude_ping)

    # פלט מובנה (כלי): אותו מנגנון שפענוח ההודעות משתמש בו
    def claude_tool():
        if not llm:
            return "לא הוגדר"
        import json
        out = json.loads(llm.complete("החזר דרך הכלי: ok=true", "בדיקה", 200,
                                      tool={"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}))
        if not isinstance(out, dict):
            raise RuntimeError("הכלי לא החזיר אובייקט")
        return "תקין"
    step("Claude (פלט מובנה)", claude_tool)
    return res
