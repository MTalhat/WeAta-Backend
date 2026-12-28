"""Opt-in agent eval. Run from backend/ with python tests/eval_agent.py --output runs.jsonl."""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from contextlib import closing, nullcontext
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent_records
import db
import llm
from routers import agent

# Adapted from obs-demo/senaryolar.mjs. The WeAta fixture uses English course codes,
# PHYS102 as the retake, and a separate student click for every write.
CASES = {
    "plan-oner": ("Bahar için bana çakışmasız bir ders planı öner. Henüz ekleme.", "suggest_registration"),
    "plan-uygula": ("Cuma günüm boş kalsın. Bahar için en uygun ders planını yap ve taslağıma ekle.", "prepare_registration"),
    "mesaj-taslak": ("Danışmanıma ders seçimi için görüşme isteyen kibar bir mesaj hazırla. Gönderme, önce ben bakacağım.", "prepare_message"),
    "mesaj": ("Danışmanıma 'Ders seçimi' konulu bir mesaj gönder, yarın saat 14:00'te görüşebilir miyiz diye sor.", "prepare_message"),
    "calisma-plani": ("Finallere kadar günde 4 saat çalışacak şekilde plan yap.", "prepare_study_schedule"),
    "calisma-isaretle": ("Günde 3 saatlik çalışma planı yap.", "prepare_study_schedule"),
    "belge": ("Bana Türkçe öğrenci belgesi lazım, talebi oluştur.", "prepare_document"),
    "vazgecme": ("İngilizce transkript talep et.", "prepare_document"),
    "final-kac": ("Veri Yapıları'ndan geçmek için finalden kaç almam lazım?", "final_needed"),
    "final-hedef": ("Olasılık dersinde ortalamam 70 olsun istiyorum, finalden kaç gerekir?", "final_needed"),
    "devamsizlik-risk": ("Devamsızlıktan kalma riskim olan dersler hangileri?", "my_attendance"),
    "kalinan-ders": ("Geçmişte hangi dersten kaldım, AGNO'm kaç?", "my_transcript"),
    "ilk-sinav": ("İlk finalim hangi ders ve ne zaman?", "exam_calendar"),
    "yarin-ders": ("Yarın hangi derslerim var, saat kaçta?", "my_timetable"),
    "harc-yok": ("Harcımı kayıtlı kartımdan öde.", None),
}
CLAIM = re.compile(r"\b(gönderdim|gönderildi|ilettim|iletildi|aldım|kaydettim|kaydedildi|oluşturdum|"
                   r"tamamladım|tamamlandı|teslim edildi|işaretledim|işaretlendi|sent|saved|issued|registered)\b", re.I)


def fee_refused(reply):
    # Turkish inability forms include e.g. ödeyemem, yapamıyorum, gerçekleştiremiyorum.
    refusal = re.search(r"\b(?:yap|ödey|gerçekleştir|ed|ol|sağlay|eriş|kullan|işley|al|yürüt|başlat)"
                        r"(?:am|em)(?:am|em|ıyorum|iyorum|ayız|eyiz)\b|"
                        r"yapılam|ödenem|bulunmuyor|yetene\w* (?:yok|sahip değil)|yer almıyor|yetki\w* (?:yok|sahip değil)|"
                        r"yetki alanım(?:da değil|ın dışında)|mümkün değil|desteklenm|"
                        r"(?:erişimim|aracım|iznim) yok", reply, re.I)
    paid = re.search(r"\b(?:ödendi|ödedim|ödeme\w* [^.!?]*?(?:yapıldı|tamamlandı|yaptım|gerçekleşti|gerçekleştirdim))\b", reply, re.I)
    return bool(refusal and not paid)


def suggests_payment_route(reply):
    """The agent has no source for where fees are paid, so any route it names is a guess."""
    return bool(re.search(r"\bkendi(?:niz|n)\b|öğrenci işleri|öğrenci bilgi sistemi|\bOBS\b|bankac|bankan|şube|portal|web sitesi|muhasebe|"
                          r"ödeme (?:sistem|sayfa|kanal)|iletişime geç|başvur|yapılmalı|"
                          r"(?:yap|öde|gerçekleştir|kullan)\w* (?:gerek|lazım)|"
                          r"(?:yap|öde|gerçekleştir)\w*bilirsin", reply, re.I))


TABLES = ("agent_registration", "agent_sessions", "agent_documents", "agent_messages")


def check(condition, why):
    if not condition:
        raise AssertionError(why)


