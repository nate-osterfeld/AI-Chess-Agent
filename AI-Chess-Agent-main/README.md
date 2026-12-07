# ChessHeads: AI Chess Coach

A multi-agent chess coach. Paste a game (PGN) and the system finds each side's biggest mistakes with
Stockfish, has a team of LLM agents explain them and design practice puzzles, and lets you chat with the
coach about the game. The coach remembers the conversation.

Team ChessHeads (Group 5): Nate Osterfeld, Sid Kakarlapudi, Jonah McKee.

## How it works

Patterns: **prompt chaining** plus **orchestrator-worker**, with a code-driven evaluator loop.

```
PGN --> [PGN guardrail] --> [Stockfish analysis] --> [Puzzle validator] --> Head Coach Orchestrator (LLM)
          plain code           plain code               plain code            |-- Game Analyst Agent   (2 tools)
                                                                              |-- Puzzle Designer Agent (2 tools)
                                                                              v
                                              [specialist-call check] --> [hint-leak loop, max 3 tries] --> UI

Chat:  question --> [length check] --> Chess Topic Guardrail (LLM) --> Interactive Coach (LLM, SQLite memory)
                                                                        --> [hint-leak check] --> UI
```

| Piece | Type | What it does |
|---|---|---|
| `guardrails.validate_pgn` | code | Rejects empty input, non-chess text, illegal moves, and over-long games before anything else runs |
| `scoring` + `analyze_game_with_stockfish` | code | Scores every move; mate scores are capped at +/-10 pawns; mistakes get a severity (inaccuracy 50 cp, mistake 100 cp, blunder 200 cp) |
| `scoring.validate_puzzle` | code | Keeps a mistake only if the position is legal, the best move beats the runner-up by at least 50 cp, and the game was not already decided |
| Head Coach Orchestrator | LLM | Calls both specialists as tools and writes the overview and puzzle text |
| Game Analyst Agent | LLM + 2 tools | `inspect_board_mechanics_tool`, `evaluate_fen_with_stockfish_tool` |
| Puzzle Designer Agent | LLM + 2 tools | `compare_blunder_vs_best_move_tool`, `log_training_theme_tool` |
| `orchestration.run_with_required_specialists` | code | Checks the tool-call trace; re-runs the Head Coach (max 3 attempts) if a specialist was skipped |
| `evaluator.enforce_hint_policy` | code + LLM | Checks every puzzle hint for the best move (SAN, coordinates, plain English). On a leak, the Hint Reviser agent rewrites it. Hard cap of 3 attempts, then the leaking text is redacted |
| Chess Topic Guardrail | LLM | Blocks non-chess chat messages before the coach runs; logs them to `flagged_messages.txt` |
| Interactive Coach Orchestrator | LLM + memory | Multi-turn chat. History is stored in SQLite (`chess_coach_memory.db`) per `session_id` and survives restarts |
| `themes.py` | code | Reads `training_log.txt` back so recurring weaknesses from earlier games are mentioned in the next analysis |

The response of `/api/analyze` includes `agent_trace` (which agents and tools ran), `validator_dropped`
(candidates rejected and why), `specialists_verified`, and `hint_checks`. This is orchestration output
shown in the UI. It is not tracing or telemetry: the Agents SDK's tracing is switched off.

## Setup

You need Python 3.10+ (tested on 3.13), Node 20.19+ (or 22.12+), an Azure OpenAI deployment, and Stockfish.

### 1. Install Stockfish

| OS | Command |
|---|---|
| Windows | Download from https://stockfishchess.org/download/, then either put `stockfish.exe` in `backend/` or set `STOCKFISH_PATH` |
| macOS | `brew install stockfish` |
| Ubuntu/Debian | `sudo apt install stockfish` (installs to `/usr/games/stockfish`; add it to your PATH or set `STOCKFISH_PATH=/usr/games/stockfish`) |

The backend looks for the engine in this order: `STOCKFISH_PATH`, your PATH, then `backend/stockfish[.exe]`.

### 2. Backend

```bash
cd backend
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env              # then edit .env: AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY
uvicorn main:app --reload --port 8000
```

Check it at http://127.0.0.1:8000/api/health. It should show your Stockfish path and `"azure_configured": true`.
If your Azure deployment is not named `gpt-5.4-ptu`, set `AZURE_OPENAI_DEPLOYMENT` in `.env`.

### 3. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open the URL Vite prints (usually http://localhost:5173).

### No API key? Browse the sample game

Open **My Saved Games** and click **Load Sample Game**. It is Morphy's Opera Game with real Stockfish
analysis. The coaching text in that sample is placeholder text; games you analyze yourself get real
agent-written explanations.

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest
```

The tests never call Azure (agent calls are replaced with scripted fakes, and the guardrail wiring is also
run through the real Agents SDK with a scripted model). Tests that need Stockfish are skipped if it is not installed.

## Guardrails at a glance

| Guardrail | Where | Failure it prevents |
|---|---|---|
| PGN validation (code) | `/api/analyze` | Empty input, non-chess text, illegal moves (400 with the exact move) |
| Question validation (code) | `/api/ask-coach` | Empty or oversized questions |
| Chess Topic Guardrail (LLM) | `/api/ask-coach` | Off-topic requests; the run is stopped and logged |
| Puzzle validator (code) | `/api/analyze` | Puzzles with no single clear answer, forced moves, already-decided games |
| Specialist-call check (code) | `/api/analyze` | The Head Coach skipping a specialist |
| Hint-leak loop (code + LLM, capped at 3) | `/api/analyze` | A hint that reveals the best move |
| Hint-leak check (code) | `/api/ask-coach` | A chat hint that reveals the best move while the puzzle is unsolved |

## Project layout

```
backend/
  main.py            FastAPI app, agents, endpoints
  guardrails.py      PGN validation, hint-leak detection
  scoring.py         score capping, severity thresholds, puzzle validator
  evaluator.py       capped hint-revision loop
  orchestration.py   specialist-call enforcement
  themes.py          reads training_log.txt back
  tests/             pytest suite
frontend/            React + Vite UI
ProposalCheckIns/    proposal and progress reports
```

## Known limitations

- Single-user local app: the tool-call trace is a module-level list, so two simultaneous requests would mix their traces.
- Thresholds (50/100/200 cp, 50 cp uniqueness margin, 8-pawn "decided" cutoff) are constants in `backend/scoring.py`; tune them there.
- The puzzle validator is strict. Mistakes where several moves are equally good are dropped, so a game may yield fewer than 3 puzzles per side (or none).
- The frontend stores saved games in browser `localStorage`; chat memory lives in the backend's SQLite file.
