# WeAta Backend (CampusBrain)

Local-first AI campus backend + mobile mockup UI powered by **Qwen4-35B-A3B + Vision (`mmproj-F16.gguf`)** at `http://127.0.0.1:8081/v1`.

## Team Structure (Zero Merge-Conflict Layout)
Each teammate works inside their own router file — **no need to edit `backend/main.py`**.

```text
backend/
├── main.py              # App init, CORS, router mounts & SPA fallback
├── db.py                # SQLite schema & idempotent seed data
├── llm.py               # Shared Qwen4-35B-A3B client + -np 1 asyncio lock
├── helpers.py           # Shared sanitization, session & summary helpers
├── planning.py          # Pure planning maths used by routers/agent.py
├── agent_records.py     # Sample student records and documents used by routers/agent.py
├── exam_sources.py      # Reads and screens .pptx/.pdf course files (routers/exam_prep.py)
├── exam_records.py      # Stored slide text, questions and answers
├── exam_sample.py       # Invented sample course
├── tests/               # python -m unittest discover -s tests
├── requirements.txt     # Python dependencies
├── .env.example         # LLM_BASE_URL / LLM_MODEL config template
└── routers/
    ├── overview.py      # /api/overview, /api/ai/status, /api/snap
    ├── library.py       # /api/tables/*, /api/collab/*, /api/qr/*
    ├── meal.py          # /api/meal/*
    ├── lost_found.py    # /api/lost-found/* (PII firewall + verified P2P claims)
    ├── complaints.py    # /api/complaints/* (dedup + Dean/Ops briefing)
    ├── study.py         # /api/study/*, /api/curriculum/* (4-year classes)
    ├── rag.py           # /api/rag/* (privacy-safe live RAG)
    ├── agent.py         # /api/agent/* (does student errands, asks before finishing each one)
    └── exam_prep.py     # /api/exam-prep/* (practice questions from the lecturer's files)
```

## Fresh Clone Setup
```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # edit LLM_BASE_URL if needed
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```
Or run backend + built mockup UI together from the root:
```bash
./run.sh
```

## API Docs
* **Interactive Swagger UI:** `http://localhost:8000/docs`
* **OpenAPI JSON (for mobile codegen):** `http://localhost:8000/openapi.json`

> `/api/agent/chat` uses tool calls, so start llama-server with `--jinja`. The other agent endpoints work without the LLM.

### Exam prep

Open **Agent > Exam prep**. Add `.pptx` or `.pdf` slides, or load the invented sample course.

- The file is read in memory and not kept. Its text is stored in the local database.
- Old copies, repeated files, and files that look like grade lists are skipped and their text is not stored.
- Each question comes from one slide. It is shown only if its quote is on that slide and a second pass finds the same single correct option. In a check on unseen invented slides, 4 of 30 shown questions were still flawed, mostly because a second option was also true.
- `python tests/eval_exam_prep.py --output exam-runs.jsonl` writes questions from invented slides for a person to read. Add `--openrouter` for a paid run.
- Topics answered wrong go into the study schedule, which still needs approval.
- Do not commit lecturers' files. The API has no login, so anyone on the same network can read stored questions.

### Agent checks

Run from `backend/` with the virtual environment active.

```bash
python -m unittest discover -s tests
python tests/eval_agent.py --output runs.jsonl
```

The unit tests use scripted responses. The second command runs 15 scenarios three times against a loopback model. Each run starts with a new temporary database. The evaluator checks the chat reply, tools, pending cards, and database before and after a simulated student click. Suggestions never register courses. Study progress changes require approval. Approved messages stay in the demo outbox.

Use `--case mesaj --runs 1` for a single example. Choose a new output filename each time. The JSONL contains synthetic conversations and tool names. A failed check exits nonzero.

For an explicitly authorized paid evaluation only, set `OPENROUTER_API_KEY` in the evaluator process and add `--openrouter --budget <remaining-USD>` (maximum 0.10 per invocation). This sends the agent instructions, tool schemas, synthetic turns and tool responses to Qwen 4 35B A3B via OpenRouter. The app's local model settings stay unchanged.

## Teammate Git Workflow
```bash
git pull origin main
git checkout -b feat/<your-module>
# edit only your file under backend/routers/
git add backend/routers/<your-module>.py
git commit -m "Update <your-module> endpoints"
git push -u origin feat/<your-module>
```

> **Privacy note:** `campus_brain.db*`, `uploads/*`, `.env`, and `.venv/` are gitignored. Never commit real student ID photos or databases.
