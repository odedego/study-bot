"""
ניתוק רגעי מטלגרם בזמן משיכת הודעות (Connection reset, 10.12 ו-16.12) לא מפיל את ההרצה,
וטוקן שגוי (4xx) עדיין מפיל אותה.
הרצה: python3 -m tests.poll_test
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import planner as P  # noqa: E402
from bot.adapters import Permanent  # noqa: E402
from bot.core import Bot  # noqa: E402
from tests.fakes import Clock, FakeCalendar, FakeFeed, FakeLLM, FakeTelegram, MemStore, freeze_planner  # noqa: E402
from tests.timetable import semester  # noqa: E402

TZ = P.TZ
FAILS = []


def check(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c:
        FAILS.append(m)


def make(tg, clock):
    b = Bot(tg, FakeCalendar(), FakeFeed(semester()), MemStore(), FakeLLM(), {"REVIEWS_CAL": "r@cal", "PERSONAL_CAL": "p@cal"}, clock)
    b.now = clock()
    b.load_state()
    return b


def main():
    clock = Clock(datetime(2026, 12, 16, 16, 0, tzinfo=TZ))
    freeze_planner(clock)

    class ResetTG(FakeTelegram):
        def get_updates(self, offset, timeout=0):
            raise RuntimeError("('Connection aborted.', ConnectionResetError(104, 'Connection reset by peer'))")

    b = make(ResetTG(), clock)
    try:
        n = b.handle_updates()
        check(n == 0, "connection reset: no updates, run goes on")
        check(any(l.startswith("telegram poll:") for l in b.log), "connection reset is written to the run log")
        n = b.handle_updates(timeout=25)
        check(n == 0, "connection reset while listening: run goes on")
    except Exception as e:  # noqa: BLE001
        check(False, f"connection reset raised {type(e).__name__}")

    class BadTokenTG(FakeTelegram):
        def get_updates(self, offset, timeout=0):
            raise Permanent("telegram getUpdates: 401 Unauthorized")

    b2 = make(BadTokenTG(), clock)
    try:
        b2.handle_updates()
        check(False, "bad token should still fail the run")
    except Permanent:
        check(True, "bad token still fails the run")

    print("FAILED: " + "; ".join(FAILS) if FAILS else "ALL PASS")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
