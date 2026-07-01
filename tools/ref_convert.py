#!/usr/bin/env python3
"""Reference-faithful reimplementation of hooktheory_to_kern's _build_body tie
and _apply_beaming logic, fed by the same ly parsing as sheetsage_ly_to_kern.

Used to diff against sheetsage_ly_to_kern.py on the same .ly input.
"""
from __future__ import annotations
import re, sys
from dataclasses import dataclass
from decimal import Decimal, getcontext
from fractions import Fraction
from pathlib import Path

getcontext().prec = 28

PITCH_BASE = {"c":"c","d":"d","e":"e","f":"f","g":"g","a":"a","b":"b"}

@dataclass
class Event:
    start: Fraction
    dur: Fraction
    token: str  # kern body (pitch only, no duration)

def lily_root_to_kern_text(root):
    m = re.fullmatch(r"([a-g])(is|es)?", root)
    letter, accidental = m.groups()
    suffix = "#" if accidental=="is" else ("-" if accidental=="es" else "")
    return letter.upper()+suffix

def extract_braced_after(text, marker):
    idx = text.index(marker)
    start = text.index("{", idx)
    depth=0
    for pos in range(start,len(text)):
        if text[pos]=="{": depth+=1
        elif text[pos]=="}":
            depth-=1
            if depth==0: return text[start+1:pos]
    raise ValueError

def extract_staff_music(text):
    staff = extract_braced_after(text, r"\new Staff")
    if "{" in staff: return extract_braced_after(staff, "{")
    return staff

def strip_commands(music):
    music = re.sub(r"\\clef\s+\w+"," ",music)
    music = re.sub(r"\\key\s+\w+\s+\\\w+"," ",music)
    music = re.sub(r"\\time\s+\d+/\d+"," ",music)
    music = re.sub(r"\\tempo\s+\d+\s*=\s*\d+"," ",music)
    return music

def parse_duration(raw, last=None):
    if not raw:
        if last is None: raise ValueError
        return last
    dots = raw.count(".")
    denom = int(raw.replace(".",""))
    dur = Fraction(4,denom)
    add = dur
    for _ in range(dots):
        add/=2; dur+=add
    return dur

def lily_pitch_to_kern(name, octave_marks):
    if name=="r": return "r"
    m = re.fullmatch(r"([a-g])(is|es)?", name)
    letter, accidental = m.groups()
    kern = PITCH_BASE[letter]
    octave = 3 + octave_marks.count("'") - octave_marks.count(",")
    if octave>=4: kern = kern*(octave-3)
    else: kern = kern.upper()*(4-octave)
    if accidental=="is": kern+="#"
    elif accidental=="es": kern+="-"
    return kern

KERN_VALUES = sorted([
    (Fraction(4,1),"1"),(Fraction(7,2),"2.."),(Fraction(3,1),"2."),
    (Fraction(2,1),"2"),(Fraction(7,4),"4.."),(Fraction(3,2),"4."),
    (Fraction(1,1),"4"),(Fraction(7,8),"8.."),(Fraction(3,4),"8."),
    (Fraction(2,3),"6"),(Fraction(1,2),"8"),(Fraction(3,8),"16."),
    (Fraction(1,3),"12"),(Fraction(1,4),"16"),(Fraction(3,16),"32."),
    (Fraction(1,6),"24"),(Fraction(1,8),"32"),(Fraction(1,12),"48"),
    (Fraction(1,16),"64"),(Fraction(1,24),"96"),
], key=lambda x:-x[0])

def duration_to_kern(dur):
    # reference: limit_denominator(96)
    frac = Fraction(dur).limit_denominator(96)
    decomposed=[]
    remaining=frac
    while remaining>0 and len(decomposed)<50:
        for value,kern_str in KERN_VALUES:
            if remaining>=value:
                decomposed.append(kern_str); remaining-=value; break
        else:
            break
    return decomposed

def parse_melody(staff_music):
    body = strip_commands(staff_music).replace("|"," ")
    tokens = re.findall(r"[a-gr](?:is|es)?[,']*\d*\.?~?", body)
    events=[]; t=Fraction(0); last_dur=None; pending_ties=set()
    for tok in tokens:
        tied = tok.endswith("~")
        clean = tok[:-1] if tied else tok
        m = re.fullmatch(r"([a-gr](?:is|es)?)([,']*)(\d*\.?)", clean)
        name,octave_marks,dur_raw = m.groups()
        dur = parse_duration(dur_raw, last_dur); last_dur=dur
        pitch = lily_pitch_to_kern(name, octave_marks)
        # reference does NOT add tie marks here; ties handled in _build_body.
        events.append(Event(t,dur,pitch))
        t+=dur
    return events

