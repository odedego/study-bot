"""
python -m bot.main tick    הרצה רגילה (כל 5 דקות מ-GitHub Actions)
python -m bot.main check   בדיקת חיבורים: טלגרם, יומנים, פיד, Upstash, Claude. שולח דוח לטלגרם.
"""
from __future__ import annotations

import os
import sys
import time as _time
from datetime import datetime, timedelta

from bot import adapters as A
from bot import health
from bot.core import Bot, TZ, P
from bot.sheetmail import make_sheet


def env(name, default=""):
    return (os.environ.get(name) or default).strip()


def build(require_chat=True):
    tg = A.Telegram(env("TELEGRAM_TOKEN"), env("TELEGRAM_CHAT_ID"))
    cal = A.Calendar(env("GOOGLE_SA_JSON"))
    feed = A.Feed(env("FEED_URL"))
    if env("UPSTASH_URL"):
        store = A.Upstash(env("UPSTASH_URL"), env("UPSTASH_TOKEN"))
    elif env("GITHUB_ACTIONS"):
        sys.exit("UPSTASH_URL חסר: בלי מקום שמירה הבוט היה מתחיל מאפס בכל הרצה. עוצר.")
    else:
        store = A.FileStore(".state.json")
    llm = A.Claude(env("ANTHROPIC_API_KEY"), env("CLAUDE_MODEL", "claude-sonnet-5-5")) if env("ANTHROPIC_API_KEY") else None
    cfg = {"REVIEWS_CAL": env("REVIEWS_CAL_ID"), "PERSONAL_CAL": env("PERSONAL_CAL_ID")}
    bot = Bot(tg, cal, feed, store, llm, cfg)
    try:
        bot.mail_sheet = make_sheet(env("MAIL_SHEET_URL"), env("MAIL_SHEET_ID"), env("GOOGLE_SA_JSON"))
    except Exception as e:  # noqa: BLE001   הגדרה שבורה של הגיליון לא עוצרת את הבוט
        print(f"mail sheet: {type(e).__name__}: {str(e)[:150]}")
    return bot, tg, cal, feed, store, llm, cfg


ACTIVE_HOURS = (7, 23)   # שעון ישראל. בלילה הבוט לא עושה כלום (מה שנכתב בלילה מטופל ב-07:00)
# אחרי העבודה הרגילה, כל הרצה נשארת "להקשיב" לטלגרם (long polling) עד כ-35 שניות מתחילתה.
# כך תגובה לכפתור או להודעה מגיעה תוך שניות ברוב הדקה, במקום לחכות להרצה הבאה.
LISTEN_UNTIL_S = 35


def annotate(lines: list[str]):
    """שורות הלוג כ-notice של GitHub: נקראות דרך ה-API גם כשאי אפשר להוריד את הלוג המלא (לאבחון מרחוק).
    בלי תוכן אישי: רק סוגי פעולות, ספירות ושגיאות."""
    keep = [l for l in lines if not l.startswith("updates: 0 ")]
    if not keep or not os.environ.get("GITHUB_ACTIONS"):
        return
    msg = "\n".join(l[:300] for l in keep[-40:])
    msg = msg.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::notice title=study-bot::{msg}")


def tick():
    h = datetime.now(TZ).hour
    if not ACTIVE_HOURS[0] <= h < ACTIVE_HOURS[1] and env("FORCE_TICK") != "1":
        print(f"לילה ({h}:xx שעון ישראל): לא רץ")
        return
    t0 = _time.monotonic()
    bot, *_ = build()
    bot.now = bot.now_fn()
    bot.load_state()   # אם זה נכשל: לא ממשיכים ולא שומרים כלום
    try:
        bot.handle_updates()
        if bot.tg.chat_id:
            bot.run_jobs()
            try:
                bot.mail_midday()   # מייל חשוב מהגיליון במשך היום, בלי לחכות להודעת הבוקר
            except Exception as e:  # noqa: BLE001
                bot.log.append(f"mail midday: {type(e).__name__}: {str(e)[:150]}")
            bot.after_deploy(env("GITHUB_SHA")[:7])
            listen(bot, t0)
    finally:
        bot.save_state()
        bot.log.append(f"run {(_time.monotonic() - t0):.0f}s")
        for line in bot.log:
            print(line[:300])
        annotate(bot.log)


def listen(bot, t0: float, until_s: float = LISTEN_UNTIL_S, clock=_time.monotonic):
    """long polling עד until_s שניות מתחילת ההרצה. כל עדכון מטופל מיד ונשמר."""
    while True:
        left = int(until_s - (clock() - t0))
        if left < 3 or not ACTIVE_HOURS[0] <= bot.now_fn().hour < ACTIVE_HOURS[1]:
            return
        bot.now = bot.now_fn()
        bot._personal = bot._pers_raw = None   # שינויים ביומן מאז תחילת ההרצה
        bot.handle_updates(timeout=min(25, left))


def check():
    bot, tg, cal, feed, store, llm, cfg = build()
    res = health.run(tg, cal, feed, store, llm, cfg, datetime.now(TZ), bot=bot)
    text = "🔧 בדיקת חיבורים\n" + "\n".join(res)
    print(text)
    if tg.chat_id:
        tg.send(text)
    else:
        print("TELEGRAM_CHAT_ID חסר: שלח לבוט הודעה, והוא יחזיר לך את המספר בהרצה הבאה.")
    if any(r.startswith("❌") for r in res):
        sys.exit(1)


if __name__ == "__main__":
    {"tick": tick, "check": check}[sys.argv[1] if len(sys.argv) > 1 else "tick"]()
