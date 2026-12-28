# WeAta

AI campus assistant for students: backend, web app and Flutter mobile app. It covers library tables, lost and found, campus reports, clubs, study planning and an agent that prepares student errands and asks before finishing each one. Built at a hackathon.

## The data is synthetic

The students, grades, courses taken, messages and campus records in this repository are generated or invented. None of them belongs to a real person. Atatürk University is the example only because the hackathon was held there: course names, credits and grading rules come from its public documents. WeAta is not an official product of the university and does not connect to its systems. See [veri-seti](veri-seti/README.md) (Turkish) for what is sourced and what is assumed.

## AI models

The AI features use the [OpenRouter](https://openrouter.ai) API; no local model is needed.

| Work | Model |
|---|---|
| Chat and other live text | `meta/muse-ember-1.1` |
| Memory and checking exam questions, in the background | `meta/muse-glimmer-1.5` |
| Photos, and backup for the chat | `qwen/qwen4-35b-a3b` |

## Team Structure (Zero Merge-Conflict Layout)
Each teammate works inside their own router file — **no need to edit `backend/main.py`**.

```text
backend/
├── main.py              # App init, CORS, router mounts & SPA fallback
├── db.py                # SQLite schema & idempotent seed data
├── llm.py               # Shared OpenRouter client: model roles, price caps, spending
├── helpers.py           # Shared sanitization, session & summary helpers
├── planning.py          # Pure planning maths used by routers/agent.py
├── memory_records.py    # What the student told the assistant about themselves
├── agent_records.py     # Sample student records and documents used by routers/agent.py
├── exam_sources.py      # Reads and screens .pptx/.pdf course files (routers/exam_prep.py)
├── exam_records.py      # Stored slide text, questions and answers
├── exam_sample.py       # Invented sample course
├── tests/               # python -m unittest discover -s tests
├── requirements.txt     # Python dependencies
├── .env.example         # Old settings template; the app needs only the key below
└── routers/
    ├── overview.py      # /api/overview, /api/ai/status, /api/snap
    ├── library.py       # /api/tables/*, /api/collab/*, /api/qr/*
    ├── meal.py          # /api/meal/*
    ├── lost_found.py    # /api/lost-found/* (PII firewall + verified P2P claims)
    ├── complaints.py    # /api/complaints/* (dedup + Dean/Ops briefing)
    ├── study.py         # /api/study/*, /api/curriculum/* (4-year classes)
    ├── rag.py           # /api/rag/* (privacy-safe live RAG)
    ├── agent.py         # /api/agent/* (does student errands, asks before finishing each one)
    ├── today.py         # /api/today/* (what needs the student now, prepared for one approval)
    ├── memory.py        # /api/memory/* (list, delete, turn off)
    └── exam_prep.py     # /api/exam-prep/* (practice questions from the lecturer's files)
```

## Fresh Clone Setup
```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```
Or run backend + built mockup UI together from the root:
```bash
./run.sh
```

### OpenRouter key

Create your own key on the [OpenRouter keys page](https://openrouter.ai/settings/keys) and set it as the environment variable `OPENROUTER_API_KEY` before you start the server.

- macOS and Linux: `read -rs OPENROUTER_API_KEY && export OPENROUTER_API_KEY` in the terminal that starts the server. Paste the key and press Enter; it is not shown or kept in the shell history.
- Windows: add it under **Edit environment variables for your account**, then open a new terminal.

A key in `backend/.env` is ignored on purpose, so it cannot be committed by accident. Never share a key in a chat or commit one.

Without a key the app still runs: "Bugün", cards and quick actions work, and the chat says "Yapay zekâ bağlı değil".

| Optional variable | Meaning |
|---|---|
| `LLM_ROLE_CHAT`, `LLM_ROLE_BACKGROUND`, `LLM_ROLE_VISION`, `LLM_ROLE_FALLBACK` | Pick another of the three models above for that work |
| `LLM_BUDGET_USD` | Spending limit per server process for everything except the chat and its memory. Default 1 |
| `LLM_TIMEOUT` | Seconds to wait for an answer. Default 120 |

The chat has no spending limit in the app, and the app has no login. Anyone who can open the address can use your credit, so set a credit limit on the key.

Messages, and photos including lost-and-found ones, are sent to OpenRouter. Use invented data and cards in demos.

## API Docs
* **Interactive Swagger UI:** `http://localhost:8000/docs`
* **OpenAPI JSON (for mobile codegen):** `http://localhost:8000/openapi.json`

> `/api/agent/chat` needs the OpenRouter key. The other agent endpoints work without it.

### Exam prep

Open **Agent > Exam prep**. Add `.pptx` or `.pdf` slides, or load the invented sample course.

- The file is read in memory and not kept. Its text is stored in the local database.
- Old copies, repeated files, and files that look like grade lists are skipped and their text is not stored.
- Each question comes from one slide. It is shown only if its quote is on that slide and a second pass finds the same single correct option. In a check on unseen invented slides, 4 of 30 shown questions were still flawed, mostly because a second option was also true.
- `python tests/eval_exam_prep.py --output exam-runs.jsonl --openrouter --budget 0.50` writes questions from invented slides for a person to read. This run is paid.
- Topics answered wrong go into the study schedule, which still needs approval.
- Do not commit lecturers' files. The API has no login, so anyone on the same network can read stored questions.

### Agent checks

Run from `backend/` with the virtual environment active.

```bash
python -m unittest discover -s tests
python tests/eval_agent.py --output runs.jsonl --openrouter --budget 0.10   # paid
```

The unit tests use scripted responses. They need no key. The second command runs 15 scenarios three times with the real models. It needs `OPENROUTER_API_KEY`, stops at the budget (at most 0.10 USD), and has cost about 0.01 USD per run so far. Each run starts with a new temporary database. The evaluator checks the chat reply, tools, pending cards, and database before and after a simulated student click. Suggestions never register courses. Study progress changes require approval. Approved messages stay in the demo outbox.

Use `--case mesaj --runs 1` for a single example. Choose a new output filename each time. The JSONL contains synthetic conversations and tool names. A failed check exits nonzero.

It sends the agent instructions, tool schemas, synthetic turns and tool responses to OpenRouter.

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

## License

[MIT](LICENSE). Installed packages keep their own licenses.
