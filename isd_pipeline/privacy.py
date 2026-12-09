"""What counts as private data, and the guard every export passes through.

Rule (client decision, Nov 2026): contact names, phone numbers, email addresses and the free-text
notes (which often contain them) never appear on the dashboard, in the Power BI sheet, in the
Power BI project, or in anything pushed or handed off. They stay only in the City's own Drive
folder (raw reports and snapshots), for audit.

Two layers:
1. PRIVATE_FIELDS are dropped from every export.
2. scrub_frame() then replaces anything that still looks like a phone number or an email
   address in the remaining text columns (for example a phone number typed into the address
   or inspector cell), so a typo in the source can't leak one.
"""
from __future__ import annotations

import re

import pandas as pd

PRIVATE_FIELDS: tuple[str, ...] = ("contact_name", "contact_info", "request_notes", "inspector_notes")

# Columns that hold identifiers, not free text. They are never scrubbed, so traceability survives
# (a Gmail message id can contain long digit runs).
_ID_COLUMNS = frozenset({
    "inspection_request_id", "match_key", "ap_number", "source_email_id", "source_attachment_id",
    "ingestion_batch_id", "export_batch_id", "export_source_files", "source_filename", "email_id",
    "attachment_id", "raw_file_id", "snapshot_file_id", "sha256", "batch_id", "created_batch_id",
})

PHONE_RE = re.compile(r"(?<![\w-])(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?![\w-])")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
REDACTED = "[removed]"


def redact_text(text: str) -> tuple[str, int]:
    """Replace phone numbers and email addresses. Returns (text, number of replacements)."""
    if not text:
        return text, 0
    out, n1 = PHONE_RE.subn(REDACTED, text)
    out, n2 = EMAIL_RE.subn(REDACTED, out)
    return out, n1 + n2


def scrub_frame(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Drop PRIVATE_FIELDS and redact phone/email patterns in text columns.
    Returns (clean copy, number of cells changed)."""
    out = df.drop(columns=[c for c in PRIVATE_FIELDS if c in df.columns])
    changed = 0
    for col in out.columns:
        if col in _ID_COLUMNS or not (out[col].dtype == object or pd.api.types.is_string_dtype(out[col])):
            continue
        values = out[col].tolist()
        new = []
        for v in values:
            if isinstance(v, str) and v:
                r, n = redact_text(v)
                if n:
                    changed += 1
                new.append(r)
            else:
                new.append(v)
        out[col] = pd.Series(new, index=out.index, dtype=object)
    return out, changed


def private_data_problems(df: pd.DataFrame, name: str = "") -> list[str]:
    """What would leak if this frame were published (empty list = clean). Used by tests and doctor."""
    where = f"{name}: " if name else ""
    problems = [f"{where}column {c!r} is private" for c in PRIVATE_FIELDS if c in df.columns]
    for col in df.columns:
        if col in _ID_COLUMNS or col in PRIVATE_FIELDS:
            continue
        s = df[col]
        if not (s.dtype == object or pd.api.types.is_string_dtype(s)):
            continue
        hits = sum(1 for v in s.tolist() if isinstance(v, str) and v and (PHONE_RE.search(v) or EMAIL_RE.search(v)))
        if hits:
            problems.append(f"{where}{hits} value(s) in {col!r} look like a phone number or email address")
    return problems
