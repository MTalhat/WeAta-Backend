# CampusBrain

Local-first AI campus companion powered by **Qwen4-35B-A3B + Vision (`mmproj-F16.gguf`)** running on `http://127.0.0.1:8081/v1`.

## Modules
1. **Library & Seats (`/library`, `/t/:tableId`)** — Zone-tagged QR Pomodoro:
   - `zone=library`: strict Pomodoro focus only (timer, chime, break hold, distraction check).
   - `zone=campus`: Pomodoro + optional opt-in collaborative mode & P2P study pings.
2. **Meal (`/meal`)** — Snap dining queue → local VLM estimates headcount & wait time, then discards photo in RAM.
3. **RAG (`/rag`)** — Live local Qwen4 Q&A over seats, meal waits, public-safe Lost & Found, complaints & campus hours (zero PII leaks).
4. **Lost & Found (`/lost-found`)** — Peer-to-peer privacy firewall: safe items shown openly; IDs/cards auto-redacted with private Verify Match (`Alex Morgan` / `4821` in seed data).
5. **Complaints (`/complaints`)** — VLM triage, severity scoring, spatial deduplication, and Student vs. Dean/Ops dispatch view + AI briefing.
6. **Study Assistant (`/study`)** — Weekly study minutes, focus integrity (tab/phone switch detection during Pomodoro), finals calendar & local `"Where should I start?"` AI planner. *(Notes upload / knowledge quiz intentionally deferred for later.)*

## Run
```bash
chmod +x run.sh
./run.sh
```
Open `http://localhost:8000` (or `http://<your-lan-ip>:8000` from phones on the same Wi-Fi).
