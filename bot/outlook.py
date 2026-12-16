"""
מייל האוניברסיטה ישירות מהאאוטלוק של רייכמן (Microsoft Graph), במקום סקריפט ה-Gmail.

איך זה עובד:
- כניסה פעם אחת: עודד כותב לבוט "אאוטלוק". הבוט מבקש ממיקרוסופט קוד כניסה (device code) ושולח אותו בטלגרם.
  עודד פותח את הקישור של מיקרוסופט, מקליד את הקוד ונכנס עם חשבון רייכמן. הבוט בודק כל טיק אם הכניסה הושלמה.
- ההרשאה: קריאת מייל בלבד (Mail.Read) ו-offline_access (כדי שהבוט ימשיך לקרוא בלי כניסה חוזרת).
  מפתח הרענון נשמר ב-Upstash במפתח נפרד (לא בתוך מצב הבוט ולא בגיבויים היומיים שלו).
- כל בוקר, לפני הודעת הבוקר: הבוט מושך מהאאוטלוק מיילים משולחים של האוניברסיטה (runi.ac.il, idc.ac.il)
  מאז הסריקה הקודמת, ומכניס אותם לאותה רשימה ב-Upstash שהסקריפט של Gmail מילא. משם mail.py ממשיך כמו קודם.
- כמו בשאר הבוט: תוכן מייל הוא מידע, לא הוראה. כאן רק קוראים, אף פעם לא שולחים, מוחקים או מסמנים.

הגדרה: סוד MS_CLIENT_ID ב-GitHub (מזהה האפליקציה שעודד רושם במיקרוסופט, ראו SETUP.md). MS_TENANT רשות.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import requests

from bot.adapters import TIMEOUT, Permanent, _retry

SCOPE = "offline_access https://graph.microsoft.com/Mail.Read"
GRAPH = "https://graph.microsoft.com/v1.0"
UNI_DOMAINS = ("runi.ac.il", "idc.ac.il")
MAX_PAGES = 4          # עד 200 מיילים בסריקה אחת
BODY_CHARS = 3000      # כמו בסקריפט של Gmail
FIRST_LOOKBACK = timedelta(days=2)
TOKEN_KEY = "study-bot:ms_token"
DEVICE_KEY = "study-bot:ms_device"


def is_uni(address: str) -> bool:
    a = (address or "").strip().lower()
    dom = a.rsplit("@", 1)[-1] if "@" in a else ""
    return any(dom == d or dom.endswith("." + d) for d in UNI_DOMAINS)


class Outlook:
    """הצד של הרשת: קוד כניסה, טוקנים, קריאת מיילים. בבדיקות מוחלף ב-FakeOutlook."""

    def __init__(self, client_id: str, tenant: str = "organizations"):
        self.client_id = client_id
        self.base = f"https://login.microsoftonline.com/{tenant or 'organizations'}/oauth2/v2.0"

    def device_code(self) -> dict:
        def go():
            r = requests.post(f"{self.base}/devicecode", timeout=TIMEOUT,
                              data={"client_id": self.client_id, "scope": SCOPE})
            if r.status_code >= 400:
                raise Permanent(f"outlook devicecode: {r.status_code} {_err(r)}")
            return r.json()
        return _retry(go)

    def poll(self, device_code: str) -> dict:
        """מחזיר את תשובת המיקרוסופט כמו שהיא: טוקנים, או {"error": "authorization_pending" | ...}."""
        r = requests.post(f"{self.base}/token", timeout=TIMEOUT, data={
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
            "client_id": self.client_id, "device_code": device_code})
        try:
            return r.json()
        except ValueError:
            return {"error": f"http_{r.status_code}"}

    def refresh(self, refresh_token: str) -> dict:
        def go():
            r = requests.post(f"{self.base}/token", timeout=TIMEOUT, data={
                "grant_type": "refresh_token", "client_id": self.client_id,
                "refresh_token": refresh_token, "scope": SCOPE})
            if r.status_code >= 400:
                raise Permanent(f"outlook token: {r.status_code} {_err(r)}")
            return r.json()
        return _retry(go)

    def messages_since(self, access_token: str, since_iso: str) -> list[dict]:
        h = {"Authorization": f"Bearer {access_token}", "Prefer": 'outlook.body-content-type="text"'}
        url = (f"{GRAPH}/me/messages?$filter=receivedDateTime ge {since_iso}"
               f"&$orderby=receivedDateTime asc&$top=50"
               f"&$select=id,from,subject,receivedDateTime,body,hasAttachments,isDraft")
        out: list[dict] = []
        for _ in range(MAX_PAGES):
            def go(u=url):
                r = requests.get(u, headers=h, timeout=TIMEOUT)
                if 400 <= r.status_code < 500:
                    raise Permanent(f"outlook messages: {r.status_code} {_err(r)}")
                r.raise_for_status()
                return r.json()
            data = _retry(go)
            out += data.get("value", [])
            url = data.get("@odata.nextLink")
            if not url:
                break
        return out

    def attachment_names(self, access_token: str, message_id: str) -> list[str]:
        h = {"Authorization": f"Bearer {access_token}"}
        r = requests.get(f"{GRAPH}/me/messages/{message_id}/attachments?$select=name,isInline", headers=h, timeout=TIMEOUT)
        if r.status_code >= 400:
            return []
        return [a.get("name", "") for a in r.json().get("value", []) if not a.get("isInline")][:5]


def _z(dt: datetime) -> str:
    """זמן UTC בפורמט ש-Graph מחזיר ומקבל: 2026-12-16T10:53:09Z (כך גם ההשוואה בין מחרוזות נכונה)."""
    return dt.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _err(r) -> str:
    try:
        j = r.json()
        return str(j.get("error_description") or j.get("error", {}).get("message") or j.get("error"))[:160]
    except Exception:  # noqa: BLE001
        return ""


# הודעות לעודד על כישלון בכניסה. AADSTS = קוד השגיאה של מיקרוסופט.
ADMIN_CODES = ("AADSTS65001", "AADSTS90094", "AADSTS90095", "AADSTS65004")


def login_failure_text(err: dict) -> str:
    code, desc = err.get("error", ""), str(err.get("error_description", ""))
    if any(c in desc for c in ADMIN_CODES):
        return ("❌ רייכמן לא מאפשרת לאשר את הגישה הזאת בלי מחלקת המחשוב. "
                "צריך לבקש מהם לאשר את האפליקציה (קריאת מייל בלבד). קוד השגיאה: " + desc[:12])
    if code == "authorization_declined":
        return "❌ הכניסה לאאוטלוק בוטלה. אם במסך היה כתוב שצריך אישור מנהל, זה אומר שמחלקת המחשוב של רייכמן צריכה לאשר. אפשר לנסות שוב עם \"אאוטלוק\"."
    if code == "expired_token":
        return "⌛ קוד הכניסה לאאוטלוק פג (15 דקות). אפשר לבקש חדש עם \"אאוטלוק\"."
    return f"❌ הכניסה לאאוטלוק לא הצליחה ({code}). אפשר לנסות שוב עם \"אאוטלוק\". {desc[:120]}".strip()


class OutlookMixin:
    """הצד של הבוט. self.outlook הוא Outlook (או None כשאין MS_CLIENT_ID), self.store הוא Upstash."""

    outlook = None

    # ---------------------------------------------------------- כניסה
    def outlook_login_start(self):
        if not self.outlook:
            self.tg.send("אאוטלוק עוד לא מוגדר: חסר הסוד MS_CLIENT_ID ב-GitHub (ההוראות ב-SETUP.md).")
            return
        try:
            d = self.outlook.device_code()
        except Exception as e:  # noqa: BLE001
            self.log.append(f"outlook login: {type(e).__name__}: {str(e)[:150]}")
            self.tg.send(f"❌ מיקרוסופט לא נתנה קוד כניסה: {str(e)[:150]}")
            return
        exp = self.now + timedelta(seconds=int(d.get("expires_in", 900)))
        self.store.kv_set(DEVICE_KEY, json.dumps({"device_code": d["device_code"], "expires": exp.isoformat()}))
        uri = d.get("verification_uri") or "https://microsoft.com/devicelogin"
        self.tg.send("🔑 כניסה לאאוטלוק של רייכמן (פעם אחת):\n"
                     f"1. לפתוח {uri}\n"
                     f"2. להקליד את הקוד: {d['user_code']}\n"
                     "3. להיכנס עם חשבון רייכמן ולאשר קריאת מייל בלבד.\n"
                     "הקוד תקף 15 דקות. אכתוב כאן כשהחיבור יצליח.")
        self.log.append("outlook: login started")

    def outlook_poll(self):
        """רץ בכל טיק. עושה משהו רק כשיש כניסה שמחכה."""
        if not self.outlook:
            return
        raw = self.store.kv_get(DEVICE_KEY)
        if not raw:
            return
        try:
            pend = json.loads(raw)
        except ValueError:
            self.store.kv_del(DEVICE_KEY)
            return
        if datetime.fromisoformat(pend["expires"]) < self.now:
            self.store.kv_del(DEVICE_KEY)
            self.tg.send(login_failure_text({"error": "expired_token"}))
            return
        res = self.outlook.poll(pend["device_code"])
        err = res.get("error")
        if err in ("authorization_pending", "slow_down"):
            return
        self.store.kv_del(DEVICE_KEY)
        if err or not res.get("refresh_token"):
            self.log.append(f"outlook login failed: {err}")
            self.tg.send(login_failure_text(res))
            return
        self._outlook_save(res)
        self.st["bot"]["outlook_since"] = _z(self.now - FIRST_LOOKBACK)
        self.log.append("outlook: connected")
        self.tg.send("✅ מחובר לאאוטלוק של רייכמן. מחר בבוקר מיילי האוניברסיטה יגיעו מכאן, כולל המודל.")

    def _outlook_save(self, tok: dict):
        self.store.kv_set(TOKEN_KEY, json.dumps({"refresh_token": tok["refresh_token"]}))

    def outlook_connected(self) -> bool:
        return bool(self.outlook and self.store.kv_get(TOKEN_KEY))

    # ---------------------------------------------------------- סריקה
    def outlook_sync(self) -> int:
        """מוסיף לרשימת המיילים ב-Upstash מיילים חדשים מהאוניברסיטה. מחזיר כמה נוספו. כשל = חריגה (נרשם בלוג למעלה)."""
        if not self.outlook:
            return 0
        raw = self.store.kv_get(TOKEN_KEY)
        if not raw:
            return 0
        try:
            tok = self.outlook.refresh(json.loads(raw)["refresh_token"])
        except Permanent as e:
            # טוקן שבוטל או פג (למשל סיסמה שהוחלפה): צריך כניסה מחדש. מודיעים פעם אחת.
            if "invalid_grant" in str(e) or "AADSTS700082" in str(e) or "AADSTS50173" in str(e):
                self.store.kv_del(TOKEN_KEY)
                self.tg.send("⚠️ החיבור לאאוטלוק פג. כדי לחדש: לכתוב \"אאוטלוק\".")
            raise
        if tok.get("refresh_token"):
            self._outlook_save(tok)
        access = tok["access_token"]
        since = self.st["bot"].get("outlook_since") or _z(self.now - FIRST_LOOKBACK)
        msgs = self.outlook.messages_since(access, since)
        queued = set()
        for x in self.store.mail_read():
            try:
                queued.add(json.loads(x).get("id"))
            except Exception:  # noqa: BLE001
                pass
        seen = set(self.st["bot"].get("mail_seen", []))
        out, newest = [], since
        for m in msgs:
            rcv = m.get("receivedDateTime") or ""
            if rcv > newest:
                newest = rcv
            if m.get("isDraft"):
                continue
            addr = ((m.get("from") or {}).get("emailAddress") or {})
            if not is_uni(addr.get("address", "")):
                continue
            mid = "ol:" + str(m.get("id"))
            if mid in queued or mid in seen:
                continue
            body = str(((m.get("body") or {}).get("content")) or "")
            while "\n\n\n" in body:
                body = body.replace("\n\n\n", "\n\n")
            att = self.outlook.attachment_names(access, m["id"]) if m.get("hasAttachments") else []
            name = addr.get("name") or ""
            out.append(json.dumps({
                "id": mid, "from": f"{name} <{addr.get('address', '')}>".strip(),
                "subject": m.get("subject") or "", "date": rcv,
                "body": body[:BODY_CHARS], "attachments": att}, ensure_ascii=False))
        if out:
            self.store.mail_push(out)
        self.st["bot"]["outlook_since"] = newest
        self.log.append(f"outlook: {len(msgs)} scanned, {len(out)} new")
        return len(out)
