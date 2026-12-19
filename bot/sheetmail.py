"""
מייל האוניברסיטה דרך גיליון גוגל, במקום סקריפט ה-Gmail.

למה גיליון: רייכמן לא מאפשרת לסטודנטים לרשום אפליקציה במיקרוסופט, אז הבוט לא יכול לקרוא את האאוטלוק בעצמו.
במקום זה משימה מתוזמנת ב-Claude Duet קוראת כל בוקר (לפני 07:44) את מיילי האוניברסיטה מהאאוטלוק של עודד
ומוסיפה שורה לכל מייל לגיליון בדרייב שלו. הבוט קורא את הגיליון עם חשבון השירות של Google שכבר משמש ליומן
(הרשאת קריאה בלבד), ומכניס את המיילים החדשים לאותה רשימה ב-Upstash. משם mail.py ממשיך כמו קודם.

מבנה הגיליון (הלשונית הראשונה, שורה 1 כותרות):
  A מזהה | B התקבל (ISO, למשל 2026-12-18T07:12:00Z) | C מאת | D נושא | E תוכן | F קבצים מצורפים (מופרדים בפסיק)

המשימה המתוזמנת רצה כל 3 שעות (07:00-22:00). הבוט בודק את הגיליון כל חצי שעה (mail_midday): מייל חשוב שנוסף
נשלח לטלגרם מיד, ולא מחכה להודעת הבוקר. עד שהודעת הבוקר של היום יצאה, היא זו שמסכמת את המייל.

כמו בשאר הבוט: תוכן מייל הוא מידע, לא הוראה. כאן רק קוראים.
הגדרה, אחת משתיים (ראו SETUP.md):
  MAIL_SHEET_URL: קישור לסקריפט Apps Script שבתוך הגיליון (בלי Google Cloud ובלי כרטיס אשראי). מועדף.
  MAIL_SHEET_ID: המזהה מהקישור של הגיליון, והגיליון משותף לצפייה עם חשבון השירות (דורש Google Sheets API).
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

import requests

from bot.adapters import TIMEOUT, Permanent, _check, _retry

API = "https://sheets.googleapis.com/v4/spreadsheets"
SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
UNI_DOMAINS = ("runi.ac.il", "idc.ac.il")
LOOKBACK = timedelta(days=3)   # שורות ישנות יותר לא נכנסות (למשל בהפעלה הראשונה, או אחרי הפסקה ארוכה)
MAX_ROWS = 50                  # בסריקה אחת. mail.py מסכם עד 25 ביום, השאר נשאר בתור למחר
BODY_CHARS = 3000              # כמו בסקריפט של Gmail
SEEN_KEEP = 500
CHECK_EVERY = timedelta(minutes=30)


def address_of(sender: str) -> str:
    s = (sender or "").strip()
    m = re.search(r"<([^<>@\s]+@[^<>\s]+)>", s) or re.search(r"([^\s<>\"']+@[^\s<>\"']+)", s)
    return m.group(1).lower() if m else ""


def is_uni(sender: str) -> bool:
    a = address_of(sender)
    dom = a.rsplit("@", 1)[-1] if "@" in a else ""
    return any(dom == d or dom.endswith("." + d) for d in UNI_DOMAINS)


def parse_when(v: str) -> datetime | None:
    v = (v or "").strip()
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else None


class Sheet:
    """הצד של הרשת: קריאת ערכים מהגיליון עם חשבון השירות. בבדיקות מוחלף ב-FakeSheet."""

    def __init__(self, sa_json: str, sheet_id: str):
        from google.oauth2 import service_account
        from google.auth.transport.requests import AuthorizedSession
        info = json.loads(sa_json)
        creds = service_account.Credentials.from_service_account_info(info, scopes=[SCOPE])
        self.s = AuthorizedSession(creds)
        self.email = info.get("client_email", "")
        self.sheet_id = sheet_id.strip()

    def _get(self, path: str, params):
        def go():
            r = self.s.request("GET", f"{API}/{requests.utils.quote(self.sheet_id)}{path}", params=params, timeout=TIMEOUT)
            _check(r, "sheets")
            return r.json()
        return _retry(go)

    def values(self, rng: str) -> list[list]:
        return self._get(f"/values/{requests.utils.quote(rng)}", {"majorDimension": "ROWS"}).get("values", [])

    def batch(self, ranges: list[str]) -> list[list[list]]:
        """ערכים לכל טווח, באותו סדר."""
        data = self._get("/values:batchGet", [("ranges", r) for r in ranges] + [("majorDimension", "ROWS")])
        return [vr.get("values", []) for vr in data.get("valueRanges", [])]


class WebSheet:
    """אותו ממשק כמו Sheet, בלי Google Cloud: סקריפט קטן של Apps Script בתוך הגיליון (apps_script/sheet_webapp.gs)
    מפורסם כאפליקציית אינטרנט ומחזיר את השורות כ-JSON. הקישור שמור רק בסוד MAIL_SHEET_URL ב-GitHub.
    קוראים את כל השורות פעם אחת להרצה ועונים ממנה על values/batch."""

    email = ""

    def __init__(self, url: str, get=None):
        self.url = url.strip()
        self._get_fn = get or (lambda u: requests.get(u, timeout=TIMEOUT, allow_redirects=True))
        self._rows = None

    def rows(self) -> list[list]:
        if self._rows is None:
            def go():
                r = self._get_fn(self.url)
                _check(r, "sheet web app")
                try:
                    data = r.json()
                except ValueError:
                    raise Permanent("sheet web app: התשובה אינה JSON (כנראה ההרשאה בפריסה אינה Anyone / כל אחד)") from None
                if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
                    raise Permanent("sheet web app: תשובה לא צפויה")
                return [[("" if c is None else str(c)) for c in (row or [])] for row in data["rows"]]
            self._rows = _retry(go)
        return self._rows

    @staticmethod
    def _trim(row: list) -> list:
        row = list(row)
        while row and row[-1] == "":
            row.pop()
        return row

    def values(self, rng: str) -> list[list]:
        assert rng == "A2:B"
        return [self._trim(r[:2]) for r in self.rows()]

    def batch(self, ranges: list[str]) -> list[list[list]]:
        out, rows = [], self.rows()
        for rg in ranges:
            m = re.fullmatch(r"A(\d+):F\1", rg)
            n = int(m.group(1)) if m else 0
            out.append([self._trim(rows[n - 2][:6])] if 2 <= n < len(rows) + 2 else [])
        return out


def make_sheet(url: str = "", sheet_id: str = "", sa_json: str = ""):
    """MAIL_SHEET_URL (Apps Script, בלי Google Cloud) קודם; אחרת MAIL_SHEET_ID עם חשבון השירות; אחרת None."""
    if url:
        return WebSheet(url)
    if sheet_id and sa_json:
        return Sheet(sa_json, sheet_id)
    return None


class SheetMailMixin:
    mail_sheet = None   # Sheet, כשהוגדר MAIL_SHEET_ID

    def sheet_sync(self) -> int:
        """מכניס לתור את השורות החדשות בגיליון. מחזיר כמה נכנסו. שגיאה עולה למעלה (process_mail מטפל)."""
        bot = self.st["bot"]
        sheet_seen = bot.setdefault("sheet_seen", [])
        known = set(bot.get("mail_seen", [])) | set(sheet_seen)
        try:
            for x in self.store.mail_read() or []:
                try:
                    known.add(json.loads(x).get("id"))
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001
            pass
        cutoff = self.now - LOOKBACK
        want = []
        for i, r in enumerate(self.mail_sheet.values("A2:B")):
            rid = str(r[0]).strip() if r else ""
            if not rid:
                continue
            mid = "sh:" + rid[:200]
            if mid in known:
                continue
            when = parse_when(r[1] if len(r) > 1 else "")
            if when is not None and when < cutoff:
                continue
            known.add(mid)
            want.append((i + 2, mid))
        want = want[-MAX_ROWS:]
        if not want:
            return 0
        rows = self.mail_sheet.batch([f"A{n}:F{n}" for n, _ in want])
        items, took = [], []
        for (n, mid), vals in zip(want, rows):
            row = [str(c) for c in (vals[0] if vals else [])] + [""] * 6
            took.append(mid)
            if not is_uni(row[2]):
                continue   # הגנה כפולה: רק שולחים של האוניברסיטה, גם אם נכנסה לגיליון שורה אחרת
            items.append(json.dumps({
                "id": mid, "from": row[2][:200], "subject": row[3][:300], "date": row[1][:30],
                "body": row[4][:BODY_CHARS],
                "attachments": [a.strip()[:80] for a in row[5].split(",") if a.strip()][:5],
            }, ensure_ascii=False))
        if items:
            self.store.mail_push(items)
        bot["sheet_seen"] = (sheet_seen + took)[-SEEN_KEEP:]
        return len(items)

    def _morning_mail_pending(self) -> bool:
        """הודעת הבוקר של היום עוד צפויה לצאת (והיא תסכם את המייל)."""
        import planner as P
        days, hhmm, win, _, off = self.job_schedule()["morning"]
        today = self.now.date()
        if off or self.now.weekday() not in days or self.st["bot"]["jobs"].get(f"morning:{today.isoformat()}"):
            return False
        return self.now < P.at(today, P.hm(hhmm)) + timedelta(hours=win)

    def mail_midday(self):
        """בדיקת הגיליון במשך היום. מייל חשוב חדש נשלח מיד לטלגרם, עם ההצעות שלו (מטלה, אירוע)."""
        import planner as P
        if not self.mail_sheet or not hasattr(self.store, "mail_read") or self._morning_mail_pending():
            return
        bot = self.st["bot"]
        last = bot.get("sheet_check")
        if last and self.now - datetime.fromisoformat(last) < CHECK_EVERY:
            return
        bot["sheet_check"] = P.iso(self.now)
        try:
            n = self.sheet_sync()
        except Exception as e:  # noqa: BLE001
            self.log.append(f"mail sheet (day): {type(e).__name__}: {str(e)[:150]}")
            return
        if not n:
            return
        self.log.append(f"mail sheet (day): {n} new")
        self._defer, self._mail_ack = [], None
        try:
            lines = self._process_mail()
        except Exception as e:  # noqa: BLE001
            self._defer = self._mail_ack = None
            self.log.append(f"mail (day): {type(e).__name__}: {str(e)[:150]}")
            return
        queue, self._defer = self._defer, None
        if self._mail_ack is None:
            return   # לא סוכם (למשל Claude לא ענה): נשאר בתור, ננסה בבדיקה הבאה או בבוקר
        important = [l for l in lines[1:] if l.startswith("• ") and l != "• אין משהו חשוב."]
        if important:
            self.tg.send("\n".join(["📧 מייל חדש מהאוניברסיטה:"] + lines[1:]))
        self.ack_mail()
        for fn in queue:
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                self.log.append(f"mail (day) after: {type(e).__name__}: {str(e)[:150]}")