def normalize_chord_quality(q):
    if q is None: return "maj"
    return {"m":"min","m7":"min7"}.get(q,q)

def parse_chords(chord_block):
    block = re.sub(r"\\set\s+[^\\\n]+"," ",chord_block)
    tokens = re.findall(r"(?:[a-g](?:is|es)?|s|r)(?:\d+(?:\*\d+)?)?(?::[A-Za-z0-9.+-]+)?", block)
    events=[]; t=Fraction(0); last_dur=None
    for tok in tokens:
        m = re.fullmatch(r"((?:[a-g](?:is|es)?)|s|r)(\d+)?(?:\*(\d+))?(?::([A-Za-z0-9.+-]+))?", tok)
        root,dur_raw,mult_raw,quality = m.groups()
        dur = parse_duration(dur_raw, last_dur); last_dur=dur
        if mult_raw: dur*=int(mult_raw)
        if root in {"s","r"}: t+=dur; continue
        label = f"{lily_root_to_kern_text(root)}:{normalize_chord_quality(quality)}"
        events.append(Event(t,dur,label)); t+=dur
    return events

def parse_header(text):
    key_match = re.search(r"\\key\s+(\w+)\s+\\(\w+)", text)
    time_match = re.search(r"\\time\s+(\d+)/(\d+)", text)
    tempo_match = re.search(r"\\tempo\s+\d+\s*=\s*(\d+)", text)
    title_match = re.search(r'title\s*=\s*"([^"]*)"', text)
    key = "*C:" if not key_match else f"*{key_match.group(1).upper()}:"
    meter = "*M4/4" if not time_match else f"*M{time_match.group(1)}/{time_match.group(2)}"
    bar_len = Fraction(4,1); beats_per_bar=4
    if time_match:
        beats_per_bar = int(time_match.group(1))
        bar_len = Fraction(int(time_match.group(1))*4, int(time_match.group(2)))
    tempo = "*MM120" if not tempo_match else f"*MM{tempo_match.group(1)}"
    title = title_match.group(1) if title_match else ""
    return title,key,meter,tempo,bar_len,beats_per_bar

# ---- reference-faithful _build_body tie logic ----
# Decimal epsilon like reference
EPS = Decimal("0.0005")
EPS_B = Decimal("0.0001")

def build_body(melody, chords, bar_len, beats_per_bar):
    # reference uses Decimal beats; we operate in Fraction but compare with epsilon via Decimal.
    total_dur = max([e.start+e.dur for e in melody]+[e.start+e.dur for e in chords])
    bar_boundaries=[]
    cur=Fraction(0)
    while cur<=total_dur:
        bar_boundaries.append(cur); cur+=bar_len
    time_points = sorted(set(bar_boundaries +
        [e.start for e in melody] +
        [e.start+e.dur for e in melody] +
        [e.start for e in chords]))
    time_points = [tp for tp in time_points if tp<=total_dur]
    chord_by_start = {e.start:e.token for e in chords}

    body=[]
    for i in range(len(time_points)):
        start_beat = time_points[i]
        if i+1>=len(time_points): break
        end_beat = time_points[i+1]
        if end_beat<=start_beat: continue
        sb = Decimal(start_beat.numerator)/Decimal(start_beat.denominator)
        eb = Decimal(end_beat.numerator)/Decimal(end_beat.denominator)
        if eb<=sb+EPS: continue

        if sb>0 and abs(Fraction(beats_per_bar) and (start_beat % bar_len)) < Fraction(1,2000):
            bar_number = int(start_beat/bar_len)+1
            body.append(f"={bar_number}\t={bar_number}")
        elif start_beat==0:
            body.append("=1\t=1")

        harm = chord_by_start.get(start_beat, ".")
        # find active melody
        active=None
        for e in melody:
            if e.start<=sb+EPS and e.start+e.dur>sb+EPS:
                active=e; break
        slice_dur = end_beat-start_beat
        decomposed = duration_to_kern(slice_dur)
        if not decomposed: continue
        harm_printed=False
        for idx,dur_str in enumerate(decomposed):
            cur_harm = harm if (idx==0 and not harm_printed) else "."
            if cur_harm!=".": harm_printed=True
            if not active:
                mel_token = dur_str+"r"
            else:
                mel_token = dur_str+active.token
                note_end_dec = Decimal((active.start+active.dur).numerator)/Decimal((active.start+active.dur).denominator)
                active_start_dec = Decimal(active.start.numerator)/Decimal(active.start.denominator)
                is_tie_start = abs(active_start_dec-sb)<EPS and note_end_dec>(eb+EPS)
                is_tie_end = active_start_dec<(sb-EPS) and abs(note_end_dec-eb)<EPS
                is_tie_middle = active_start_dec<(sb-EPS) and note_end_dec>(eb+EPS)
                is_internal_tie = len(decomposed)>1
                if is_internal_tie:
                    if is_tie_start: mel_token += "[" if idx==0 else "_"
                    elif is_tie_middle: mel_token += "_"
                    elif is_tie_end: mel_token += "]" if idx==len(decomposed)-1 else "_"
                    else: mel_token += "[" if idx==0 else "]"
                else:
                    if is_tie_start: mel_token += "["
                    elif is_tie_end: mel_token += "]"
                    elif is_tie_middle: mel_token += "_"
            body.append(f"{mel_token}\t{cur_harm}")
    body = apply_beaming_ref(body, beats_per_bar)
    return body

