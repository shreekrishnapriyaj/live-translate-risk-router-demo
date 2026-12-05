"""FR-4: Two-Layer PII/PHI Redaction Pipeline + Zero-Leak Logging Filter.

Layer 1 (Ingestion Gate): Deterministic regex & contextual scrubbers strip person names,
phone numbers, email addresses, and government IDs BEFORE logging or model routing.

Layer 2 (Capability Recognizer): Domain-specific medical/legal patterns strip PHI
(MRNs, Rx IDs, DOBs, legal/visa IDs) BEFORE writing to the eval flywheel.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from app.schemas import MaskedEntity

# Layer 1 patterns (Ingestion Gate)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_AADHAAR_RE = re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b")
_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_PASSPORT_RE = re.compile(r"(?i)\b(passport(?:\s*(?:no\.?|number|#|:))?\s*)([A-Z0-9]{6,10})\b")
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[\s-])?(?:\(?\d{3,5}\)?[\s-]\d{4,5}(?:[\s-]\d{4})?|\d{10})(?!\w)"
)
_PERSON_CONTEXT_RE = re.compile(
    r"((?i:\b(?:my name is|i am|i'm|patient(?:\s+name)?\s*(?:is|:)?|"
    r"name\s*:|mr\.|mrs\.|ms\.|dr\.)))\s+"
    r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})"
)

# Layer 2 patterns (Medical / Legal Capability Recognizer)
_MRN_RE = re.compile(
    r"(?i)\b(MRN|Medical\s+Record(?:\s+Number)?)\s*(?:#|:|\s)\s*([A-Z0-9-]{4,15})\b"
)
_RX_RE = re.compile(r"(?i)\b(Rx|Prescription\s*ID)\s*(?:#|:|\s)\s*([A-Z0-9-]{4,15})\b")
_DOB_RE = re.compile(
    r"(?i)\b(DOB|Date\s+of\s+Birth)\s*(?::|\s)\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})\b"
)
_LEGAL_ID_RE = re.compile(
    r"(?i)\b(Case|FIR|Docket|Visa)\s*(?:#|No\.?|:|\s)\s*([A-Z0-9-]{4,15})\b"
)


@dataclass
class ScrubResult:
    layer1_text: str
    layer2_text: str
    entities: list[MaskedEntity] = field(default_factory=list)


class TwoLayerPIIScrubber:
    """Applies Layer-1 ingestion redaction and Layer-2 domain PHI/legal redaction."""

    def scrub_layer1(self, raw_text: str) -> tuple[str, list[MaskedEntity]]:
        entities: list[MaskedEntity] = []
        counts: dict[str, int] = {}
        text = raw_text

        def next_token(entity_type: str) -> str:
            counts[entity_type] = counts.get(entity_type, 0) + 1
            token = f"[{entity_type}_{counts[entity_type]}]"
            entities.append(MaskedEntity(layer=1, type=entity_type, token=token))
            return token

        # 1. Contextual person names (preserve prefix, replace name)
        def _replace_person(match: re.Match[str]) -> str:
            prefix = match.group(1)
            return f"{prefix} {next_token('PERSON')}"

        text = _PERSON_CONTEXT_RE.sub(_replace_person, text)

        # 2. Emails
        text = _EMAIL_RE.sub(lambda _: next_token("EMAIL"), text)

        # 3. Government / National IDs
        text = _SSN_RE.sub(lambda _: next_token("ID"), text)
        text = _AADHAAR_RE.sub(lambda _: next_token("ID"), text)
        text = _PAN_RE.sub(lambda _: next_token("ID"), text)
        text = _PASSPORT_RE.sub(lambda m: f"{m.group(1)}{next_token('ID')}", text)

        # 4. Phone numbers (Indian 5-5 like 98401-55210, +91, US, 10-digit)
        text = _PHONE_RE.sub(lambda _: next_token("PHONE"), text)

        return text, entities

    def scrub_layer2(self, layer1_text: str) -> tuple[str, list[MaskedEntity]]:
        entities: list[MaskedEntity] = []
        counts: dict[str, int] = {}
        text = layer1_text

        def next_token(entity_type: str) -> str:
            counts[entity_type] = counts.get(entity_type, 0) + 1
            token = f"[{entity_type}_{counts[entity_type]}]"
            entities.append(MaskedEntity(layer=2, type=entity_type, token=token))
            return token

        # 1. Medical Record Number (MRN #448921 -> MRN [PHI_MRN_1])
        text = _MRN_RE.sub(lambda m: f"{m.group(1)} {next_token('PHI_MRN')}", text)

        # 2. Prescription / Rx IDs
        text = _RX_RE.sub(lambda m: f"{m.group(1)} {next_token('PHI_RX')}", text)

        # 3. Date of Birth
        text = _DOB_RE.sub(lambda m: f"{m.group(1)} {next_token('PHI_DOB')}", text)

        # 4. Legal / Customs IDs
        text = _LEGAL_ID_RE.sub(lambda m: f"{m.group(1)} {next_token('LEGAL_ID')}", text)

        return text, entities

    def scrub_both(self, raw_text: str) -> ScrubResult:
        l1_text, l1_entities = self.scrub_layer1(raw_text)
        l2_text, l2_entities = self.scrub_layer2(l1_text)
        return ScrubResult(
            layer1_text=l1_text,
            layer2_text=l2_text,
            entities=[*l1_entities, *l2_entities],
        )


class PIILoggingFilter(logging.Filter):
    """Defense-in-depth logging filter ensuring raw PII/PHI never hits stdout/logs."""

    def __init__(self) -> None:
        super().__init__()
        self._scrubber = TwoLayerPIIScrubber()

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._scrubber.scrub_both(record.msg).layer2_text
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: (
                        self._scrubber.scrub_both(v).layer2_text
                        if isinstance(v, str)
                        else v
                    )
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    self._scrubber.scrub_both(arg).layer2_text
                    if isinstance(arg, str)
                    else arg
                    for arg in record.args
                )
        return True


def install_pii_log_filter() -> None:
    """Attach PIILoggingFilter to the root logger and app/uvicorn loggers."""
    pii_filter = PIILoggingFilter()
    for name in ("", "app", "uvicorn", "uvicorn.error", "uvicorn.access"):
        target = logging.getLogger(name)
        if not any(isinstance(f, PIILoggingFilter) for f in target.filters):
            target.addFilter(pii_filter)
