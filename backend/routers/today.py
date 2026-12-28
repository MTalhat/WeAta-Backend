"""The "Today" screen: what needs the student now, prepared before they ask.

Fixed rules read the records and pick the cards. No model is called, so nothing here can be made
up and the screen works with the LLM offline. Looking only reads: a plan is computed for display
and saved when the student approves exactly what the card showed. The screen adapts through rules
the student sets, sees in a list and can delete. Nothing is learned in the background.
"""
from __future__ import annotations

import hashlib
import json
from contextlib import closing
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field

import agent_records as records
from db import dict_rows, utc_now
import memory_records
from persona import student, use_student
from routers import agent

router = APIRouter(prefix="/api/today", tags=["Today"], dependencies=[Depends(use_student)])

# Rules with a number: smallest, largest and the value used until the student sets one.
LIMITS = {"attendance_hours": (0, 20, 3), "exam_days": (1, 60, 7), "daily_minutes": (25, 600, 150)}

SCHEMA = """CREATE TABLE IF NOT EXISTS today_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT, student TEXT NOT NULL, kind TEXT NOT NULL,
    card TEXT NOT NULL DEFAULT '', value INTEGER, UNIQUE (student, kind, card)
)"""


def _open():
    conn = records.connect()
    conn.execute(SCHEMA)
    return closing(conn)


def _rules(conn) -> list[dict[str, Any]]:
    rows = dict_rows(conn.execute("SELECT id, kind, card, value FROM today_rules WHERE student=? ORDER BY id", (student(),)).fetchall())
    return [{**r, "course": _card_course(conn, r["card"])} for r in rows]


def daily_rule(conn) -> int | None:
    row = conn.execute("SELECT value FROM today_rules WHERE student=? AND kind='daily_minutes'",
                       (student(),)).fetchone()
    return row[0] if row else None


def _limits(conn) -> dict[str, int]:
    own = {r["kind"]: r["value"] for r in _rules(conn) if r["kind"] in LIMITS}
    return {kind: own.get(kind, default) for kind, (_, _, default) in LIMITS.items()}


def _set_rule(conn, kind: str, card: str = "", value: int | None = None) -> None:
    conn.execute("""INSERT INTO today_rules (student, kind, card, value) VALUES (?,?,?,?)
                    ON CONFLICT(student, kind, card) DO UPDATE SET value=excluded.value""", (student(), kind, card, value))
    conn.commit()


def _card_course(conn, card: str) -> dict[str, str] | None:
    """The course a card is about. Exams are typed by hand, so their name may match no course code."""
    kind, _, ref = card.partition(":")
    if kind == "attendance":
        return next(({"code": c["code"], "name": c["name"]} for c in records.current_courses(conn) if c["code"] == ref), None)
    if kind == "exam":
        row = conn.execute("SELECT course FROM finals WHERE id=?", (ref,)).fetchone()
        return {"code": "", "name": row["course"]} if row else None
    return None


# --- Cards ---------------------------------------------------------------------------

