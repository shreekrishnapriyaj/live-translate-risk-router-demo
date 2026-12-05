# AGENTS.md

Guidance for AI coding agents working in `live-translate-risk-router-demo`.

## Architecture & Skills Baseline
- Skills from [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) are installed via submodule at `.skills/agent-skills/` and copied into `.devin/skills/`.
- All architectural decisions are logged in `docs/adr/NNNN-*.md` (starting with `ADR-0001`).
- Golden evaluation fixtures live in `evals/golden_set_tanglish_er.json` and sealed holdouts in `evals/holdout_tanglish.json`.

## Non-Negotiable Guardrails
1. **Zero-PII Leak:** Raw unredacted PII/PHI must never be written to stdout, application logs, or `data/eval_flywheel.jsonl`.
2. **Dual-Mode Execution:** `MODE=mock` must run completely offline without API keys and power all CI release gates; `MODE=live` connects to the Gemini Live API via `google-genai`.
3. **Zero Silent Confident Hallucinations:** High-stakes turns (medical, legal/customs, critical dosages/allergies) below confidence threshold or with critical entities must emit `VISUAL_VERIFY` or `ABSTAIN`.
4. **Never commit `.env` or API keys.**

## Commands
- `uv pip install -e ".[dev]"` — install dependencies in `.venv`
- `uvicorn app.main:app --reload --port 8000` — run local demo server
- `pytest tests/unit` — run unit tests
- `pytest tests/evals` — run all 4 blocking CI/CD release gates
- `ruff check .` — lint Python sources
