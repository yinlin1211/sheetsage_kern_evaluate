#!/usr/bin/env python3
"""Audit SheetSage output.ly coverage before score-level Kern evaluation."""

from __future__ import annotations

import argparse
import json
import re
from fractions import Fraction
from pathlib import Path

import sheetsage_ly_to_kern as converter


STAFF_TOKEN_RE = re.compile(r"[a-gr](?:is|es)?[,']*\d*\.?~?")
KNOWN_CHORD_QUALITIES = {"maj", "m", "m7", "7", "maj7", "sus4", "dim"}


def extract_staff_tokens(ly_text: str) -> list[str]:
    staff = converter.extract_staff_music(ly_text)
    body = converter.strip_commands(staff).replace("|", " ")
    return body.split()


def extract_chord_qualities(ly_text: str) -> list[str]:
    chord_block = converter.extract_braced_after(ly_text, r"\chordmode")
    tokens = re.findall(
        r"[a-gr](?:is|es)?(?:\d+(?:\*\d+)?)?(?::([A-Za-z0-9.+-]+))?",
        chord_block,
    )
    return [quality or "maj" for quality in tokens]


def duration_sum_from_ly(ly_text: str) -> Fraction:
    events = converter.parse_melody(converter.extract_staff_music(ly_text))
    return sum((event.dur for event in events), Fraction(0))


def duration_sum_from_krn(krn_text: str) -> Fraction:
    total = Fraction(0)
    for line in krn_text.splitlines():
        if not line or line.startswith("!") or line.startswith("*") or line.startswith("="):
            continue
        token = line.split("\t", 1)[0]
        total += converter.parse_duration(re.match(r"^(\d+\.*)", token).group(1)) if re.match(r"^(\d+\.*)", token) else Fraction(0)
    return total


def audit_one(ly_path: Path, krn_path: Path) -> dict[str, object]:
    ly_text = ly_path.read_text(encoding="utf-8", errors="ignore")
    krn_text = krn_path.read_text(encoding="utf-8", errors="ignore") if krn_path.exists() else ""
    staff_tokens = extract_staff_tokens(ly_text)
    unsupported_staff = [tok for tok in staff_tokens if not STAFF_TOKEN_RE.fullmatch(tok)]
    qualities = extract_chord_qualities(ly_text)
    unsupported_chords = sorted(set(qualities) - KNOWN_CHORD_QUALITIES)
    ly_duration = duration_sum_from_ly(ly_text)
    krn_duration = duration_sum_from_krn(krn_text) if krn_text else Fraction(-1)
    meter = re.search(r"\\time\s+(\d+)/(\d+)", ly_text)
    bar_len = Fraction(4, 1)
    if meter:
        bar_len = Fraction(int(meter.group(1)) * 4, int(meter.group(2)))
    return {
        "uid": ly_path.parent.name,
        "krn_exists": krn_path.exists(),
        "unsupported_staff_tokens": unsupported_staff[:20],
        "unsupported_chord_qualities": unsupported_chords,
        "ly_duration": str(ly_duration),
        "krn_duration": str(krn_duration),
        "duration_match": ly_duration == krn_duration,
        "meter": f"{meter.group(1)}/{meter.group(2)}" if meter else "missing",
        "bar_count_float": float(ly_duration / bar_len) if bar_len else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ly_root", type=Path)
    parser.add_argument("krn_dir", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    rows = [
        audit_one(ly_path, args.krn_dir / f"{ly_path.parent.name}.krn")
        for ly_path in sorted(args.ly_root.glob("*/output.ly"))
    ]
    failures = [
        row
        for row in rows
        if not row["krn_exists"]
        or row["unsupported_staff_tokens"]
        or row["unsupported_chord_qualities"]
        or not row["duration_match"]
    ]
    summary = {
        "ly_files": len(rows),
        "krn_files": len(list(args.krn_dir.glob("*.krn"))),
        "failed_rows": len(failures),
        "missing_krn": sum(1 for row in rows if not row["krn_exists"]),
        "unsupported_staff_rows": sum(1 for row in rows if row["unsupported_staff_tokens"]),
        "unsupported_chord_rows": sum(1 for row in rows if row["unsupported_chord_qualities"]),
        "duration_mismatch_rows": sum(1 for row in rows if not row["duration_match"]),
        "meters": sorted({row["meter"] for row in rows}),
    }
    result = {"summary": summary, "failures": failures}
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