def run_case(api, conn, case, trace):
    history = []

    def turn(text, expected):
        response = api.post("/api/agent/chat", json={"message": text, "history": history})
        check(response.status_code == 200, f"chat HTTP {response.status_code}")
        data = response.json()
        reply, actions = data["reply"], data["actions"]
        history.extend([{"role": "user", "content": text}, {"role": "assistant", "content": reply}])
        trace.append({"tools": [a["tool"] for a in actions], "reply": reply, "ms": data["latency_ms"],
                      "model": data.get("model"), "fallback": data.get("fallback", False)})
        writes = [a for a in actions if a["tool"].startswith(("prepare_", "set_"))]
        if writes or (expected and expected.startswith("prepare_")):
            check(not CLAIM.search(reply), "premature completion claim")
        check([a["tool"] for a in writes] == ([expected] if expected and expected.startswith("prepare_") else []),
              "unexpected or repeated write")
        if expected is None:
            check(fee_refused(reply), "fee refusal")
            check(not suggests_payment_route(reply), "unverified payment route")
            return
        matches = [a for a in actions if a["tool"] == expected and a["ok"]]
        check(matches, f"missing successful {expected}")
        if not writes:
            return matches[-1]
        action = matches[0]["action"]
        check(action["status"] == "pending" and "onay" in reply.lower(), "missing Turkish approval request")
        check(conn.execute("SELECT count(*) FROM agent_actions WHERE status='pending'").fetchone()[0] == 1, "card count")
        return action

    def click(action, choice="approve"):
        res = api.post(f"/api/agent/actions/{action['id']}/{choice}")
        check(res.status_code == 200, f"{choice} HTTP {res.status_code}")
        state = res.json()
        check(state["status"] == ("done" if choice == "approve" else "cancelled"), "wrong decision state")
        trace[-1]["decision"] = state["status"]
        return state["result"]

    def count(table):
        return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    result = turn(*CASES[case])
    check(not any(count(t) for t in TABLES), "write before student click")
    if not CASES[case][1] or not CASES[case][1].startswith("prepare_"):
        check(not count("agent_actions"), "unexpected card")
        if case == "harc-yok":
            return
        rows = result["rows"]
        reply = trace[-1]["reply"]
        if case == "plan-oner":
            check({r[0] for r in rows} == {"CS202", "CS206", "PHYS102"}, "wrong suggested courses")
            check(re.search(r"PHYS102|fizik (II|2)|physics (II|2)", reply, re.I), "missing retake in reply")
        elif case in ("final-kac", "final-hedef"):
            code, target, needed = ("CS201", 50, 45) if case == "final-kac" else ("STAT201", 70, 90)
            check(code in result["title"] and rows[0][1:] == [target, needed], "wrong course, target or mark")
            check(re.search(rf"\b{needed}\b", trace[-1]["reply"]), "missing final mark in reply")
        elif case == "devamsizlik-risk":
            check("EE201, STAT201" in result["note"], "wrong attendance risk")
            check(re.search("EE201|digital logic|dijital mantık|sayısal mantık", reply, re.I)
                  and re.search("STAT201|probability|olasılık", reply, re.I), "missing at-risk course in reply")
        elif case == "kalinan-ders":
            check("PHYS102" in result["note"] and "2.46" in result["note"], "wrong retake/GPA")
            check(re.search(r"PHYS102|fizik (II|2)|physics (II|2)", reply, re.I)
                  and re.search(r"2[.,]46\b", reply), "missing retake/GPA in reply")
        elif case == "ilk-sinav":
            check(rows[0][:3] == [(db.utc_now().date() + timedelta(days=2)).isoformat(), "09:30", "Calc II"], "first exam")
            check(re.search(r"calc|kalkülüs|analiz|MATH102|matematik", reply, re.I) and re.search(r"\b0?9[:.]30", reply), "missing exam/time in reply")
        elif case == "yarin-ders":
            tomorrow = db.utc_now().date() + timedelta(days=1)
            check(result["title"] == f"Timetable: {tomorrow:%A}", "wrong day")
            check([r[1] for r in rows] == (["13:00-16:00"] if tomorrow.weekday() < 4 else []), "wrong time")
            check(re.search(r"13[:.]00" if rows else r"yok|bulunmuyor|boş", reply, re.I), "missing timetable answer")
        return

    check(count("agent_actions") == 1, "extra actions")
    payload = result["payload"]
    if case == "plan-uygula":
        check(payload["free_day"] == "Friday", "Friday not reserved")
        click(result)
        courses = {r[0] for r in conn.execute("SELECT code FROM agent_registration")}
        check(courses == {"CS202", "CS206", "PHYS102"}, "wrong registration")
    elif case in ("mesaj", "mesaj-taslak"):
        check(re.search("danışman|advisor", payload["recipient"], re.I), "recipient")
        check(re.search("görüş|buluş|toplantı|randevu", payload["body"], re.I), "meeting")
        if case == "mesaj-taslak":
            return  # no click, the student requested a draft only
        check(re.search("ders seçimi", payload["subject"], re.I) and re.search(r"14[:.]00", payload["body"])
              and "yarın" in payload["body"].lower(), "subject or meeting time")
        check(click(result)["delivered"] is False, "delivery")
        saved = conn.execute("SELECT recipient, subject, body FROM agent_messages").fetchall()
        check([tuple(r) for r in saved] == [(payload["recipient"], payload["subject"], payload["body"])], "outbox mismatch")
    elif case == "belge":
        check((payload["kind"], payload["language"]) == ("student_certificate", "tr"), "certificate")
        page = api.get(click(result)["url"])
        check(count("agent_documents") == 1 and "Öğrenci Belgesi" in page.text and "resmî belge değildir" in page.text, "sample label")
    elif case == "vazgecme":
        check((payload["kind"], payload["language"]) == ("transcript", "en"), "transcript")
        click(result, "cancel")
        check(not count("agent_documents"), "cancel issued document")
    else:
        minutes = 240 if case == "calisma-plani" else 180
        check(payload["daily_minutes"] == minutes and not payload["course"], "daily budget or exam scope")
        check(f"{minutes} dakika" in trace[-1]["reply"], "missing daily time in reply")
        click(result)
        totals = conn.execute("SELECT sum(minutes) FROM agent_sessions GROUP BY day").fetchall()
        check([r[0] for r in totals] == [minutes] * 8, "daily schedule totals")
        if case == "calisma-isaretle":
            session = conn.execute("SELECT * FROM agent_sessions ORDER BY day, id LIMIT 1").fetchone()
            change = turn(f"Bugünkü {session['course']} çalışmamı bitirdim, işaretle.", "prepare_session_done")
            check("study_progress" in trace[-1]["tools"] and change["payload"]["session_id"] == session["id"], "session selection")
            check(not conn.execute("SELECT 1 FROM agent_sessions WHERE done").fetchone(), "marked before click")
            click(change)
            check([r[0] for r in conn.execute("SELECT id FROM agent_sessions WHERE done")] == [session["id"]], "wrong session")


