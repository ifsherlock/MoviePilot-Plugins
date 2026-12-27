from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple

from ..timeline.timeline_vad import load_subtitle_file
from .subtitle_text_formatting import normalize_subtitle_block


@dataclass(frozen=True)
class SubtitleCue:
    start: int
    end: int
    text: str
    source_index: int


def merge_subtitle_files(first_path: Path, second_path: Path, output_path: Path) -> Dict[str, int]:
    """Merge two text subtitle files, using first_path as the top-language order."""
    import pysubs2

    output_format = output_path.suffix.lower()
    if output_format not in {".srt", ".ass"}:
        raise ValueError("双语合成仅支持 SRT 和 ASS 输出")

    try:
        first_subtitles = load_subtitle_file(pysubs2, first_path)
        second_subtitles = load_subtitle_file(pysubs2, second_path)
    except (RuntimeError, ValueError) as exc:
        raise ValueError(f"原字幕无法解析: {exc}") from exc
    first_cues = _extract_cues(first_subtitles.events)
    second_cues = _extract_cues(second_subtitles.events)
    if not first_cues or not second_cues:
        raise ValueError("两份字幕都必须包含有效的文字和时间轴")

    pairs, unmatched_first, unmatched_second = _pair_overlapping_cues(first_cues, second_cues)
    merged = pysubs2.SSAFile()
    if output_format == ".ass":
        merged.info.update({"PlayResX": "1920", "PlayResY": "1080"})
        merged.styles = _ass_styles(pysubs2)

    if output_format == ".ass":
        for cue in first_cues:
            merged.events.append(pysubs2.SSAEvent(
                start=cue.start, end=cue.end, text=_format_single_text(cue.text, output_format), style="Chinese"
            ))
        for cue in second_cues:
            merged.events.append(pysubs2.SSAEvent(
                start=cue.start, end=cue.end, text=_format_single_text(cue.text, output_format), style="English"
            ))
    else:
        for first, second in pairs:
            merged.events.append(pysubs2.SSAEvent(
                start=first.start,
                end=first.end,
                text=_format_bilingual_text(first.text, second.text, output_format),
            ))
        for cue in [*unmatched_first, *unmatched_second]:
            merged.events.append(pysubs2.SSAEvent(
                start=cue.start,
                end=cue.end,
                text=_format_single_text(cue.text, output_format),
            ))

    merged.events.sort(key=lambda event: (event.start, event.end))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    merged.save(str(output_path), format_=output_format[1:], encoding="utf-8")
    return {
        "paired": len(pairs),
        "unmatched": len(unmatched_first) + len(unmatched_second),
        "events": len(merged.events),
    }


def _extract_cues(events: List[Any]) -> List[SubtitleCue]:
    cues = []
    for source_index, event in enumerate(events):
        if getattr(event, "is_comment", False):
            continue
        text = _plain_text(getattr(event, "plaintext", "") or "")
        start = max(0, int(getattr(event, "start", 0)))
        end = int(getattr(event, "end", 0))
        if text and end > start:
            cues.append(SubtitleCue(start=start, end=end, text=text, source_index=source_index))
    return sorted(cues, key=lambda cue: (cue.start, cue.end, cue.source_index))


def _plain_text(value: str) -> str:
    lines = [" ".join(line.split()) for line in str(value).replace("\r\n", "\n").split("\n")]
    return "\n".join(line for line in lines if line).strip()


def _pair_overlapping_cues(
    first_cues: List[SubtitleCue], second_cues: List[SubtitleCue]
) -> Tuple[List[Tuple[SubtitleCue, SubtitleCue]], List[SubtitleCue], List[SubtitleCue]]:
    pairs: List[Tuple[SubtitleCue, SubtitleCue]] = []
    used_second = set()
    first_candidate = 0
    for first in first_cues:
        while first_candidate < len(second_cues) and (
            first_candidate in used_second or second_cues[first_candidate].end <= first.start
        ):
            first_candidate += 1
        candidate_index = first_candidate
        while candidate_index < len(second_cues):
            second = second_cues[candidate_index]
            if second.start >= first.end:
                break
            if candidate_index in used_second:
                candidate_index += 1
                continue
            overlap = min(first.end, second.end) - max(first.start, second.start)
            shorter_duration = min(first.end - first.start, second.end - second.start)
            minimum_overlap = max(40, int(shorter_duration * 0.2))
            if overlap >= minimum_overlap:
                pairs.append((first, second))
                used_second.add(candidate_index)
                break
            candidate_index += 1
    matched_first_indices = {first.source_index for first, _ in pairs}
    unmatched_first = [cue for cue in first_cues if cue.source_index not in matched_first_indices]
    unmatched_second = [cue for index, cue in enumerate(second_cues) if index not in used_second]
    return pairs, unmatched_first, unmatched_second


def _format_single_text(text: str, output_format: str) -> str:
    text = normalize_subtitle_block(text)
    if output_format == ".ass":
        return text.replace("\n", r"\N")
    return text


def _format_bilingual_text(first_text: str, second_text: str, output_format: str) -> str:
    first_text = _format_single_text(first_text, output_format)
    second_text = _format_single_text(second_text, output_format)
    if output_format == ".ass":
        return f"{first_text}\\N{{\\rEnglish}}{second_text}"
    return f"{first_text}\n{second_text}"


def _ass_styles(pysubs2: Any) -> Dict[str, Any]:
    style = pysubs2.SSAStyle(
        fontname="Arial",
        fontsize=44,
        primarycolor=pysubs2.Color(255, 255, 255),
        outlinecolor=pysubs2.Color(0, 0, 0),
        outline=2.5,
        shadow=1.0,
        alignment=pysubs2.Alignment.BOTTOM_CENTER,
        marginl=48,
        marginr=48,
    )
    chinese = style.copy()
    chinese.marginv = 92
    english = style.copy()
    english.fontsize = 40
    english.primarycolor = pysubs2.Color(245, 245, 245)
    english.marginv = 48
    return {"Chinese": chinese, "English": english}
