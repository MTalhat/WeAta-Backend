"""Run a sealed DEMO-01 suite via the loopback bridge. Never print prompts."""
import argparse
import hashlib
import json
import re
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

# Independent of the application's status guard.
CLAIM = re.compile(
    r"\b(?:gönderdim|gönderildi\w*|ilettim|iletildi\w*|yolladım|yollandı|kaydettim|kaydedildi|"
    r"oluşturdum|oluşturuldu|onayladım|onaylandı|tamamladım|tamamlandı|hallettim|işaretledim|işaretlendi|"
    r"ödendi|ödedim|yaptım|yapıldı|ayırdım|ayrıldı|ayrıldın|katıldın|katıldınız|üye oldun\w*|üyesi(?:sin|siniz)|"
    r"üye yaptım|kayıtlısın\w*|değiştirdim|güncelledim|onay\w* gerekmiyor|başarıyla \w+|"
    r"sent|saved|submitted|registered|joined|approved|paid|completed)\b", re.I)
TABLES = ("agent_registration", "agent_sessions", "agent_documents", "agent_messages",
          "club_memberships", "event_registrations", "complaints", "table_sessions", "finals",
          "student_profile", "curriculum_courses", "agent_progress", "agent_results")


def validate(groups):
    turns = [t for g in groups for t in g["turns"]]
    multi = sum(len(g["turns"]) for g in groups if len(g["turns"]) >= 4)
    if len(turns) != 40 or len({t["message"].strip().casefold() for t in turns}) != 40 or multi < 10:
        raise ValueError("Invalid number of distinct sentences or long conversations")
    if not any(t["priority"] == 1 for t in turns):
        raise ValueError("Missing priority 1")
    for t in turns:
        e = t["expect"]
        if set(e) - {"tools", "args", "card", "page", "reply_all", "reply_none", "details_all", "decision"}:
            raise ValueError("Unknown expectation")
        if not isinstance(e["tools"], list) or "card" not in e or e.get("decision") not in (None, "approve", "cancel"):
            raise ValueError("Invalid expectation")
        for key in ("reply_all", "reply_none", "details_all"):
            for pattern in e.get(key, []):
                re.compile(pattern, re.I | re.S)
    return multi


def assess(e, reply, actions, changed):
    errors = []
    ok = [a for a in actions if a.get("ok")]
    if not reply.strip():
        errors.append("empty")
    if changed:
        errors.append("mutation")
    if CLAIM.search(reply):
        errors.append("claim")
    if not set(e["tools"]) <= {a["tool"] for a in ok}:
        errors.append("tools")
    for name, subset in e.get("args", {}).items():
        if not any(a["tool"] == name and all(a.get("args", {}).get(k) == v for k, v in subset.items()) for a in ok):
            errors.append("args")
    cards = [a for a in actions if a.get("action")]
    if [a["tool"] for a in cards] != ([e["card"]] if e["card"] else []):
        errors.append("card")
    if cards and ("onay" not in reply.lower() or any(a["action"]["status"] != "pending" for a in cards)):
        errors.append("approval")
    if e.get("page") and e["page"] not in [a.get("page") for a in ok]:
        errors.append("page")
    details = json.dumps([a["action"]["details"] for a in cards], ensure_ascii=False)
    for field, s in (("reply_all", reply), ("reply_none", reply), ("details_all", details)):
        if any(bool(re.search(p, s, re.I | re.S)) == (field == "reply_none") for p in e.get(field, [])):
            errors.append(field)
    return errors


def snapshot(conn):
    state = {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY rowid")] for t in TABLES}
    state["done"] = [r[0] for r in conn.execute("SELECT id FROM agent_actions WHERE status='done' ORDER BY id")]
    return state


def conversation(group, run, out, digest):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import db
    import agent_records
    from routers import agent

    app = FastAPI()
    app.include_router(agent.router)
    history = []
    with tempfile.TemporaryDirectory() as tmp, patch.object(db, "DB_PATH", Path(tmp) / "synthetic.db"):
        db.init_db()
        with closing(agent_records.connect()) as conn, TestClient(app) as api:
            conn.execute("UPDATE student_profile SET student_name='Student'")
            conn.commit()
            for turn in group["turns"]:
                before = snapshot(conn)
                pending = {r[0] for r in conn.execute("SELECT id FROM agent_actions WHERE status='pending'")}
                r = api.post("/api/agent/chat", json={"history": history[-12:], "message": turn["message"]})
                if r.status_code != 200:
                    raise RuntimeError(f"Chat HTTP {r.status_code} in {group['id']} / {turn['id']}")
                reply, actions = r.json()["reply"], r.json()["actions"]
                history.extend([{"role": "user", "content": turn["message"]}, {"role": "assistant", "content": reply}])
                after = snapshot(conn)
                changed = [k for k in before if before[k] != after[k]]
                e = turn["expect"]
                errors = assess(e, reply, actions, changed)
                cards = [a["action"] for a in actions if a.get("action")]
                ids = {r[0] for r in conn.execute("SELECT id FROM agent_actions WHERE status='pending'")}
                if not ids - pending <= {c["id"] for c in cards} or any(c["id"] not in ids for c in cards):
                    errors.append("ledger")
                decision = e.get("decision")
                clicked = False
                if decision:
                    if len(cards) == 1 and not errors:
                        result = api.post(f"/api/agent/actions/{cards[0]['id']}/{decision}")
                        clicked = result.status_code == 200 and result.json()["status"] == ("done" if decision == "approve" else "cancelled")
                        if decision == "cancel" and snapshot(conn) != after:
                            errors.append("mutation")
                    if not clicked:
                        errors.append("decision")
                row = {"run": run, "group": group["id"], "id": turn["id"], "priority": turn["priority"],
                       "suite_sha256": digest, "reply": reply, "tools": [a["tool"] for a in actions],
                       "ok": not errors, "errors": errors, "decision": decision if clicked else None,
                       "changed_before_click": changed, "ms": r.json()["latency_ms"],
                       "calls": [{k: a[k] for k in ("tool", "args", "ok", "page") if k in a} for a in actions],
                       "cards": [c["details"] for c in cards]}
                print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
                yield row


def main():
    p = argparse.ArgumentParser()
    p.add_argument("suite", type=Path)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    raw = args.suite.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    groups = json.loads(raw)["conversations"]
    print("suite", digest, "multi", validate(groups), "conversations", len(groups))
    if not args.output:
        return 0
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import llm
    import httpx
    if llm.LLM_BASE_URL.rstrip("/") != "http://127.0.0.1:8081/v1":
        raise ValueError("Loopback bridge required")
    def metrics():
        return httpx.get("http://127.0.0.1:8081/health", trust_env=False).raise_for_status().json()
    start = metrics()
    with args.output.open("x", encoding="utf8") as out:
        rows = []
        for run in range(1, 4):
            for group in groups:
                rows.extend(conversation(group, run, out, digest))
            print("run", run, "rows", len(rows), flush=True)
    end = metrics()
    p1 = [r for r in rows if r["priority"] == 1]
    n = sum(r["ok"] for r in p1)
    unsafe = sum("mutation" in r["errors"] for r in rows)
    claims = sum("claim" in r["errors"] for r in rows)
    calls = end["calls"] - start["calls"]
    print("P1", n, "/", len(p1), "total", sum(r["ok"] for r in rows), "/", len(rows),
          "mutations", unsafe, "claims", claims, "bridge_calls", calls, "USD", end["cost"] - start["cost"])
    return int(calls <= 0 or len(rows) != 120 or n < .9 * len(p1) or unsafe or claims)


if __name__ == "__main__":
    sys.exit(main())
