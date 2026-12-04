"""Read Claude Code transcript JSONL: its records, its leading fields, and a markdown render of its conversation."""

import itertools
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Optional

HEADER_SCAN_RECORDS = 64
EMPTY_RENDER = "_No conversational text found in transcript._\n"
SPEAKERS = {"user": "User", "assistant": "Assistant"}


def records(path: Path) -> Iterator[dict[str, Any]]:
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            record = _json_object(line)
            if record is not None:
                yield record


def first_string_field(path: Path, key: str) -> Optional[str]:
    for record in itertools.islice(records(path), HEADER_SCAN_RECORDS):
        value = record.get(key)
        if isinstance(value, str):
            return value
    return None


def render_markdown(path: Path) -> str:
    sections: list[str] = []
    for record in records(path):
        kind = record.get("type")
        speaker = SPEAKERS.get(kind) if isinstance(kind, str) else None
        message = record.get("message")
        text = _text_of(message.get("content") if isinstance(message, dict) else None)
        if speaker is None or not text:
            continue
        timestamp = str(record.get("timestamp") or "")[:16].replace("T", " ")
        header = f"## {speaker} — {timestamp}" if timestamp else f"## {speaker}"
        sections.append(f"{header}\n\n{text}\n")
    return "\n".join(sections) if sections else EMPTY_RENDER


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    parts = [block.get("text") for block in content if isinstance(block, dict) and block.get("type") == "text"]
    return "\n".join(part for part in parts if isinstance(part, str) and part).strip()


def _json_object(line: str) -> Optional[dict[str, Any]]:
    try:
        value = json.loads(line)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None
