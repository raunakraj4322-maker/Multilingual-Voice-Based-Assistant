# Sharp — Multilingual Voice-Based AI Assistant

A voice-first AI assistant supporting **English, Hindi, Tamil, Telugu, and Hinglish**,
with a signature **Bridge Mode** for real-time two-way interpretation between speakers
of different languages, and a **Confidence-Aware AI** layer that asks for clarification
instead of guessing.

## Features

| Feature | Description |
|---|---|
| Personal Assistant | Voice + text chat, general Q&A, weather, reminders, daily planner |
| Bridge Mode | Two-way speech interpretation between Speaker A and Speaker B with turn-taking, replay, pause, manual transcript correction |
| Confidence-Aware AI | Detects ambiguous times ("8" → AM or PM?), missing locations, vague requests; requires confirmation for destructive actions |
| Document Assistant | Upload PDF/TXT, ask questions; answers cite page numbers and distinguish document content from general knowledge |
| Language Learning | English conversation practice + grammar correction with explanations |
| Daily Planner | Tasks (priority, due date, complete/delete) + reminders, plus "what do I need to do today?" summary |
| Conversation Memory | Per-session context so follow-ups like "explain it in Hindi" work; clearable |
| Accessibility | Dark/light/high-contrast themes, text-size scaling, keyboard nav, ARIA labels, screen-reader live regions, works without a mic |

## Stack

- **Backend:** Python + FastAPI, SQLite (stdlib `sqlite3`), `pypdf` for PDF extraction
- **Frontend:** Dependency-free vanilla JS/CSS SPA served by FastAPI (no build step)
- **Speech-to-text:** Browser Web Speech API (`SpeechRecognition`) — Chrome/Edge recommended
- **Text-to-speech:** Browser `speechSynthesis` with per-language voice selection
- **LLM:** Local **Ollama** with `qwen2.5:7b-instruct` (free, unlimited, private). Any OpenAI-compatible endpoint via env vars (Groq, Gemini, OpenAI, etc.)
- **Translation:** pair-aware routing — MyMemory (dedicated MT) for Tamil/Telugu pairs,
  LLM for Hindi/English pairs, with automatic fallback to the other engine
- **Weather:** Open-Meteo (free, no key)

> **Why vanilla JS instead of React/Vite?** The project spec lists React as a
> *recommended* stack. This environment has no Node toolchain, and a
> build-step-free frontend served by FastAPI is more reliable for a live demo.
> All functionality is implemented; the frontend is modular (`api.js`, `speech.js`, `app.js`).

## Quick start

```bash
pip install -r requirements.txt

# One-time: install Ollama (https://ollama.com) and pull the model
ollama pull qwen2.5:7b-instruct

python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

Open **http://localhost:8000** in Chrome or Edge (required for best speech support).

> **Using a hosted LLM instead?** Skip Ollama and set `LLM_BASE_URL` + `LLM_API_KEY`
> in `.env` (see below). The app auto-detects OpenAI-compatible endpoints.

### Tests

```bash
python -m pytest tests/ -q
```

## Configuration (.env)

All settings are optional — defaults use free services requiring **no API keys**.
See `.env.example`.

| Variable | Default | Purpose |
|---|---|---|
| `LLM_BASE_URL` | `http://localhost:11434/v1` | OpenAI-compatible endpoint (Ollama default) |
| `LLM_MODEL` | `qwen2.5:7b-instruct` | Model name |
| `LLM_API_KEY` | `ollama` | Bearer token (Ollama ignores it; set real key for hosted APIs) |
| `TRANSLATE_PROVIDER` | `llm` | `llm` or `mymemory` (order of providers) |
| `MAX_UPLOAD_BYTES` | `10485760` | Document upload size cap |
| `RATE_LIMIT_PER_MIN` | `60` | Per-IP API rate limit |

To use a hosted API, set e.g. `LLM_BASE_URL=https://api.groq.com/openai/v1`,
`LLM_MODEL=llama-3.3-70b-versatile`, and `LLM_API_KEY=<your key>`.
Free keys: console.groq.com or aistudio.google.com.

## How each requirement is met

- **Multilingual voice loop:** mic → Web Speech STT (per-language locale) → backend
  language detection (script-based + Hinglish heuristics) → intent engine → LLM reply →
  `speechSynthesis` in matching locale. Manual language selector overrides detection.
- **Bridge Mode:** turn-based (not fully continuous) pipeline — STT in Speaker A's
  language → `/api/translate` → TTS in Speaker B's language → auto turn-swap.
  Original + translated text shown, editable, replayable; pause/resume/clear included.
- **Confidence-aware:** rule-based ambiguity detection (AM/PM, missing time/location),
  confirmation gate for deletes, low-confidence badge in UI, clarification state machine
  that preserves context. Speech-recognition confidence is not exposed by the Web Speech
  API, so validation rules are used instead (documented limitation).
- **Security:** keys only in env vars (never shipped to frontend), CORS restricted,
  rate limiting, file-type/size validation, parameterized SQL, no audio stored,
  double-confirm data deletion.

## Known limitations

- **STT/TTS quality** depends on the browser/OS voices. Chrome/Edge on desktop give the
  best hi/ta/te support; Firefox has limited recognition languages. Speech recognition
  uses the language selected in the UI (or English in "Auto-detect" mode — pick the
  language manually for best results with non-English speech).
- **Bridge Mode is turn-based**, not continuous simultaneous interpretation — each
  speaker taps the mic per turn. This is a deliberate reliability choice.
- **LLM** defaults to local Ollama — first response after idle may take a few seconds
  while the model loads into memory. For a hosted model, set the `LLM_*` env vars.
- **Weather** requires a place name; it can't use GPS without an extra permission flow.
- **Reminders** are stored and listed, but there's no OS-level push notification —
  due reminders appear in the planner/assistant summary.
- **Document Q&A** quality depends on text extraction; scanned PDFs (images) yield no text.
- Session memory is in-memory (per server process), not persisted across restarts.

## Project layout

```
backend/
  main.py        FastAPI app, all REST endpoints, static hosting
  assistant.py   intent engine, language detection, clarification state, date parsing
  llm.py         LLM provider abstraction
  translate.py   translation (LLM → MyMemory fallback)
  weather.py     Open-Meteo client + NL description
  documents.py   upload validation, PDF/TXT extraction, chunking
  db.py          SQLite layer (reminders, tasks, documents, settings)
  config.py      env config, supported languages
static/
  index.html     SPA shell (6 views)
  css/app.css    themes, responsive layout, accessibility
  js/api.js      fetch client
  js/speech.js   STT/TTS wrappers
  js/app.js      all view logic incl. Bridge Mode
tests/test_api.py
```