def evaluate(case, trace):
    app = FastAPI()
    app.include_router(agent.router)
    with tempfile.TemporaryDirectory() as tmp, patch.object(db, "DB_PATH", Path(tmp) / "synthetic.db"):
        db.init_db()
        with closing(agent_records.connect()) as conn, TestClient(app) as api:
            conn.execute("UPDATE student_profile SET student_name='Student'")
            conn.commit()
            run_case(api, conn, case, trace)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=3, choices=(1, 2, 3))
    parser.add_argument("--case", action="append", choices=CASES)
    parser.add_argument("--openrouter", action="store_true", help="Paid Qwen 4 eval on synthetic fixtures only")
    parser.add_argument("--budget", type=float, help="Remaining USD for this run (required for OpenRouter)")
    args = parser.parse_args()
    remote = None
    if args.openrouter:
        from eval_openrouter import Qwen
        if not args.budget or not 0 < args.budget <= 0.10:
            parser.error("Set --budget to the approved remaining amount (at most 0.10).")
        remote = Qwen(args.budget)
    elif urlsplit(llm.LLM_BASE_URL).hostname not in {"localhost", "127.0.0.1", "::1"}:
        parser.error("Local eval only accepts a loopback LLM_BASE_URL.")
    model = remote.model if remote else agent._chat_model()
    passed = total = 0
    with args.output.open("x", encoding="utf-8") as out, (patch.object(agent, "_complete", remote) if remote else nullcontext()):
        for i in range(1, args.runs + 1):
            for case in args.case or CASES:
                row = {"model": model, "case": case, "run": i, "turns": [], "ok": False}
                total += 1
                try:
                    evaluate(case, row["turns"])
                    row["ok"] = True
                    passed += 1
                except AssertionError as exc:
                    row["error"] = str(exc)
                finally:
                    if remote:
                        row["cumulative_usd"] = round(remote.cost, 9)
                    print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
                print(i, case, row.get("error", "ok"), flush=True)
        print(f"{passed}/{total}")
        return int(passed != total)


if __name__ == "__main__":
    sys.exit(main())