def _exam_facts(conn, finals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    raising = {f["id"]: r["grade"] for f, r in agent._raising(conn, finals)}
    facts = []
    for f in finals:
        course = None if f["id"] in raising else next((c for c in records.current_courses(conn) if records.is_course(f["course"], c)), None)
        needed = None
        if course:
            args = agent.FinalNeededArgs(course=course["code"], target=records.PASS_MARK)
            needed = agent.final_needed(conn, args)["rows"][0][2]
        facts.append({
            "id": f["id"], "course": f["course"], "date": f["exam_date"], "time": f["exam_time"], "place": f["location"],
            "days_left": f["days_left"], "midterm": course and course["midterm"], "raising": raising.get(f["id"]),
            "needed": needed if isinstance(needed, int) else None, "reachable": not isinstance(needed, str),
        })
    return facts


def _plan_card(conn, finals: list[dict[str, Any]], window: int, daily: int) -> dict[str, Any] | None:
    """A study plan, offered when a near exam has no session yet or a session was missed."""
    args = agent.ScheduleArgs(daily_minutes=daily)
    plan, skipped = agent._study_plan(conn, args)
    ids = {f["id"] for f in finals}
    near = [f for f in finals if f["days_left"] <= window]
    sessions = [s for s in dict_rows(conn.execute("SELECT final_id, day, done FROM agent_sessions WHERE student=?", (student(),)).fetchall()) if s["final_id"] in ids]
    planned = {s["final_id"] for s in sessions}
    missed = sum(not s["done"] and s["day"] < utc_now().date().isoformat() for s in sessions)
    new = {s["final_id"] for s in plan} & {f["id"] for f in near} - planned
    if not plan or not (new or missed):
        return None
    details = agent._schedule_card(conn, args, plan, skipped)
    version = hashlib.sha256(json.dumps(details, sort_keys=True).encode()).hexdigest()[:16]
    return {"id": "plan", "kind": "plan", "exams": _exam_facts(conn, near), "missed": missed,
            "daily_minutes": daily, "details": details, "version": version}


def _sessions_card(conn) -> dict[str, Any] | None:
    rows = dict_rows(conn.execute("SELECT id, course, topic, day, minutes FROM agent_sessions WHERE student=? AND day=? AND done=0 ORDER BY id",
                                  (student(), utc_now().date().isoformat())).fetchall())
    return {"id": "sessions", "kind": "sessions", "sessions": rows} if rows else None


def _attendance_cards(conn, hours: int) -> list[dict[str, Any]]:
    slots = {r["code"]: r for r in dict_rows(conn.execute("SELECT * FROM agent_timetable").fetchall())}
    cards = []
    for c in records.current_courses(conn):
        left = c["absence_limit"] - c["absent_hours"]
        if left <= hours:
            slot = slots.get(c["code"], {})
            cards.append({"id": f"attendance:{c['code']}", "kind": "attendance", "course": {"code": c["code"], "name": c["name"]},
                          "absent": c["absent_hours"], "limit": c["absence_limit"], "hours_left": left,
                          "day": slot.get("day"), "starts": slot.get("starts"), "room": slot.get("room")})
    return sorted(cards, key=lambda c: (c["hours_left"], c["id"]))


def _today(conn, daily: int | None = None) -> dict[str, Any]:
    limits, rules = _limits(conn), _rules(conn)
    suggested = None
    if not any(rule["kind"] == "daily_minutes" for rule in rules):
        suggested = memory_records.daily_minutes(memory_records.recall(conn))
    finals, skipped = agent._exams(conn)
    exams = [{"id": f"exam:{e['id']}", "kind": "exam", **{k: v for k, v in e.items() if k != "id"}}
             for e in _exam_facts(conn, [f for f in finals if f["days_left"] <= 1])]
    cards = [*exams, _sessions_card(conn), _plan_card(conn, finals, limits["exam_days"], daily or suggested or limits["daily_minutes"]),
             *_attendance_cards(conn, limits["attendance_hours"])]
    hidden = {r["card"] for r in rules if r["kind"] == "hide"}
    return {"cards": [c for c in cards if c and c["id"] not in hidden], "rules": rules, "limits": limits, "skipped": skipped,
            "suggested_minutes": suggested}


@router.get("")
def api_today(daily_minutes: int | None = Query(None, ge=LIMITS["daily_minutes"][0], le=LIMITS["daily_minutes"][1])):
    """Today's cards, most urgent first. `daily_minutes` previews the plan with another daily time."""
    with _open() as conn:
        return _today(conn, daily_minutes)


# --- The student's decisions ---------------------------------------------------------

class PlanBody(agent.Strict):
    daily_minutes: int = Field(ge=LIMITS["daily_minutes"][0], le=LIMITS["daily_minutes"][1])
    version: str = Field(max_length=64)


def _approve(prepared: dict[str, Any]) -> dict[str, Any]:
    """The click on this screen is the approval, so the errand goes through the agent's own ledger and checks."""
    action = prepared["action"]
    try:
        return agent.api_approve(action["id"])
    except HTTPException:
        agent.api_cancel(action["id"])  # leave no card waiting in the chat that the student never saw there
        raise


@router.post("/plan")
def api_accept_plan(body: PlanBody):
    """Save the plan on the card. It replaces open sessions and any study plan still waiting in the chat."""
    with _open() as conn:
        card = next((c for c in _today(conn, body.daily_minutes)["cards"] if c["kind"] == "plan"), None)
        if not card or card["version"] != body.version:
            raise HTTPException(409, "Plan değişti. Güncel halini kontrol et.")
        usual = _limits(conn)["daily_minutes"]
    done = _approve(agent._run(agent.prepare_study_schedule, agent.ScheduleArgs(daily_minutes=body.daily_minutes)))
    if body.daily_minutes != usual:
        with _open() as conn:
            _set_rule(conn, "daily_minutes", value=body.daily_minutes)
    return done


@router.post("/sessions/{session_id}/done")
def api_session_done(session_id: int):
    return _approve(agent._run(agent.prepare_session_done, agent.SessionDoneArgs(session_id=session_id, done=True)))


class RuleBody(agent.Strict):
    kind: Literal["attendance_hours", "exam_days", "daily_minutes", "hide"]
    value: int | None = None
    card: str | None = Field(None, max_length=60)


@router.put("/rules")
def api_set_rule(body: RuleBody):
    with _open() as conn:
        if body.kind == "hide":
            if body.card not in ("plan", "sessions") and not _card_course(conn, body.card or ""):
                raise HTTPException(422, "Böyle bir kart yok.")
            _set_rule(conn, "hide", card=body.card)
        else:
            low, high, _ = LIMITS[body.kind]
            if body.value is None or not low <= body.value <= high:
                raise HTTPException(422, f"Değer {low} ile {high} arasında olmalı.")
            _set_rule(conn, body.kind, value=body.value)
        return _today(conn)


@router.delete("/rules/{rule_id}")
def api_delete_rule(rule_id: int):
    with _open() as conn:
        if not conn.execute("DELETE FROM today_rules WHERE id=? AND student=?", (rule_id, student())).rowcount:
            raise HTTPException(404, "Kural bulunamadı.")
        conn.commit()
        return _today(conn)
