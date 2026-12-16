"""
מייל האוניברסיטה מהאאוטלוק (bot/outlook.py), בלי רשת:
  כניסה בקוד (device code), המתנה, הצלחה וכישלונות; סריקה שמכניסה רק שולחים של האוניברסיטה, בלי כפילויות;
  טוקן שפג; וסיכום המייל בהודעת הבוקר שממשיך לעבוד גם כשהאאוטלוק נופל.
הרצה: python3 -m tests.outlook_test
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from bot import outlook as OL  # noqa: E402
from bot.adapters import Permanent  # noqa: E402
from bot.core import command_of  # noqa: E402
from tests.features_test import bot_of, make_env  # noqa: E402

FAILS: list[str] = []


def check(cond, msg):
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def mail(mid, addr, subject, rcv, name="", draft=False, att=False):
    return {"id": mid, "from": {"emailAddress": {"address": addr, "name": name}}, "subject": subject,
            "receivedDateTime": rcv, "body": {"content": f"גוף של {subject}\n\n\n\nסוף"}, "hasAttachments": att, "isDraft": draft}


class FakeOutlook:
    def __init__(self):
        self.polls = []          # תשובות לפי הסדר
        self.inbox = []
        self.refresh_error = None
        self.refreshed = 0
        self.since_asked = []

    def device_code(self):
        return {"device_code": "DEV", "user_code": "ABCD-1234", "verification_uri": "https://microsoft.com/devicelogin", "expires_in": 900}

    def poll(self, device_code):
        return self.polls.pop(0) if self.polls else {"error": "authorization_pending"}

    def refresh(self, rt):
        if self.refresh_error:
            raise Permanent(self.refresh_error)
        self.refreshed += 1
        return {"access_token": "AT", "refresh_token": f"RT{self.refreshed}"}

    def messages_since(self, token, since):
        self.since_asked.append(since)
        return [m for m in self.inbox if m["receivedDateTime"] >= since]

    def attachment_names(self, token, mid):
        return ["הנחיות.pdf"]


def env(llm=True):
    e = make_env("2026-11-03T07:00")
    if not llm:
        e["llm"] = None
    return e


def bot(e, ol):
    b = bot_of(e)
    b.outlook = ol
    b.load_state()
    return b


def main():
    print("== פקודה")
    check(command_of("אאוטלוק") == "אאוטלוק" and command_of("/outlook") == "/outlook", "'אאוטלוק' and /outlook are commands")
    check(command_of("אאוטלוק לא עובד לי") is None, "a sentence with the word is not the command")

    print("== בלי MS_CLIENT_ID")
    e = env()
    b = bot(e, None)
    b.outlook_login_start()
    check("MS_CLIENT_ID" in e["tg"].sent[-1]["text"], "no client id: explains what is missing")
    check(b.outlook_sync() == 0, "no client id: sync does nothing")

    print("== כניסה")
    e, ol = env(), FakeOutlook()
    b = bot(e, ol)
    b.outlook_login_start()
    msg = e["tg"].sent[-1]["text"]
    check("ABCD-1234" in msg and "microsoft.com/devicelogin" in msg, "sends the code and Microsoft's link")
    check(e["store"].kv_get(OL.DEVICE_KEY), "pending login stored")
    n = len(e["tg"].sent)
    b.outlook_poll()
    check(len(e["tg"].sent) == n and e["store"].kv_get(OL.DEVICE_KEY), "pending: silent, still waiting")
    ol.polls = [{"access_token": "AT", "refresh_token": "RT0"}]
    b.outlook_poll()
    check("✅ מחובר" in e["tg"].sent[-1]["text"], "success message")
    check(json.loads(e["store"].kv_get(OL.TOKEN_KEY))["refresh_token"] == "RT0", "refresh token saved apart from the state")
    check(not e["store"].kv_get(OL.DEVICE_KEY), "pending login cleared")
    check(b.st["bot"]["outlook_since"] == "2026-11-01T05:00:00Z", "first scan looks back two days (UTC, Graph format)")
    check("RT0" not in json.dumps(b.st), "token is not in the bot state (or its daily backups)")

    print("== כניסה שנכשלה")
    for res, want in [({"error": "authorization_declined", "error_description": "AADSTS65001: consent"}, "מחלקת המחשוב"),
                      ({"error": "authorization_declined"}, "בוטלה"),
                      ({"error": "expired_token"}, "פג")]:
        e, ol = env(), FakeOutlook()
        b = bot(e, ol)
        b.outlook_login_start()
        ol.polls = [res]
        b.outlook_poll()
        check(want in e["tg"].sent[-1]["text"] and not e["store"].kv_get(OL.TOKEN_KEY), f"{res['error']}: says '{want}', no token")

    print("== סריקה")
    e, ol = env(llm=False), FakeOutlook()
    b = bot(e, ol)
    e["store"].kv_set(OL.TOKEN_KEY, json.dumps({"refresh_token": "RT0"}))
    b.st["bot"]["outlook_since"] = "2026-11-01T05:00:00Z"
    ol.inbox = [
        mail("1", "Moodlenoreply@runi.ac.il", "מועד הגשה: מטלה 3", "2026-11-02T08:00:00Z", att=True),
        mail("2", "lecturer@post.runi.ac.il", "שינוי חדר", "2026-11-02T09:00:00Z", name="ד\"ר כהן"),
        mail("3", "shop@example.com", "מבצע", "2026-11-02T10:00:00Z"),
        mail("4", "someone@runi.ac.il.evil.com", "התחזות", "2026-11-02T11:00:00Z"),
        mail("5", "x@runi.ac.il", "טיוטה", "2026-11-02T12:00:00Z", draft=True),
        mail("6", "old@runi.ac.il", "ישן", "2026-10-20T12:00:00Z"),
    ]
    added = b.outlook_sync()
    q = [json.loads(x) for x in e["store"].mail]
    check(added == 2 and [m["id"] for m in q] == ["ol:1", "ol:2"], f"only university senders, no drafts, no old mail ({[m['id'] for m in q]})")
    check(q[0]["attachments"] == ["הנחיות.pdf"] and "\n\n\n" not in q[0]["body"], "attachment names, tidy body")
    check(q[1]["from"].startswith("ד\"ר כהן <lecturer@post.runi.ac.il>"), "sender name and address")
    check(b.st["bot"]["outlook_since"] == "2026-11-02T12:00:00Z", "next scan starts at the newest mail seen")
    check(json.loads(e["store"].kv_get(OL.TOKEN_KEY))["refresh_token"] == "RT1", "rotated refresh token saved")
    check(b.outlook_sync() == 0 and len(e["store"].mail) == 2, "second scan adds no duplicates")

    print("== בהודעת הבוקר")
    lines = b.process_mail()
    check(lines and "2 מיילים" in lines[0], f"morning mail section lists the Outlook mail ({lines[:1]})")
    b.ack_mail()
    check(e["store"].mail == [], "queue emptied after the morning message")
    ol.inbox.append(mail("7", "Moodlenoreply@runi.ac.il", "new content", "2026-11-03T06:00:00Z"))
    lines = b.process_mail()
    check(lines and "1 מיילים" in lines[0], "next morning: only the new mail")
    b.ack_mail()
    check(b.process_mail() == [], "nothing new: no mail section")

    print("== טוקן שפג")
    ol.refresh_error = "outlook token: 400 invalid_grant AADSTS700082: expired"
    e["store"].mail_push([json.dumps({"id": "g1", "from": "x@runi.ac.il", "subject": "מה-Gmail", "body": ""})])
    lines = b.process_mail()
    check(any("החיבור לאאוטלוק פג" in m["text"] for m in e["tg"].sent), "tells him once to sign in again")
    check(not e["store"].kv_get(OL.TOKEN_KEY), "dead token removed")
    check(lines and "1 מיילים" in lines[0], "morning mail still works with what is already queued")
    check(any(x.startswith("outlook sync:") for x in b.log), "failure logged")

    print("\n" + ("ALL PASS" if not FAILS else f"{len(FAILS)} FAIL"))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
