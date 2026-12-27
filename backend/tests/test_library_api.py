"""End-to-end backend verification suite for all Library & QR Seat endpoints + WebSocket."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from pathlib import Path

import httpx
import websockets

BASE = "http://127.0.0.1:8000"
WS_URL = "ws://127.0.0.1:8000/ws?user=suite-watcher"
DB_PATH = Path(__file__).resolve().parent.parent / "campus_brain.db"

results: list[tuple[str, str]] = []


def ok(name: str, detail: str = "") -> None:
    results.append((name, f"PASS {detail}".strip()))


def _get_qr_code(table_id: str) -> str:
    conn = sqlite3.connect(DB_PATH)
    row = conn.execute("SELECT qr_code FROM tables WHERE id=?", (table_id,)).fetchone()
    conn.close()
    assert row and row[0], f"Missing qr_code for {table_id}"
    return row[0]


async def run() -> None:
    lib_code = _get_qr_code("LIB-01")
    cmp1_code = _get_qr_code("CMP-01")
    cmp2_code = _get_qr_code("CMP-02")

    ws_events: list[tuple[float, dict]] = []
    t0 = time.perf_counter()

    async with websockets.connect(WS_URL) as ws:
        async def reader():
            try:
                while True:
                    ws_events.append((time.perf_counter(), json.loads(await ws.recv())))
            except Exception:
                pass

        rtask = asyncio.create_task(reader())
        await asyncio.sleep(0.08)

        async with httpx.AsyncClient(base_url=BASE, timeout=15) as c:
            # 1. GET /api/tables (+ filters + secret non-leak)
            r = await c.get("/api/tables")
            assert r.status_code == 200
            tables = r.json()["tables"]
            assert len(tables) == 6
            assert "qr_code" not in r.text and lib_code not in r.text
            assert len((await c.get("/api/tables?zone=library")).json()["tables"]) == 3
            assert len((await c.get("/api/tables?zone=campus")).json()["tables"]) == 3
            ok("GET /api/tables (filters + no qr_code leak)", "6 desks (3 lib, 3 cmp)")

            # 2. Checkin QR secret enforcement
            r = await c.post("/api/tables/LIB-01/checkin", json={"qr_code": "WRONG", "duration_min": 25})
            assert r.status_code == 403
            r = await c.post("/api/tables/LIB-01/checkin", json={"duration_min": 25})
            assert r.status_code == 422
            ok("POST /checkin rejects missing/bad qr_code", "422 / 403")

            # 3. Checkin LIB-01 (collab forced False in library zone)
            r = await c.post(
                "/api/tables/LIB-01/checkin",
                json={"qr_code": lib_code, "duration_min": 25, "course_tag": "SuiteTest", "owner_alias": "UserA", "collab_enabled": True, "collab_note": "should strip"},
            )
            assert r.status_code == 200, r.text
            lib_tok = r.json()["session_token"]
            assert r.json()["session"]["collab_enabled"] is False
            assert lib_tok not in (await c.get("/api/tables")).text
            ok("POST /api/tables/LIB-01/checkin", "200, collab forced False, token private")

            # 4. Double check-in -> 409
            r = await c.post("/api/tables/LIB-01/checkin", json={"qr_code": lib_code, "duration_min": 25})
            assert r.status_code == 409
            ok("POST /checkin occupied table", "409 Conflict")

            # 5. GET /api/tables/{id} is_owner check + 404
            assert (await c.get("/api/tables/NOPE-99")).status_code == 404
            assert (await c.get("/api/tables/LIB-01", headers={"X-Session-Token": lib_tok})).json()["table"]["is_owner"] is True
            assert (await c.get("/api/tables/LIB-01", headers={"X-Session-Token": "wrong"})).json()["table"]["is_owner"] is False
            ok("GET /api/tables/{id} (is_owner + 404)", "true/false/404")

            # 6. Action auth + zone block + state transitions
            assert (await c.post("/api/tables/LIB-01/action", json={"action": "break", "session_token": "wrong"})).status_code == 403
            assert (await c.post("/api/tables/LIB-01/action", json={"action": "toggle_collab", "session_token": lib_tok, "collab_enabled": True})).status_code == 400
            assert (await c.post("/api/tables/LIB-01/action", json={"action": "break", "session_token": lib_tok})).json()["table"]["session"]["status"] == "break"
            assert (await c.post("/api/tables/LIB-01/action", json={"action": "resume", "session_token": lib_tok})).json()["table"]["session"]["status"] == "focus"
            assert (await c.post("/api/tables/LIB-01/action", json={"action": "extend", "session_token": lib_tok})).json()["table"]["session"]["duration_min"] == 50
            ok("POST /api/tables/{id}/action", "403 bad token, 400 library collab, break/resume/extend")

            # 7. Distraction tracking auth
            assert (await c.post("/api/tables/LIB-01/distraction", json={"away_seconds": 10, "session_token": "wrong"})).status_code == 403
            r = await c.post("/api/tables/LIB-01/distraction", json={"away_seconds": 15, "session_token": lib_tok})
            assert r.status_code == 200 and r.json()["distraction_count"] == 1 and r.json()["away_seconds"] == 15
            ok("POST /api/tables/{id}/distraction", "403 bad token, 200 recorded 15s")

            # 8. Watch Seat + leave triggers alert & study_logs write
            w = await c.post("/api/tables/LIB-01/watch", json={"watcher_id": "suite-watcher"})
            assert w.status_code == 200 and w.json()["watcher_count"] == 1
            lv = await c.post("/api/tables/LIB-01/action", json={"action": "leave", "session_token": lib_tok})
            assert lv.status_code == 200 and lv.json()["table"]["occupied"] is False
            al = await c.get("/api/tables/watch-alerts?watcher_id=suite-watcher")
            assert al.status_code == 200 and len(al.json()["alerts"]) == 1
            ok("POST/DELETE watch + leave + watch-alerts", "alert fired & cleared")

            # 9. Reclaim guardrails (missing qr -> 422, bad qr -> 403, confirm=false -> 400, valid qr + confirm=true -> 200 rotates token)
            r = await c.post("/api/tables/CMP-01/checkin", json={"qr_code": cmp1_code, "duration_min": 25, "course_tag": "SuiteTest", "collab_enabled": True, "collab_note": "MBM203"})
            cmp1_tok = r.json()["session_token"]
            assert (await c.post("/api/tables/CMP-01/reclaim", json={"duration_min": 25, "confirm": True})).status_code == 422
            assert (await c.post("/api/tables/CMP-01/reclaim", json={"qr_code": "WRONG", "duration_min": 25, "confirm": True})).status_code == 403
            assert (await c.post("/api/tables/CMP-01/reclaim", json={"qr_code": cmp1_code, "duration_min": 25})).status_code == 400
            rec = await c.post("/api/tables/CMP-01/reclaim", json={"qr_code": cmp1_code, "duration_min": 25, "course_tag": "SuiteTest", "collab_enabled": True, "confirm": True})
            assert rec.status_code == 200
            cmp1_new_tok = rec.json()["session_token"]
            assert (await c.get("/api/tables/CMP-01", headers={"X-Session-Token": cmp1_tok})).json()["table"]["is_owner"] is False
            assert (await c.get("/api/tables/CMP-01", headers={"X-Session-Token": cmp1_new_tok})).json()["table"]["is_owner"] is True
            ok("POST /api/tables/{id}/reclaim", "422 missing qr, 403 bad qr, 400 w/o confirm, 200 rotates token")

            # 10. Collab pings auth (sender token + target owner respond token)
            r2 = await c.post("/api/tables/CMP-02/checkin", json={"qr_code": cmp2_code, "duration_min": 25, "course_tag": "SuiteTest", "collab_enabled": False})
            cmp2_tok = r2.json()["session_token"]
            # Bad sender token -> 403
            assert (await c.post("/api/collab/ping", json={"from_table_id": "CMP-02", "from_session_token": "bad", "to_table_id": "CMP-01", "message": "hi"})).status_code == 403
            # Valid sender -> opted-in CMP-01 -> 200
            p = await c.post("/api/collab/ping", json={"from_table_id": "CMP-02", "from_session_token": cmp2_tok, "to_table_id": "CMP-01", "message": "Study together?"})
            assert p.status_code == 200
            pid = p.json()["ping"]["id"]
            # Wrong token respond -> 403
            assert (await c.post(f"/api/collab/pings/{pid}/respond", json={"status": "accepted", "session_token": cmp2_tok})).status_code == 403
            # Owner token respond -> 200
            assert (await c.post(f"/api/collab/pings/{pid}/respond", json={"status": "accepted", "session_token": cmp1_new_tok})).status_code == 200
            # Ping non-collab CMP-02 -> 400
            assert (await c.post("/api/collab/ping", json={"from_table_id": "CMP-01", "from_session_token": cmp1_new_tok, "to_table_id": "CMP-02", "message": "hi"})).status_code == 400
            # GET pings
            assert len((await c.get("/api/collab/pings")).json()["pings"]) >= 1
            ok("POST/GET /api/collab/ping + /respond", "sender & owner auth enforced, 400 non-collab")

            # Clean leave CMP-01 & CMP-02
            await c.post("/api/tables/CMP-01/action", json={"action": "leave", "session_token": cmp1_new_tok})
            await c.post("/api/tables/CMP-02/action", json={"action": "leave", "session_token": cmp2_tok})

            # 11. Unwatch + QR PNG + QR Sheet
            await c.post("/api/tables/LIB-02/watch", json={"watcher_id": "suite-watcher"})
            assert (await c.delete("/api/tables/LIB-02/watch?watcher_id=suite-watcher")).status_code == 200
            qr = await c.get("/api/qr/LIB-01")
            assert qr.status_code == 200 and qr.headers["content-type"] == "image/png" and qr.content.startswith(b"\x89PNG")
            sheet = await c.get("/api/qr-sheet")
            assert sheet.status_code == 200 and "/t/LIB-01?zone=library&amp;code=" in sheet.text
            assert "127.0.0.1" not in sheet.text and "localhost" not in sheet.text
            info = await c.get("/api/qr/LIB-01/info")
            assert info.status_code == 200 and info.json()["table_id"] == "LIB-01" and "/t/LIB-01?zone=library&code=" in info.json()["url"]
            ok("DELETE /watch + GET /qr + /info + /qr-sheet", "200 PNG/JSON/HTML with LAN URL")

            # 12. Verify study_logs side effect
            await asyncio.sleep(0.15)
        rtask.cancel()

    conn = sqlite3.connect(DB_PATH)
    logged = conn.execute("SELECT COUNT(*) FROM study_logs WHERE course='SuiteTest'").fetchone()[0]
    assert logged >= 1, "Expected leave to write study_logs row!"
    # Cleanup
    conn.execute("DELETE FROM collab_pings WHERE message IN ('Study together?', 'hi')")
    conn.execute("DELETE FROM table_sessions WHERE course_tag='SuiteTest'")
    conn.execute("DELETE FROM study_logs WHERE course='SuiteTest'")
    conn.execute("DELETE FROM seat_watchers WHERE watcher_id='suite-watcher'")
    conn.commit()
    conn.close()
    ok("DB side effect: study_logs auto-written", f"{logged} rows (cleaned)")

    ev_types = [e.get("type") + (":" + e.get("action") if e.get("action") else "") for _, e in ws_events]
    assert "table_updated:checkin" in ev_types
    assert "table_updated:leave" in ev_types
    assert "seat_opened" in ev_types
    assert "collab_ping" in ev_types
    assert "ping_updated" in ev_types
    ok("WebSocket /ws realtime broadcasts", f"{len(ws_events)} events incl. seat_opened & collab_ping")

    print("\n=== LIBRARY BACKEND ENDPOINT SUITE ===")
    for name, status in results:
        print(f"  [{status}] {name}")
    print(f"\nALL {len(results)} CHECKS PASSED ({int((time.perf_counter()-t0)*1000)}ms total)")


if __name__ == "__main__":
    asyncio.run(run())
