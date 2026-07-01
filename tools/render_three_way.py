#!/usr/bin/env python3
"""Three-way staff render: ly (lilypond) | a2s reference.krn (verovio) | mine.krn (verovio)."""
import os, sys, subprocess
from pathlib import Path
os.chdir("/mnt/ssd/lian/给claude代码/论文复现/benchmark/SheetSage".replace("claude代码","claudecode"))
sys.path.insert(0, "tools")
from render_four_bar_compare import (
    add_lilypond_layout, add_lilypond_breaks, add_kern_breaks,
    render_lilypond, render_verovio, pdf_first_page_png,
)
from PIL import Image
import numpy as np

from matplotlib import font_manager
for p in ["/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
          "/usr/share/fonts/truetype/arphic/uming.ttc"]:
    try: font_manager.fontManager.addfont(p)
    except: pass
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
plt.rcParams["font.family"] = ["AR PL UMing CN","Noto Sans CJK JP","DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

BARS_PER_LINE = 4

def trim_white(im):
    arr = np.array(im.convert("RGB"))
    mask = (arr.min(axis=2) < 245).any(axis=1)
    if mask.any():
        last = int(np.where(mask)[0][-1]) + 1
        arr = arr[:last]
    mask2 = (arr.min(axis=2) < 245).any(axis=0)
    if mask2.any():
        first, last = int(np.where(mask2)[0][0]), int(np.where(mask2)[0][-1]) + 1
        arr = arr[:, first:last]
    return Image.fromarray(arr)

def render_ly(ly_path, work):
    text = add_lilypond_layout(ly_path.read_text(encoding="utf-8"))
    text = add_lilypond_breaks(text, bars_per_line=BARS_PER_LINE)
    lyf = work / "src.ly"
    lyf.write_text(text, encoding="utf-8")
    pdf = render_lilypond(lyf, work)
    png = work / "ly.png"
    # high-res render
    import subprocess as sp, shutil
    if shutil.which("pdftoppm"):
        sp.run(["pdftoppm","-f","1","-l","1","-singlefile","-png","-r","200",
                str(pdf), str(png.with_suffix(""))], check=True)
    return png

def add_kern_breaks_any(text, bars_per_line):
    """Like add_kern_breaks but also handles barlines without numbers (=  or =\\t=).

    Counts consecutive barlines and inserts a verovio break every N.
    """
    lines = text.splitlines()
    out = []
    bar_count = 0
    for line in lines:
        if line.startswith("="):
            bar_count += 1
            if bar_count > 1 and (bar_count - 1) % bars_per_line == 0:
                out.append("!!LO:LB:g=original")
        out.append(line)
    return "\n".join(out) + "\n"

def render_krn(krn_path, work, label, use_breaks=True):
    work.mkdir(parents=True, exist_ok=True)
    raw = krn_path.read_text(encoding="utf-8")
    text = add_kern_breaks_any(raw, bars_per_line=BARS_PER_LINE) if use_breaks else raw
    tmp = work / f"{label}.krn"
    tmp.write_text(text, encoding="utf-8")
    import verovio, cairosvg
    tk = verovio.toolkit()
    opts = {
        "pageWidth": 2600, "pageHeight": 2970, "adjustPageHeight": 1,
        "scale": 60, "pageMarginLeft": 40, "pageMarginRight": 40,
        "pageMarginTop": 40, "pageMarginBottom": 40,
    }
    if use_breaks:
        opts["breaks"] = "encoded"
    tk.setOptions(opts)
    if not tk.loadData(text):
        raise RuntimeError(f"verovio load failed: {tmp}")
    svg = tk.renderToSVG(1)
    svg_path = work / f"{label}.svg"
    svg_path.write_text(svg, encoding="utf-8")
    png = work / f"{label}.png"
    cairosvg.svg2png(bytestring=svg.encode(), write_to=str(png), output_width=2400,
                     background_color="white")
    return png

A2S_ROOT = Path("/mnt/ssd/lian/musicdiff/a2s-transformer/batch_infer_outputs/final_hooktheory_precomputed_muq")

def main():
    args = sys.argv[1:]
    out_dir = Path("tools/对比输出/three_way_render")
    # allow --out=DIR
    samples = []
    for a in args:
        if a.startswith("--out="):
            out_dir = Path(a[6:])
        else:
            samples.append(a)
    if not samples:
        samples = ["lamkNNawoDM"]
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    for sample in samples:
        work = Path(f"_cmp/3way_{sample}").resolve()
        work.mkdir(parents=True, exist_ok=True)
        ly = Path(f"898audio/{sample}/output.ly").resolve()
        mine = Path(f"_cmp/mine_{sample}.krn").resolve()
        ref  = A2S_ROOT / sample / "reference.krn"
        if not mine.exists():
            subprocess.run(["python3","tools/sheetsage_ly_to_kern.py",str(ly),str(mine)],check=True)

        print(f"[{sample}] rendering ly...")
        ly_png = render_ly(ly, work)
        print(f"[{sample}] rendering a2s reference.krn...")
        ref_png = render_krn(ref, work/"ref", "ref", use_breaks=True)
        print(f"[{sample}] rendering mine.krn...")
        mine_png = render_krn(mine, work/"mine", "mine", use_breaks=True)

        # compose: 3 columns side by side, equal width, high dpi
        TARGET_W = 1600  # each column width in px
        def prep(p):
            im = trim_white(Image.open(p).convert("RGB"))
            w, h = im.size
            new_h = int(h * TARGET_W / w)
            return im.resize((TARGET_W, new_h), Image.LANCZOS)
        imgs = [
            ("① ly 原版\n(SheetSage output.ly, lilypond 渲染)", prep(ly_png)),
            ("② mine.krn\n(你的 sheetsage_ly_to_kern.py 转 ly, verovio 渲染)", prep(mine_png)),
            ("③ a2s reference.krn\n(标注真值, verovio 渲染)", prep(ref_png)),
        ]
        gap = 24
        H = max(im.size[1] for _, im in imgs)
        total_w = TARGET_W * 3 + gap * 2
        canvas = Image.new("RGB", (total_w, H + 60), "white")
        x = 0
        for _, im in imgs:
            canvas.paste(im, (x, 60 + (H - im.size[1]) // 2))
            x += TARGET_W + gap

        fig, ax = plt.subplots(figsize=(total_w / 150, (H + 60) / 150))
        ax.imshow(canvas)
        ax.axis("off")
        x = 0
        for title, im in imgs:
            cx = (x + TARGET_W / 2) / total_w
            ax.text(cx, 0.02, title, transform=ax.transAxes,
                    fontsize=12, fontweight="bold", color="#1565C0", ha="center", va="top")
            x += TARGET_W + gap
        ax.text(0.5, 0.99, f"样本 {sample}  |  {BARS_PER_LINE} 小节/行  |  三栏横向对比",
                transform=ax.transAxes, fontsize=12, ha="center", va="top", color="#424242",
                bbox=dict(boxstyle="round,pad=0.3", fc="#FFF9C4", ec="#FBC02D"))
        out = out_dir / f"three_way_{sample}.png"
        plt.savefig(out, dpi=150, bbox_inches="tight")
        print(f"[{sample}] saved {out}")

if __name__ == "__main__":
    main()