def parse_duration_from_token_ref(mel_token):
    if not mel_token: return Decimal("0")
    clean = mel_token
    for mark in ["[","]","_"]:
        clean=clean.replace(mark,"")
    duration_str=""
    for ch in clean:
        if ch.isdigit() or ch==".": duration_str+=ch
        else: break
    if not duration_str: return Decimal("0")
    has_dot = "." in duration_str
    duration_num = duration_str.replace(".","")
    if not duration_num: return Decimal("0")
    try:
        base = Decimal("4")/Decimal(duration_num)
        if has_dot: return base*Decimal("1.5")
        return base
    except: return Decimal("0")

def is_beamable_note_ref(mel_token):
    if not mel_token: return False
    if "r" in mel_token: return False
    if "q" in mel_token: return False
    clean = mel_token
    for mark in ["[","]","_"]: clean=clean.replace(mark,"")
    for d in ["8","16","32","64","12","24","48"]:
        if clean.startswith(d):
            rest=clean[len(d):]
            if not rest or not rest[0].isdigit(): return True
    return False

def finalize_beam_group_ref(group):
    if not group: return []
    if len(group)==1:
        mel,harm=group[0]; return [f"{mel}\t{harm}"]
    out=[]
    for idx,(mel,harm) in enumerate(group):
        tie=""; clean=mel
        for mark in ["[","]","_"]:
            if mark in mel:
                tie=mark; clean=mel.replace(mark,""); break
        if idx==0: new=f"{clean}L{tie}"
        elif idx==len(group)-1: new=f"{clean}J{tie}"
        else: new=f"{clean}{tie}"
        out.append(f"{new}\t{harm}")
    return out

def apply_beaming_ref(body, beats_per_bar):
    result=[]; pos=Decimal("0"); group=[]
    for line in body:
        if line.startswith("="):
            if group: result.extend(finalize_beam_group_ref(group)); group=[]
            result.append(line); pos=Decimal("0"); continue
        if not line or "\t" not in line:
            if group: result.extend(finalize_beam_group_ref(group)); group=[]
            result.append(line); continue
        parts=line.split("\t")
        mel=parts[0]; harm=parts[1] if len(parts)>1 else "."
        dur=parse_duration_from_token_ref(mel)
        beamable=is_beamable_note_ref(mel)
        raw_next = pos+dur
        next_int = int(raw_next+EPS_B)
        cur_int = int(pos+EPS_B)
        crossed = next_int>cur_int
        at_boundary = abs(raw_next-round(raw_next))<EPS_B
        crosses_or_ends = crossed or (at_boundary and dur<Decimal("0.99"))
        if beamable:
            group.append((mel,harm))
            if crosses_or_ends:
                result.extend(finalize_beam_group_ref(group)); group=[]
        else:
            if group: result.extend(finalize_beam_group_ref(group)); group=[]
            result.append(line)
        if at_boundary:
            pos = Decimal(round(raw_next)) % beats_per_bar
        else:
            pos = raw_next % beats_per_bar
    if group: result.extend(finalize_beam_group_ref(group))
    return result

def convert(ly_path):
    text = ly_path.read_text(encoding="utf-8")
    title,key,meter,tempo,bar_len,beats_per_bar = parse_header(text)
    chord_block = extract_braced_after(text, r"\chordmode")
    staff_music = extract_staff_music(text)
    melody = parse_melody(staff_music)
    chords = parse_chords(chord_block)
    head = ["!!!!SEGMENT:"]
    if title: head.append(f"!!!OTL: {title}")
    head += ["**kern\t**text","*part1\t*part1","*staff1\t*staff1",
             "*clefG2\t*","*k[]\t*",f"{key}\t*",f"{meter}\t*",f"{tempo}\t*"]
    body = build_body(melody, chords, bar_len, beats_per_bar)
    lines = head+body+["=\t=","*-\t*-"]
    return "\n".join(lines)+"\n"

if __name__=="__main__":
    out = convert(Path(sys.argv[1]))
    sys.stdout.write(out)
