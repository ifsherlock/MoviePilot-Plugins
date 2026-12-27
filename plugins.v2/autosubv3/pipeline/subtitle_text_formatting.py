from __future__ import annotations

import re
import unicodedata
from typing import Any, List


_CLOSING_PUNCTUATION = frozenset("，。！？、；：,.!?;:)]}）】》」』’”")
_PUNCTUATION_BREAKS = frozenset("，。！？、；：,.!?;:)]}）】》」』’”")
MAX_SUBTITLE_LINE_WIDTH = 42


def normalize_subtitle_block(value: Any) -> str:
    text = str(value or "").replace("\\N", "\n").replace("\\n", "\n")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines: List[str] = []
    for raw_line in text.split("\n"):
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            continue
        line = re.sub(r"[ \t]+([，。！？、；：,.!?;:])", r"\1", line)
        lines.extend(_wrap_line(line, MAX_SUBTITLE_LINE_WIDTH))
    return "\n".join(lines)


def _char_width(char: str) -> int:
    if unicodedata.combining(char):
        return 0
    return 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1


def _display_width(text: str) -> int:
    return sum(_char_width(char) for char in text)


def _wrap_line(text: str, max_width: int) -> List[str]:
    lines: List[str] = []
    current = ""
    for char in text:
        current += char
        while _display_width(current) > max_width:
            fit = 0
            width = 0
            for index, candidate in enumerate(current):
                next_width = width + _char_width(candidate)
                if next_width > max_width:
                    break
                fit = index + 1
                width = next_width

            boundary = 0
            for index, candidate in enumerate(current[:fit]):
                if candidate.isspace() or (
                    candidate in _PUNCTUATION_BREAKS
                    and (index == 0 or current[index - 1] != candidate)
                    and (index + 1 == fit or current[index + 1] != candidate)
                ):
                    boundary = index + 1
            split = boundary or fit
            while split < len(current) and current[split] in _CLOSING_PUNCTUATION:
                if _display_width(current[:split + 1]) <= max_width:
                    split += 1
                else:
                    split = max(1, split - 1)
                    break
            split = max(1, split)
            lines.append(current[:split].rstrip())
            current = current[split:].lstrip()

    if current:
        lines.append(current.rstrip())
    return lines
