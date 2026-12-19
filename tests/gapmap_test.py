"""
מפת הפערים מהשאלון (bot/gapmap.py) נכנסת למפת החומר פעם אחת:
  דירוגים בסולם 1-5, נושאים חלשים מסומנים, חזקים לא נשארים "ממתינים לחזרה",
  דירוג חדש יותר לא נדרס, ולפני יום השאלון לא קורה כלום.
הרצה: python3 -m tests.gapmap_test
"""
from __future__ import annotations

import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from bot import gapmap as G  # noqa: E402
from bot import topics as TOP  # noqa: E402
from tests.features_test import bot_of, make_env  # noqa: E402

FAILS: list[str] = []


def check(cond, msg):
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def topic(st, c, name):
    return TOP.ensure(st, c)[TOP.index_of(st, c, name)]


print("== כל שמות הנושאים קיימים בסילבוס")
st = {}
check(all(TOP.index_of(st, c, n) is not None for c, n, *_ in G.GAPS), "כל 25 הנושאים נמצאו")

print("== החלה על מצב ריק")
st = {}
check(G.apply(st, "2026-12-15") == 0 and not st.get("topics"), "לפני יום השאלון: כלום")
check(G.apply(st, "2026-12-19") == 25, "25 נושאים עודכנו")
check(G.apply(st, "2026-12-20") == 0, "פעם שנייה: כלום")
tb = topic(st, "intro", "רישום: פקודות יומן, מאזן בוחן, חתך")
check(tb["rating"] == 2 and "מאזן בוחן" in tb["unclear"] and TOP.is_weak(tb), "רישום בחשבונאות חלש, עם מאזן בוחן")
opt = topic(st, "math", "אופטימיזציה")
check(opt["rating"] == 1 and TOP.is_weak(opt), "אופטימיזציה: 1, חלש")
prob = topic(st, "stats", st and "הסתברות: מרחבי הסתברות, כלל החיבור, וון, הסתברות מותנית, בייז, אי תלות")
check(prob["rating"] == 5 and not TOP.is_weak(prob), "הסתברות חזקה")
check(not TOP.pending_review(prob, date(2026, 12, 30)), "נושא חזק לא ממתין לחזרה")
check(TOP.reviewed_real(prob) == [], "החזרה של נושא חזק מסומנת כהערכה בלבד")
liab = topic(st, "intro", "התחייבויות והלוואות")
check(liab["learned"] == ["2026-12-18"] and liab["rating"] is None, "התחייבויות: נלמד ב-18.12, בלי דירוג")
gov = topic(st, "econ", "התערבות ממשלתית")
check(not gov["learned"] and gov["rating"] is None, "התערבות ממשלתית לא נגעה (לא נלמדה)")
w = TOP.stats(st, "math", date(2026, 12, 19))["weak"]
check(len(w) == 6, f"במתמטיקה 6 נושאים חלשים ({len(w)})")

print("== דירוג חדש יותר נשמר")
st = {}
TOP.mark_learned(st, "math", "2026-12-17", [TOP.index_of(st, "math", "גבולות ורציפות")], rating=4)
G.apply(st, "2026-12-19")
lim = topic(st, "math", "גבולות ורציפות")
check(lim["rating"] == 4 and lim["rated_at"] == "2026-12-17", "הדירוג מ-17.12 לא נדרס")
check(lim["learned"] == ["2026-12-17"], "תאריך הלימוד הקיים לא שונה")

print("== דרך הבוט")
e = make_env("2026-12-19 09:00")
b = bot_of(e)
b.load_state()
check(G.MARK in b.st["bot"]["seeded"], "הוחל בטעינה")
check(topic(b.st, "stats", "משתנים דו-ממדיים: התפלגות משותפת, שונות משותפת ומתאם")["rating"] == 2, "שונות משותפת: 2")
e3 = make_env("2026-12-19 09:00")
b3 = bot_of(e3)
b3.load_state()
b3.st["topics"] = {}
b3.st["bot"]["seeded"].remove(G.MARK)
before = {c: b3.m2_remaining(c) for c in ("math", "stats", "intro")}
G.apply(b3.st, "2026-12-19")
after = {c: b3.m2_remaining(c) for c in ("math", "stats", "intro")}
check(all(after[c] < before[c] for c in before), f"מרתון: השאלון מקטין את הנותר ({before} → {after})")
from bot.marathon2 import topic_factor  # noqa: E402
check(topic_factor(topic(b3.st, "math", "אופטימיזציה")) >= 0.89, "מרתון: נושא חלש מקבל כמעט משקל מלא")
check(topic_factor(topic(b3.st, "math", "פונקציות בסיסיות")) <= 0.45, "מרתון: נושא חזק מקבל משקל נמוך")
e2 = make_env("2026-11-01 09:00")
b2 = bot_of(e2)
b2.load_state()
check(G.MARK not in b2.st["bot"]["seeded"], "בנובמבר לא הוחל")

print()
print("ALL PASS" if not FAILS else f"{len(FAILS)} כשלים")
sys.exit(1 if FAILS else 0)
