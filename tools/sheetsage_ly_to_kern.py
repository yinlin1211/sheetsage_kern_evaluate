#!/usr/bin/env python3
"""Convert SheetSage's simple output.ly format to a Humdrum-like .krn file.

This is intentionally not a general LilyPond parser. It targets SheetSage output
with one ChordNames block and one Staff block.
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path


PITCH_BASE = {
    "c": "c",
    "d": "d",
    "e": "e",
    "f": "f",
    "g": "g",
    "a": "a",
    "b": "b",
}


@dataclass
class Event:
    start: Fraction
    dur: Fraction
    token: str


def lily_root_to_kern_text(root: str) -> str:
    m = re.fullmatch(r"([a-g])(is|es)?", root)
    if not m:
        raise ValueError(f"Unsupported chord root: {root}")
    letter, accidental = m.groups()
    suffix = ""
    if accidental == "is":
        suffix = "#"
    elif accidental == "es":
        suffix = "-"
    return letter.upper() + suffix


def extract_braced_after(text: str, marker: str) -> str:
    idx = text.index(marker)
    start = text.index("{", idx)
    depth = 0
    for pos in range(start, len(text)):
        ch = text[pos]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1 : pos]
    raise ValueError(f"Unclosed block after {marker}")


def extract_staff_music(text: str) -> str:
    staff = extract_braced_after(text, r"\new Staff")
    # SheetSage wraps the actual staff contents in one extra braced block.
    if "{" in staff:
        return extract_braced_after(staff, "{")
    return staff


def strip_commands(music: str) -> str:
    music = re.sub(r"\\clef\s+\w+", " ", music)
    music = re.sub(r"\\key\s+\w+\s+\\\w+", " ", music)
    music = re.sub(r"\\time\s+\d+/\d+", " ", music)
    music = re.sub(r"\\tempo\s+\d+\s*=\s*\d+", " ", music)
    return music


def parse_duration(raw: str | None, last: Fraction | None = None) -> Fraction:
    if not raw:
        if last is None:
            raise ValueError("Missing first duration")
        return last
    dots = raw.count(".")
    denom = int(raw.replace(".", ""))
    dur = Fraction(4, denom)
    add = dur
    for _ in range(dots):
        add /= 2
        dur += add
    return dur


def lily_pitch_to_kern(name: str, octave_marks: str) -> str:
    if name == "r":
        return "r"
    m = re.fullmatch(r"([a-g])(is|es)?", name)
    if not m:
        raise ValueError(f"Unsupported pitch: {name}")
    letter, accidental = m.groups()
    kern = PITCH_BASE[letter]
    # In kern, octave 4 is lowercase, octave 5 doubles lowercase letters, etc.
    octave = 3 + octave_marks.count("'") - octave_marks.count(",")
    if octave >= 4:
        kern = kern * (octave - 3)
    else:
        kern = kern.upper() * (4 - octave)
    if accidental == "is":
        kern += "#"
    elif accidental == "es":
        kern += "-"
    return kern


# Mirrors hooktheory_to_kern's KERN_VALUES: longest first so greedy decomposition
# picks the largest representable unit. Includes double-dotted, triplets, 64th.
KERN_DURATION_TABLE: list[tuple[Fraction, str]] = sorted([
    (Fraction(4, 1),   "1"),  (Fraction(7, 2),   "2.."), (Fraction(3, 1),   "2."),
    (Fraction(2, 1),   "2"),  (Fraction(7, 4),   "4.."), (Fraction(3, 2),   "4."),
    (Fraction(1, 1),   "4"),  (Fraction(7, 8),   "8.."), (Fraction(3, 4),   "8."),
    (Fraction(2, 3),   "6"),  (Fraction(1, 2),   "8"),   (Fraction(3, 8),   "16."),
    (Fraction(1, 3),   "12"), (Fraction(1, 4),   "16"),  (Fraction(3, 16),  "32."),
    (Fraction(1, 6),   "24"), (Fraction(1, 8),   "32"),  (Fraction(1, 12),  "48"),
    (Fraction(1, 16),  "64"), (Fraction(1, 24),  "96"),
], key=lambda x: -x[0])

_KERN_DUR_BY_FRACTION = {frac: name for frac, name in KERN_DURATION_TABLE}


def duration_to_kern(dur: Fraction) -> str:
    if dur in _KERN_DUR_BY_FRACTION:
        return _KERN_DUR_BY_FRACTION[dur]
    parts = split_duration(dur)
    if not parts:
        raise ValueError(f"Unsupported duration: {dur}")
    return "".join(_KERN_DUR_BY_FRACTION[p] for p in parts)


def split_duration(dur: Fraction) -> list[Fraction]:
    if dur <= 0:
        return []
    # Approximate to the finest supported grid (1/96 = 64th-note triplets) so
    # LilyPond's exact Fraction durations snap onto kern's representable values.
    frac = Fraction(dur).limit_denominator(96)
    parts: list[Fraction] = []
    remaining = frac
    max_notes = 50
    while remaining > 0 and len(parts) < max_notes:
        for value, _ in KERN_DURATION_TABLE:
            if value <= remaining:
                parts.append(value)
                remaining -= value
                break
        else:
            raise ValueError(f"Unsupported duration: {dur} (remaining {remaining})")
    return parts


def kern_event_body(token: str) -> str:
    match = re.match(r"^\d+\.*(.+)$", token)
    if not match:
        raise ValueError(f"Unsupported kern token: {token}")
    return match.group(1).replace("[", "").replace("_", "").replace("]", "")


def retime_kern_event(
    event: Event,
    part_start: Fraction,
    part_end: Fraction,
    slice_start: Fraction,
    slice_end: Fraction,
    part_idx: int,
    n_parts: int,
) -> str:
    """Return a KRN token for one segment of a melody/rest event.

    Two layers of tie logic, mirroring hooktheory_to_kern's _build_body:

    Outer (event vs grid slice): a note event may span multiple grid slices
    (because a chord changes mid-note, or a bar line falls inside it). Across
    those slice boundaries the note must be tied: first slice opens `[`,
    middle slices carry `_`, last slice closes `]`.

    Inner (slice vs split_duration): a single grid slice whose duration isn't
    a single kern value is decomposed into several notes by split_duration.
    Those decomposed notes are tied together so they still sound as one note,
    even when the event itself fits inside the slice with no outer tie.
    """
    body = kern_event_body(event.token)
    dur_str = duration_to_kern(part_end - part_start)
    token = dur_str + body
    if "r" in body:
        return token

    event_end = event.start + event.dur
    # Outer: does this event extend beyond the current grid slice?
    outer_starts = event.start >= slice_start - Fraction(1, 1000) and event_end > slice_end + Fraction(1, 1000)
    outer_ends = event.start < slice_start - Fraction(1, 1000) and abs(event_end - slice_end) < Fraction(1, 1000)
    outer_middle = event.start < slice_start - Fraction(1, 1000) and event_end > slice_end + Fraction(1, 1000)

    # Inner: split_duration produced more than one note for this slice
    inner = n_parts > 1
    is_first = part_idx == 0
    is_last = part_idx == n_parts - 1

    if inner:
        # Outer + inner combined
        if outer_starts and is_first and outer_ends and is_last:
            mark = "_"
        elif outer_starts and is_first:
            mark = "["
        elif outer_ends and is_last:
            mark = "]"
        elif outer_middle or (outer_starts and not is_first) or (outer_ends and not is_last):
            mark = "_"
        else:
            # No outer tie, but slice was split: tie the decomposed parts together
            mark = "[" if is_first else ("]" if is_last else "_")
        return token + mark

    # No inner split
    if outer_starts and outer_ends:
        return token + "_"
    if outer_starts:
        return token + "["
    if outer_ends:
        return token + "]"
    if outer_middle:
        return token + "_"
    return token


def retime_kern_event_parts(event: Event, start: Fraction, end: Fraction) -> list[tuple[Fraction, str]]:
    parts: list[tuple[Fraction, str]] = []
    offset = start
    durs = split_duration(end - start)
    n = len(durs)
    for idx, dur in enumerate(durs):
        part_end = offset + dur
        token = retime_kern_event(event, offset, part_end, start, end, idx, n)
        parts.append((offset, token))
        offset = part_end
    return parts


# --- Beaming: ported from hooktheory_to_kern's _apply_beaming family ----------
# Kern beams eighth-notes-and-smaller that share a beat. L marks the first note
# of a beam group, J the last; notes in between carry no beam mark. Beams never
# cross a beat boundary. Ties ([ _ ]) are preserved alongside the beam marks.

BEAMABLE_DURATIONS = ("8", "16", "32", "64", "12", "24", "48")


def parse_duration_from_token(mel_token: str) -> Fraction:
    if not mel_token:
        return Fraction(0)
    clean = mel_token
    for mark in ("[", "]", "_", "L", "J"):
        clean = clean.replace(mark, "")
    dur_str = ""
    for ch in clean:
        if ch.isdigit() or ch == ".":
            dur_str += ch
        else:
            break
    if not dur_str:
        return Fraction(0)
    has_dot = "." in dur_str
    has_double_dot = dur_str.count(".") == 2
    dur_num = dur_str.replace(".", "")
    if not dur_num:
        return Fraction(0)
    base = Fraction(4, int(dur_num))
    if has_double_dot:
        return base * Fraction(7, 4)
    if has_dot:
        return base * Fraction(3, 2)
    return base


def is_beamable_note(mel_token: str) -> bool:
    if not mel_token or "r" in mel_token or "q" in mel_token:
        return False
    clean = mel_token
    for mark in ("[", "]", "_", "L", "J"):
        clean = clean.replace(mark, "")
    for dur in BEAMABLE_DURATIONS:
        if clean.startswith(dur):
            rest = clean[len(dur):]
            if not rest or not rest[0].isdigit():
                return True
    return False


def finalize_beam_group(beam_group: list[tuple[str, str]]) -> list[str]:
    if not beam_group:
        return []
    if len(beam_group) == 1:
        mel, harm = beam_group[0]
        return [f"{mel}\t{harm}"]
    out: list[str] = []
    for idx, (mel, harm) in enumerate(beam_group):
        tie = ""
        clean = mel
        for mark in ("[", "]", "_"):
            if mark in mel:
                tie = mark
                clean = mel.replace(mark, "")
                break
        if idx == 0:
            new_tok = f"{clean}L{tie}"
        elif idx == len(beam_group) - 1:
            new_tok = f"{clean}J{tie}"
        else:
            new_tok = f"{clean}{tie}"
        out.append(f"{new_tok}\t{harm}")
    return out


def apply_beaming(body_lines: list[str], bar_len: Fraction, beats_per_bar: int) -> list[str]:
    """Beam consecutive beamable notes that stay within one beat.

    One beat = bar_len / beats_per_bar. For 4/4 that's 1; for 6/8 (compound)
    that's 3. Beams break when the next note would cross a beat boundary or
    land on a beat.
    """
    if beats_per_bar <= 0:
        beats_per_bar = 1
    beat_len = bar_len / beats_per_bar
    epsilon = Fraction(1, 1000)
    pos = Fraction(0)
    beam_group: list[tuple[str, str]] = []
    result: list[str] = []

    def flush() -> None:
        nonlocal beam_group
        if beam_group:
            result.extend(finalize_beam_group(beam_group))
            beam_group = []

    for line in body_lines:
        if line.startswith("="):
            flush()
            result.append(line)
            pos = Fraction(0)
            continue
        if not line or "\t" not in line:
            flush()
            result.append(line)
            continue
        parts = line.split("\t")
        mel = parts[0]
        harm = parts[1] if len(parts) > 1 else "."
        dur = parse_duration_from_token(mel)
        beamable = is_beamable_note(mel)
        next_pos = pos + dur
        cur_beat_idx = int(pos / beat_len + epsilon)
        next_beat_idx = int(next_pos / beat_len + epsilon)
        crossed = next_beat_idx > cur_beat_idx
        on_beat = abs(next_pos - round(next_pos / beat_len) * beat_len) < epsilon
        crosses_or_ends = crossed or (on_beat and dur < beat_len)
        if beamable:
            beam_group.append((mel, harm))
            if crosses_or_ends:
                flush()
        else:
            flush()
            result.append(line)
        pos = next_pos % bar_len
    flush()
    return result


def parse_melody(staff_music: str) -> list[Event]:
    body = strip_commands(staff_music)
    body = body.replace("|", " ")
    tokens = re.findall(r"[a-gr](?:is|es)?[,']*\d*\.?~?", body)
    events: list[Event] = []
    t = Fraction(0)
    last_dur: Fraction | None = None
    pending_ties: set[str] = set()
    for tok in tokens:
        tied = tok.endswith("~")
        clean = tok[:-1] if tied else tok
        m = re.fullmatch(r"([a-gr](?:is|es)?)([,']*)(\d*\.?)", clean)
        if not m:
            raise ValueError(f"Unsupported melody token: {tok}")
        name, octave_marks, dur_raw = m.groups()
        dur = parse_duration(dur_raw, last_dur)
        last_dur = dur
        pitch = lily_pitch_to_kern(name, octave_marks)
        kern_tok = duration_to_kern(dur) + pitch
        if pitch != "r":
            if pitch in pending_ties:
                kern_tok += "_" if tied else "]"
            elif tied:
                kern_tok += "["
            if tied:
                pending_ties.add(pitch)
            else:
                pending_ties.discard(pitch)
        events.append(Event(t, dur, kern_tok))
        t += dur
    return events


def normalize_chord_quality(quality: str | None) -> str:
    if quality is None:
        return "maj"
    return {
        "m": "min",
        "m7": "min7",
    }.get(quality, quality)


def parse_chords(chord_block: str) -> list[Event]:
    block = re.sub(r"\\set\s+[^\\\n]+", " ", chord_block)
    tokens = re.findall(r"(?:[a-g](?:is|es)?|s|r)(?:\d+(?:\*\d+)?)?(?::[A-Za-z0-9.+-]+)?", block)
    events: list[Event] = []
    t = Fraction(0)
    last_dur: Fraction | None = None
    for tok in tokens:
        m = re.fullmatch(r"((?:[a-g](?:is|es)?)|s|r)(\d+)?(?:\*(\d+))?(?::([A-Za-z0-9.+-]+))?", tok)
        if not m:
            raise ValueError(f"Unsupported chord token: {tok}")
        root, dur_raw, mult_raw, quality = m.groups()
        dur = parse_duration(dur_raw, last_dur)
        last_dur = dur
        if mult_raw:
            dur *= int(mult_raw)
        if root in {"s", "r"}:
            t += dur
            continue
        label = f"{lily_root_to_kern_text(root)}:{normalize_chord_quality(quality)}"
        events.append(Event(t, dur, label))
        t += dur
    return events


def parse_header(text: str) -> tuple[str, str, str, str, Fraction, int]:
    key_match = re.search(r"\\key\s+(\w+)\s+\\(\w+)", text)
    time_match = re.search(r"\\time\s+(\d+)/(\d+)", text)
    tempo_match = re.search(r"\\tempo\s+\d+\s*=\s*(\d+)", text)
    title_match = re.search(r'title\s*=\s*"([^"]*)"', text)
    key = "*C:" if not key_match else f"*{key_match.group(1).upper()}:"
    meter = "*M4/4" if not time_match else f"*M{time_match.group(1)}/{time_match.group(2)}"
    bar_len = Fraction(4, 1)
    beats_per_bar = 4
    if time_match:
        beats_per_bar = int(time_match.group(1))
        bar_len = Fraction(int(time_match.group(1)) * 4, int(time_match.group(2)))
    tempo = "*MM120" if not tempo_match else f"*MM{tempo_match.group(1)}"
    title = title_match.group(1) if title_match else ""
    return title, key, meter, tempo, bar_len, beats_per_bar


def convert(ly_path: Path) -> str:
    text = ly_path.read_text(encoding="utf-8")
    title, key, meter, tempo, bar_len, beats_per_bar = parse_header(text)
    chord_block = extract_braced_after(text, r"\chordmode")
    staff_music = extract_staff_music(text)
    melody = parse_melody(staff_music)
    chords = parse_chords(chord_block)

    head = ["!!!!SEGMENT:"]
    if title:
        head.append(f"!!!OTL: {title}")
    head += [
        "**kern\t**text",
        "*part1\t*part1",
        "*staff1\t*staff1",
        "*clefG2\t*",
        "*k[]\t*",
        f"{key}\t*",
        f"{meter}\t*",
        f"{tempo}\t*",
    ]

    total_dur = max(
        [event.start + event.dur for event in melody] + [event.start + event.dur for event in chords]
    )
    bar_starts: set[Fraction] = set()
    bar = Fraction(0)
    while bar <= total_dur:
        bar_starts.add(bar)
        bar += bar_len

    chord_by_start = {event.start: event.token for event in chords}
    grid = sorted(
        {event.start for event in melody}
        | {event.start + event.dur for event in melody}
        | set(chord_by_start)
        | bar_starts
    )
    body: list[str] = []
    melody_idx = 0
    for start, end in zip(grid, grid[1:]):
        if start >= total_dur or start == end:
            continue
        while melody_idx < len(melody) and melody[melody_idx].start + melody[melody_idx].dur <= start:
            melody_idx += 1
        if melody_idx >= len(melody):
            continue
        event = melody[melody_idx]
        if not (event.start <= start < event.start + event.dur):
            continue
        end = min(end, event.start + event.dur)
        if start in bar_starts:
            measure = int(start / bar_len) + 1
            body.append(f"={measure}\t={measure}")
        for part_start, token in retime_kern_event_parts(event, start, end):
            chord = chord_by_start.get(part_start, ".")
            body.append(f"{token}\t{chord}")

    body = apply_beaming(body, bar_len, beats_per_bar)
    lines = head + body + ["=\t=", "*-\t*-"]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ly_path", type=Path, help="One output.ly file, or a root containing */output.ly")
    parser.add_argument("krn_path", type=Path, help="One .krn output file, or an output directory for batch mode")
    parser.add_argument(
        "--batch",
        action="store_true",
        help="Convert every immediate child output.ly under ly_path to krn_path/<child>.krn",
    )
    args = parser.parse_args()
    if args.batch:
        args.krn_path.mkdir(parents=True, exist_ok=True)
        converted = 0
        failed: list[tuple[str, str]] = []
        for ly_path in sorted(args.ly_path.glob("*/output.ly")):
            out_path = args.krn_path / f"{ly_path.parent.name}.krn"
            try:
                out_path.write_text(convert(ly_path), encoding="utf-8")
                converted += 1
            except Exception as exc:  # noqa: BLE001 - report all conversion failures.
                failed.append((ly_path.parent.name, str(exc)))
        print(f"converted={converted} failed={len(failed)} output_dir={args.krn_path}")
        for name, err in failed[:20]:
            print(f"FAILED {name}: {err}")
        if failed:
            raise SystemExit(1)
    else:
        args.krn_path.parent.mkdir(parents=True, exist_ok=True)
        args.krn_path.write_text(convert(args.ly_path), encoding="utf-8")


if __name__ == "__main__":
    main()
