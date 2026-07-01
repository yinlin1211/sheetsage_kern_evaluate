#!/usr/bin/env python3
"""Render Ly, Ly->Kern, and reference Kern as a three-way comparison."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from render_four_bar_compare import (
    ROOT,
    add_kern_breaks,
    add_lilypond_breaks,
    add_lilypond_layout,
    pdf_first_page_png,
    render_lilypond,
    render_verovio,
    trim_white_bottom,
)


DEFAULT_REF_KRN_ROOT = Path("/mnt/ssd/lian/musicdiff/a2s-transformer/batch_infer_outputs/final_hooktheory_precomputed_muq")
DEFAULT_OUT = ROOT / "kern_eval_results" / "three_way_compare"


def add_reference_kern_breaks(text: str, bars_per_line: int) -> tuple[str, int]:
    lines = text.splitlines()
    out: list[str] = []
    breaks = 0
    next_unnumbered_measure = 1
    for line in lines:
        measure = None
        if line.startswith("="):
            head = line.split("\t", 1)[0]
            if head == "=":
                measure = next_unnumbered_measure
                next_unnumbered_measure += 1
            elif head[1:].isdigit():
                measure = int(head[1:])
                next_unnumbered_measure = measure + 1
        if measure is not None and measure > 1 and (measure - 1) % bars_per_line == 0:
            out.append("!!LO:LB:g=original")
            breaks += 1
        out.append(line)
    return "\n".join(out) + "\n", breaks


def copy_reference_krn(uid: str, out_dir: Path) -> Path:
    ref_path = DEFAULT_REF_KRN_ROOT / uid / "reference.krn"
    if not ref_path.exists():
        raise FileNotFoundError(ref_path)
    out_path = out_dir / "reference.krn"
    shutil.copyfile(ref_path, out_path)
    return out_path


def render_reference_krn(uid: str, out_dir: Path, bars_per_line: int) -> Path:
    ref_path = copy_reference_krn(uid, out_dir)
    ref_4bars = out_dir / "reference_4bars.krn"
    krn_text, break_count = add_reference_kern_breaks(ref_path.read_text(encoding="utf-8"), bars_per_line)
    ref_4bars.write_text(krn_text, encoding="utf-8")
    tmp_dir = out_dir / "_reference_render_tmp"
    tmp_dir.mkdir(exist_ok=True)
    tmp_krn = tmp_dir / ref_4bars.name
    shutil.copyfile(ref_4bars, tmp_krn)
    render_verovio(tmp_krn, tmp_dir, encoded_breaks=break_count > 0)
    tmp_svg = tmp_dir / "pred_4bars.verovio.svg"
    tmp_pdf = tmp_dir / "pred_4bars.verovio.pdf"
    ref_svg = out_dir / "reference_4bars.verovio.svg"
    ref_pdf_named = out_dir / "reference_4bars.verovio.pdf"
    if tmp_svg.exists():
        tmp_svg.replace(ref_svg)
    if tmp_pdf.exists():
        tmp_pdf.replace(ref_pdf_named)
    shutil.rmtree(tmp_dir)
    ref_png = out_dir / "reference_4bars.png"
    pdf_first_page_png(ref_pdf_named, ref_png)
    return ref_png


def add_label(image: Image.Image, label: str) -> Image.Image:
    font = ImageFont.load_default()
    pad = 12
    label_height = 34
    out = Image.new("RGB", (image.width, image.height + label_height), "white")
    out.paste(image, (0, label_height))
    draw = ImageDraw.Draw(out)
    draw.text((pad, 10), label, fill="black", font=font)
    return out


def three_way(left: Path, middle: Path, right: Path, out_path: Path) -> None:
    images = [
        add_label(trim_white_bottom(Image.open(left).convert("RGB")), "left: Ly / LilyPond"),
        add_label(trim_white_bottom(Image.open(middle).convert("RGB")), "middle: Ly->KRN / Verovio"),
        add_label(trim_white_bottom(Image.open(right).convert("RGB")), "right: reference KRN / Verovio"),
    ]
    gap = 20
    height = max(img.height for img in images)
    width = sum(img.width for img in images) + gap * (len(images) - 1)
    canvas = Image.new("RGB", (width, height), "white")
    x = 0
    for img in images:
        canvas.paste(img, (x, 0))
        x += img.width + gap
    canvas.save(out_path)


def render_uid(uid: str, out_root: Path, bars_per_line: int, krn_root: Path | None = None) -> None:
    ly_path = ROOT / "898audio" / uid / "output.ly"
    pred_krn_path = (krn_root or (ROOT / "sheetsage_pred_kern_from_ly")) / f"{uid}.krn"
    if not ly_path.exists():
        raise FileNotFoundError(ly_path)
    if not pred_krn_path.exists():
        raise FileNotFoundError(pred_krn_path)

    out_dir = out_root / uid
    out_dir.mkdir(parents=True, exist_ok=True)

    controlled_ly = out_dir / "source_4bars.ly"
    ly_text = add_lilypond_breaks(add_lilypond_layout(ly_path.read_text(encoding="utf-8")), bars_per_line)
    controlled_ly.write_text(ly_text, encoding="utf-8")
    source_pdf = render_lilypond(controlled_ly, out_dir)
    source_png = out_dir / "source_4bars.png"
    pdf_first_page_png(source_pdf, source_png)

    pred_4bars = out_dir / "pred_4bars.krn"
    pred_text, pred_breaks = add_kern_breaks(pred_krn_path.read_text(encoding="utf-8"), bars_per_line)
    pred_4bars.write_text(pred_text, encoding="utf-8")
    _, pred_pdf = render_verovio(pred_4bars, out_dir, encoded_breaks=pred_breaks > 0)
    pred_png = out_dir / "pred_4bars.png"
    pdf_first_page_png(pred_pdf, pred_png)

    ref_png = render_reference_krn(uid, out_dir, bars_per_line)
    three_way(source_png, pred_png, ref_png, out_dir / "three_way_page1.png")

    (out_dir / "README.txt").write_text(
        "\n".join(
            [
                f"uid: {uid}",
                f"bars_per_line: {bars_per_line}",
                f"reference_krn_root: {DEFAULT_REF_KRN_ROOT}",
                "source_4bars.*: left panel, original SheetSage output.ly rendered by LilyPond",
                "pred_4bars.*: middle panel, current Ly->KRN output rendered by Verovio",
                "reference_4bars.*: right panel, original/reference KRN rendered by Verovio",
                "three_way_page1.png: first-page three-way preview",
                "",
            ]
        ),
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("uids", nargs="+")
    parser.add_argument("--bars-per-line", type=int, default=4)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--krn-dir", type=Path, default=ROOT / "sheetsage_pred_kern_from_ly")
    args = parser.parse_args()
    for uid in args.uids:
        render_uid(uid, args.out_dir, args.bars_per_line, args.krn_dir)
        print(args.out_dir / uid)


if __name__ == "__main__":
    main()
