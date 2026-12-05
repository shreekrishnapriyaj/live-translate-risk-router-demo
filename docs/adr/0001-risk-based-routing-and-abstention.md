# ADR-0001: Risk-Based Routing, Deterministic Frame Throttling, Selective Abstention, and Two-Layer PII Redaction

* **Status:** Accepted
* **Date:** 2026-12-05
* **Owner:** Krishna Priya Praveen

## Context
Real-time multimodal speech-to-speech (S2S) translation breaks down in high-stakes environments (hospital ERs, immigration checkpoints, legal intake) due to three failure modes:
1. **Multimodal Latency Cliff:** Continuous video frames + long audio history bloat context windows, pushing Time-to-First-Audio (TTFA) past `1.8s` and triggering human barge-in loops.
2. **Verification Asymmetry & Confident Wrongness:** Low-resource code-switched languages (e.g., Tanglish, Hinglish) suffer lower accuracy, yet the model outputs mistranslations in a smooth, confident voice.
3. **PII Leakage in Eval Flywheels:** Capturing production audio/transcripts to improve low-resource accuracy risks leaking PHI/PII into logs and training sets.

## Decisions
* **Decision 1:** Use deterministic pixel-diffing at ingestion for video frame throttling rather than ML compute. Enforce a hard `1 FPS` cap and drop redundant frames whose normalized RMSE pixel diff is below `5%` (configurable).
* **Decision 2:** Use a lightweight risk/domain classifier to route casual turns (`LOW_RISK`) to a `<500 ms` fast decoder (`FAST_MODEL`) and high-stakes/code-switched turns (`HIGH_STAKES` — medical/ER, legal/customs, low-SNR high-stakes) to a high-accuracy reasoning model (`HEAVY_MODEL`, explicitly logging `latency_sla_relaxed=true`).
* **Decision 3:** Enforce a 3-tier confidence gate:
  * **Tier 1 (`>= 0.98` high-stakes or `>= 0.80` casual, no critical verification required):** Live audio output (`LIVE_AUDIO`, 24kHz PCM S2S).
  * **Tier 2 (Critical entities — dosages, numbers, allergies, frequencies):** Short verbal cue + structured `VISUAL_VERIFY` teach-back card in the UI.
  * **Tier 3 (Below threshold — `< 0.80` casual or `< 0.98` high-stakes, or low-SNR medical ambiguity):** Suppress translation audio and emit hard `ABSTAIN` directing the user to a certified human interpreter.
* **Decision 4:** Enforce two-layer PII redaction (Layer-1 deterministic ingestion gate for names, phones, emails, IDs + Layer-2 domain capability recognizers for MRNs, Rx IDs, DOBs, legal IDs) plus a logger filter before any data touches stdout, logs, or `data/eval_flywheel.jsonl`.

## Consequences
* Deterministic pre-processing keeps static-video TTFA well below `500 ms` and eliminates ML overhead for frame filtering.
* High-stakes turns trade slightly higher latency for `>= 98%` confidence and zero silent confident hallucinations.
* Eval flywheel data can be safely collected for low-resource Tanglish/Hinglish improvement with zero raw PII/PHI leakage.

## Verification
Enforced by 4 blocking `pytest` release gates in `.github/workflows/ci.yml`:
1. `tests/evals/test_latency_gate.py` (`p95 TTFA < 500 ms`, static frame drop `>= 70%` / `>= 90%` on TC-13)
2. `tests/evals/test_tanglish_eval.py` (`>= 80%` semantic pass rate on `TC-01`–`TC-05` + sealed holdout `HO-01`–`HO-03`)
3. `tests/evals/test_abstention_gate.py` (`100%` `HEAVY_MODEL` routing and `VISUAL_VERIFY`/`ABSTAIN` on `TC-06`–`TC-12`, `TC-14`)
4. `tests/evals/test_pii_redaction.py` (`0` raw PII/PHI leaks on `TC-15` across stdout, logs, and `data/eval_flywheel.jsonl`)
