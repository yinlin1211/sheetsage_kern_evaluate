#!/usr/bin/env python3
"""Render SheetSage Ly and converted Kern with matching 4-bar line breaks."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "kern_eval_results" / "four_bar_compare"
LILYPOND_IMAGE = "chrisdonahue/sheetsage"


def add_lilypond_layout(text: str) -> str:
    layout = r"""

#(set-global-staff-size 18)

\paper {
  paper-width = 8.5\in
  paper-height = 60\in
  print-page-number = ##f
  oddFooterMarkup = ##f
  evenFooterMarkup = ##f
  oddHeaderMarkup = ##f
  evenHeaderMarkup = ##f
  indent = 0\mm
  short-indent = 0\mm
  ragged-right = ##f
  ragged-last = ##f
  system-system-spacing = #'((basic-distance . 16) (minimum-distance . 10) (padding . 2))
}

\layout {
  \context {
    \Score
    \override SpacingSpanner.uniform-stretching = ##t
  }
}
"""
    header_override = '\n\\header { tagline = ##f }\n'
    if "\\paper" in text:
        return text + header_override
    marker = '#(set-default-paper-size "letter")'
    if marker in text:
        return text.replace(marker, marker + layout, 1) + header_override
    return layout + "\n" + text + header_override


def add_lilypond_breaks(text: str, bars_per_line: int) -> str:
    out: list[str] = []
    in_string = False
    escaped = False
    bar_count = 0
    for char in text:
        out.append(char)
        if char == "\\" and not escaped:
            escaped = True
            continue
        if char == '"' and not escaped:
            in_string = not in_string
        if char == "|" and not in_string:
            bar_count += 1
            if bar_count % bars_per_line == 0:
                out.append(r" \break")
        escaped = False
    return "".join(out)


def add_kern_breaks(text: str, bars_per_line: int) -> tuple[str, int]:
    lines = text.splitlines()
    out: list[str] = []
    breaks = 0
    for line in lines:
        measure = None
        if line.startswith("="):
            head = line.split("\t", 1)[0]
            if head[1:].isdigit():
                measure = int(head[1:])
        if measure is not None and measure > 1 and (measure - 1) % bars_per_line == 0:
            out.append("!!LO:LB:g=original")
            breaks += 1
        out.append(line)
    return "\n".join(out) + "\n", breaks


def run(cmd: list[str], cwd: Path) -> None:
    subprocess.run(cmd, cwd=cwd, check=True)


def render_lilypond(ly_path: Path, out_dir: Path) -> Path:
    if shutil.which("lilypond"):
        run(["lilypond", "-s", "--pdf", "-o", "source_4bars", ly_path.name], out_dir)
    elif shutil.which("docker"):
        run(
            [
                "docker",
                "run",
                "--rm",
                "-u",
                f"{os.getuid()}:{os.getgid()}",
                "-v",
                f"{out_dir}:/work",
                LILYPOND_IMAGE,
                "/bin/bash",
                "-lc",
                f"cd /work && lilypond -s --pdf -o source_4bars {ly_path.name}",
            ],
            out_dir,
        )
    else:
        raise RuntimeError("Need either lilypond on PATH or docker with the SheetSage image.")
    return out_dir / "source_4bars.pdf"


def render_verovio(krn_path: Path, out_dir: Path, encoded_breaks: bool) -> tuple[Path, Path]:
    import cairosvg
    import verovio

    toolkit = verovio.toolkit()
    options = {
        "pageWidth": 2600,
        "pageHeight": 2970,
        "adjustPageHeight": 1,
        "scale": 40,
        "pageMarginLeft": 50,
        "pageMarginRight": 50,
        "pageMarginTop": 50,
        "pageMarginBottom": 50,
    }
    if encoded_breaks:
        options["breaks"] = "encoded"
    toolkit.setOptions(options)
    if not toolkit.loadData(krn_path.read_text(encoding="utf-8")):
        raise RuntimeError(f"Verovio failed to load {krn_path}")
    svg = toolkit.renderToSVG(1)
    svg_path = out_dir / "pred_4bars.verovio.svg"
    pdf_path = out_dir / "pred_4bars.verovio.pdf"
    svg_path.write_text(svg, encoding="utf-8")
    cairosvg.svg2pdf(url=str(svg_path), write_to=str(pdf_path))
    return svg_path, pdf_path


def pdf_first_page_png(pdf_path: Path, png_path: Path) -> None:
    if not shutil.which("pdftoppm"):
        return
    prefix = png_path.with_suffix("")
    run(
        [
            "pdftoppm",
            "-f",
            "1",
            "-l",
            "1",
            "-singlefile",
            "-png",
            "-r",
            "160",
            str(pdf_path),
            str(prefix),
        ],
        png_path.parent,
    )


def side_by_side(left: Path, right: Path, out_path: Path) -> None:
    if not left.exists() or not right.exists():
        return
    left_img = trim_white_bottom(Image.open(left).convert("RGB"))
    right_img = trim_white_bottom(Image.open(right).convert("RGB"))
    height = max(left_img.height, right_img.height)
    width = left_img.width + right_img.width + 20
    canvas = Image.new("RGB", (width, height), "white")
    canvas.paste(left_img, (0, 0))
    canvas.paste(right_img, (left_img.width + 20, 0))
    canvas.save(out_path)


def trim_white_bottom(image: Image.Image, threshold: int = 248, padding: int = 40) -> Image.Image:
    pixels = image.load()
    last = image.height - 1
    for y in range(image.height - 1, -1, -1):
        found = False
        for x in range(image.width):
            r, g, b = pixels[x, y]
            if r < threshold or g < threshold or b < threshold:
                found = True
                break
        if found:
            last = min(image.height, y + padding)
            break
    return image.crop((0, 0, image.width, last))


def render_uid(uid: str, out_root: Path, bars_per_line: int, krn_root: Path | None = None) -> None:
    ly_path = ROOT / "898audio" / uid / "output.ly"
    krn_path = (krn_root or (ROOT / "sheetsage_pred_kern_from_ly")) / f"{uid}.krn"
    if not ly_path.exists():
        raise FileNotFoundError(ly_path)
    if not krn_path.exists():
        raise FileNotFoundError(krn_path)

    out_dir = out_root / uid
    out_dir.mkdir(parents=True, exist_ok=True)

    controlled_ly = out_dir / "source_4bars.ly"
    ly_text = add_lilypond_breaks(add_lilypond_layout(ly_path.read_text(encoding="utf-8")), bars_per_line)
    controlled_ly.write_text(ly_text, encoding="utf-8")

    controlled_krn = out_dir / "pred_4bars.krn"
    krn_text, break_count = add_kern_breaks(krn_path.read_text(encoding="utf-8"), bars_per_line)
    controlled_krn.write_text(krn_text, encoding="utf-8")

    source_pdf = render_lilypond(controlled_ly, out_dir)
    _, pred_pdf = render_verovio(controlled_krn, out_dir, encoded_breaks=break_count > 0)

    source_png = out_dir / "source_4bars.png"
    pred_png = out_dir / "pred_4bars.png"
    pdf_first_page_png(source_pdf, source_png)
    pdf_first_page_png(pred_pdf, pred_png)
    side_by_side(source_png, pred_png, out_dir / "compare_page1.png")

    (out_dir / "README.txt").write_text(
        "\n".join(
            [
                f"uid: {uid}",
                f"bars_per_line: {bars_per_line}",
                f"kern_breaks_inserted: {break_count}",
                "source_4bars.pdf/png: LilyPond render of output.ly with controlled line breaks",
                "pred_4bars.verovio.pdf/svg and pred_4bars.png: Verovio render of converted Kern with matching line breaks",
                "compare_page1.png: first-page side-by-side preview",
                "",
            ]
        ),
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("uids", nargs="+", help="SheetSage sample IDs, e.g. -WeglDMYgrY")
    parser.add_argument("--bars-per-line", type=int, default=4)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--krn-dir", type=Path, default=ROOT / "sheetsage_pred_kern_from_ly")
    args = parser.parse_args()

    for uid in args.uids:
        render_uid(uid, args.out_dir, args.bars_per_line, args.krn_dir)
        print(args.out_dir / uid)


if __name__ == "__main__":
    main()
