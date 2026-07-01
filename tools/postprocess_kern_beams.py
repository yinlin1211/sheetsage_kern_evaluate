#!/usr/bin/env python3
"""Add HookTheory-style default beaming to generated Humdrum/Kern files."""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path


@dataclass
class DataRow:
    token: str
    harmony: str


@dataclass
class BeamStats:
    groups: int = 0
    tokens: int = 0


def parse_recip(token: str) -> tuple[str, Decimal] | None:
    match = re.match(r"^(\d+)(\.*)", token)
    if not match:
        return None
    duration_str = "".join(match.groups())
    denom = Decimal(match.group(1))
    dur = Decimal("4") / denom
    if match.group(2):
        # Match the original HookTheory converter: dotted durations are parsed
        # as one dot only.
        dur *= Decimal("1.5")
    return duration_str, dur


def parse_meter(line: str) -> tuple[int, int] | None:
    first = line.split("\t", 1)[0]
    match = re.fullmatch(r"\*M(\d+)/(\d+)", first)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def beats_per_bar(meter: tuple[int, int] | None) -> Decimal:
    if meter is None:
        return Decimal("4")
    numerator, denominator = meter
    return Decimal(numerator) * Decimal(4) / Decimal(denominator)


def add_beam_marker(token: str, marker: str) -> str:
    tie_mark = ""
    clean_token = token
    for mark in ["[", "]", "_"]:
        if mark in token:
            tie_mark = mark
            clean_token = token.replace(mark, "")
            break
    return f"{clean_token}{marker}{tie_mark}"


def is_beamable_note(token: str) -> bool:
    if not token:
        return False
    if "r" in token or "q" in token:
        return False
    if re.search(r"[LJKk]", token):
        return False
    clean = token
    for mark in ["[", "]", "_"]:
        clean = clean.replace(mark, "")
    for duration in ["8", "16", "32", "64", "12", "24", "48"]:
        if clean.startswith(duration):
            remaining = clean[len(duration) :]
            return not remaining or not remaining[0].isdigit()
    return False


def finalize_beam_group(group: list[DataRow], stats: BeamStats) -> list[str]:
    if not group:
        return []
    if len(group) == 1:
        row = group[0]
        return [f"{row.token}\t{row.harmony}"]
    result: list[str] = []
    for index, row in enumerate(group):
        token = row.token
        if index == 0:
            token = add_beam_marker(token, "L")
        elif index == len(group) - 1:
            token = add_beam_marker(token, "J")
        result.append(f"{token}\t{row.harmony}")
    stats.groups += 1
    stats.tokens += len(group)
    return result


def process_measure(lines: list[str], meter: tuple[int, int] | None, stats: BeamStats) -> list[str]:
    if not lines:
        return lines
    result: list[str] = []
    beat_position = Decimal("0")
    bar_len = beats_per_bar(meter)
    epsilon = Decimal("0.0001")
    beam_group: list[DataRow] = []

    for line in lines:
        if line.startswith("="):
            result.extend(finalize_beam_group(beam_group, stats))
            beam_group = []
            result.append(line)
            beat_position = Decimal("0")
            continue

        if not line or "\t" not in line:
            result.extend(finalize_beam_group(beam_group, stats))
            beam_group = []
            result.append(line)
            continue

        parts = line.split("\t")
        token = parts[0]
        harmony = parts[1] if len(parts) > 1 else "."
        recip = parse_recip(token)
        if recip is None:
            result.extend(finalize_beam_group(beam_group, stats))
            beam_group = []
            result.append(line)
            continue

        _, duration = recip
        raw_next_pos = beat_position + duration
        next_beat_integer = int(raw_next_pos + epsilon)
        current_beat_integer = int(beat_position + epsilon)
        crossed_boundary = next_beat_integer > current_beat_integer
        is_at_boundary = abs(raw_next_pos - Decimal(round(raw_next_pos))) < epsilon
        crosses_or_ends_beat = crossed_boundary or (is_at_boundary and duration < Decimal("0.99"))

        if is_beamable_note(token):
            beam_group.append(DataRow(token, harmony))
            if crosses_or_ends_beat:
                result.extend(finalize_beam_group(beam_group, stats))
                beam_group = []
        else:
            result.extend(finalize_beam_group(beam_group, stats))
            beam_group = []
            result.append(line)

        if is_at_boundary:
            beat_position = Decimal(round(raw_next_pos)) % bar_len
        else:
            beat_position = raw_next_pos % bar_len

    result.extend(finalize_beam_group(beam_group, stats))
    return result


def add_default_beams(text: str) -> tuple[str, BeamStats]:
    lines = text.splitlines()
    output: list[str] = []
    measure: list[str] = []
    meter: tuple[int, int] | None = None
    stats = BeamStats()

    for line in lines:
        parsed_meter = parse_meter(line)
        if parsed_meter is not None:
            meter = parsed_meter

        if line.startswith("="):
            output.extend(process_measure(measure, meter, stats))
            measure = [line]
        elif measure:
            measure.append(line)
        else:
            output.append(line)

    output.extend(process_measure(measure, meter, stats))
    return "\n".join(output) + "\n", stats


def process_file(src: Path, dst: Path) -> BeamStats:
    text, stats = add_default_beams(src.read_text(encoding="utf-8"))
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8")
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("src", type=Path, help="Input .krn file or directory")
    parser.add_argument("dst", type=Path, help="Output .krn file or directory")
    parser.add_argument("--batch", action="store_true", help="Process every *.krn file in src into dst")
    args = parser.parse_args()

    if args.batch:
        args.dst.mkdir(parents=True, exist_ok=True)
        files = sorted(args.src.glob("*.krn"))
        total = BeamStats()
        for src in files:
            stats = process_file(src, args.dst / src.name)
            total.groups += stats.groups
            total.tokens += stats.tokens
        print(f"processed={len(files)} groups={total.groups} tokens={total.tokens} output_dir={args.dst}")
    else:
        stats = process_file(args.src, args.dst)
        print(f"groups={stats.groups} tokens={stats.tokens} output={args.dst}")


if __name__ == "__main__":
    main()
