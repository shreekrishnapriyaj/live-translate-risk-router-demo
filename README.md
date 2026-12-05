# Live Translate Risk-Based Router & Selective Abstention Demo

Interactive web demo and automated evaluation harness proving out a **deterministic pre-processing + risk-based model routing + selective abstention + two-layer PII redaction** architecture for real-time multimodal speech-to-speech translation (`google-genai` Gemini Live API + offline deterministic `MODE=mock`).

## Quick Start

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env

# Run interactive demo (defaults to MODE=mock — no API key required)
uvicorn app.main:app --reload --port 8000
```

Open `http://localhost:8000` in your browser.

### Live Gemini API Mode
Set `MODE=live` and `GEMINI_API_KEY=<your-key>` in `.env` (never commit `.env`), then restart `uvicorn`.

## Running Tests & Eval Release Gates

```bash
# Unit tests
pytest tests/unit

# All 4 blocking CI/CD release gates
pytest tests/evals

# Lint
ruff check .
```

## Architecture
See [ADR-0001](docs/adr/0001-risk-based-routing-and-abstention.md) and the golden evaluation set in `evals/golden_set_tanglish_er.md`.
