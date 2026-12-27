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


def build_study_schedule(exams: list[dict[str, Any]], today: date, daily_minutes: int) -> list[dict[str, Any]]:
    """Spread daily study time over exams, at most two courses a day.

    Each exam needs: id, course, exam_day (date), difficulty (1-5), confidence (1-5) and
    logged_minutes. Hard, low-confidence and under-studied courses come first, and the
    day before an exam always includes that course.
    """
    load = {
        e["id"]: {**e, "weight": e["difficulty"] * (6 - e["confidence"]), "minutes": e.get("logged_minutes", 0)}
        for e in exams
        if e["exam_day"] > today
    }
    if not load:
        return []
    sessions: list[dict[str, Any]] = []
    last_exam = max(e["exam_day"] for e in load.values())
    day = today
    while day < last_exam:
        open_exams = [e for e in load.values() if e["exam_day"] > day]
        open_exams.sort(key=lambda e: (e["exam_day"] != day + timedelta(days=1), -e["weight"] / (1 + e["minutes"] / 60), e["id"]))
        # Below 50 minutes there is no room for two Pomodoro blocks.
        picked = open_exams[: 2 if daily_minutes >= 50 else 1]
        first = daily_minutes if len(picked) == 1 else (daily_minutes + 1) // 2
        for exam, minutes in zip(picked, (first, daily_minutes - first)):
            exam["minutes"] += minutes
            sessions.append({"final_id": exam["id"], "course": exam["course"], "day": day.isoformat(), "minutes": minutes})
        day += timedelta(days=1)
    return sessions
