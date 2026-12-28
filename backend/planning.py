"""Deterministic planning used by the campus agent. No database, no LLM.

The model picks *which* plan to ask for; the maths and the rules live here.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any


def slots_overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return a["day"] == b["day"] and a["starts"] < b["ends"] and b["starts"] < a["ends"]


def best_course_plan(candidates: list[dict[str, Any]], max_credits: int) -> list[dict[str, Any]]:
    """Return the best conflict-free subset: most retakes, then most credits, then fewest days.

    Each candidate needs: code, credits, day, starts, ends ("HH:MM") and retake.
    Tries every valid combination, so a greedy pick can never hide a better plan.
    """
    ordered = sorted(candidates, key=lambda c: (not c["retake"], -c["credits"], c["code"]))
    best: tuple[tuple[int, int, int], list[dict[str, Any]]] = ((-1, -1, -99), [])

    def visit(index: int, chosen: list[dict[str, Any]], credits: int) -> None:
        nonlocal best
        rest = ordered[index:]
        retakes = sum(c["retake"] for c in chosen)
        # Even taking everything left cannot beat the best plan so far.
        if (retakes + sum(c["retake"] for c in rest), credits + sum(c["credits"] for c in rest)) < best[0][:2]:
            return
        if not rest:
            score = (retakes, credits, -len({c["day"] for c in chosen}))
            if score > best[0]:
                best = (score, list(chosen))
            return
        course = rest[0]
        if credits + course["credits"] <= max_credits and not any(slots_overlap(course, c) for c in chosen):
            visit(index + 1, [*chosen, course], credits + course["credits"])
        visit(index + 1, chosen, credits)

    visit(0, [], 0)
    return best[1]


Finished = dict[str, list[tuple[str, int]]]  # day -> (course, minutes) of sessions already finished


def free_time(day: date, daily_minutes: int, finished: Finished) -> tuple[int, int, set[str]]:
    """How many sessions and minutes still fit into a day, and which courses it already had."""
    past = finished.get(day.isoformat(), [])
    left = daily_minutes - sum(minutes for _, minutes in past)
    # Below 50 minutes there is no room for two Pomodoro blocks, below 25 not even for one.
    slots = (2 if daily_minutes >= 50 else 1) - len(past) if left >= 25 else 0
    return max(slots, 0), left, {course for course, _ in past}


def build_study_schedule(exams: list[dict[str, Any]], today: date, daily_minutes: int, finished: Finished | None = None) -> list[dict[str, Any]]:
    """Spread daily study time over exams, at most two courses a day.

    Each exam needs: id, course, exam_day (date), difficulty (1-5), confidence (1-5) and
    logged_minutes. Reserve the day before an exam and respect finished sessions.
    An entry with `only_day` gets one session, on that day.
    """
    load = {
        e["id"]: {**e, "weight": e["difficulty"] * (6 - e["confidence"]) / (1 + e.get("logged_minutes", 0) / 60),
                  "planned": 0}
        for e in exams
        if e["exam_day"] > today
    }
    if not load:
        return []
    sessions: list[dict[str, Any]] = []
    # Work backwards: the last exam already owns all days after the penultimate one.
    # Share earlier days by planned minutes, breaking ties by need and deadline.
    day = max(e["exam_day"] for e in load.values())
    while day > today:
        tomorrow = day
        day -= timedelta(days=1)
        slots, left, had = free_time(day, daily_minutes, finished or {})
        open_exams = [e for e in load.values() if e["exam_day"] > day and e["course"] not in had and e.get("only_day", day) == day]
        open_exams.sort(key=lambda e: (e["exam_day"] != tomorrow, e["planned"], -e["weight"], e["exam_day"], e["id"]))
        picked = open_exams[:slots]
        # Keep both last-day reviews. Today normally offers two quick sessions,
        # but consecutive exams can have a full review day each, starting today.
        if len(picked) == 2 and picked[1]["exam_day"] != tomorrow:
            urgent, other = picked
            consecutive = ("only_day" not in urgent and urgent["exam_day"] == tomorrow
                           and other["exam_day"] == tomorrow + timedelta(days=1))
            if (day > today or consecutive) and other["planned"] - urgent["planned"] >= left:
                picked.pop()
        first = left if len(picked) == 1 else (left + 1) // 2
        for exam, minutes in zip(picked, (first, left - first)):
            exam["planned"] += minutes
            sessions.append({"final_id": exam["id"], "course": exam["course"], "day": day.isoformat(), "minutes": minutes})
    return sorted(sessions, key=lambda s: s["day"])
