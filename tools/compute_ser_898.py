#!/usr/bin/env python3
"""Compute SER between sheetsagely2kern898 (pred) and a2s reference.krn (gt).

Uses a2s's own krnParser + compute_ed_metrics for fairness.
"""
import os, sys
sys.path.insert(0, "/mnt/ssd/lian/musicdiff/a2s-transformer")
from my_utils.word_level_tokeniser import krnParser
from my_utils.metrics import compute_ed_metrics

PRED_DIR = "/mnt/ssd/lian/给claudecode/论文复现/benchmark/SheetSage/sheetsagely2kern898"
REF_ROOT = "/mnt/ssd/lian/musicdiff/a2s-transformer/batch_infer_outputs/final_hooktheory_precomputed_muq"

def main():
    pred_names = sorted(f[:-4] for f in os.listdir(PRED_DIR) if f.endswith(".krn"))
    parser = krnParser()
    y_true, y_pred = [], []
    failed = []
    for i, name in enumerate(pred_names):
        pred_path = os.path.join(PRED_DIR, f"{name}.krn")
        ref_path = os.path.join(REF_ROOT, name, "reference.krn")
        if not os.path.exists(ref_path):
            continue
        try:
            pred_tokens = parser.convert_text(open(pred_path, encoding="utf-8").read())
            ref_tokens = parser.convert_text(open(ref_path, encoding="utf-8").read())
            y_pred.append(pred_tokens)
            y_true.append(ref_tokens)
        except Exception as e:
            failed.append((name, str(e)[:120]))
        if (i+1) % 100 == 0:
            print(f"  processed {i+1}/{len(pred_names)}")

    print(f"\ncomputed on {len(y_true)} samples, failed {len(failed)}")
    if failed:
        for n, e in failed[:10]:
            print(f"  FAIL {n}: {e}")
    if not y_true:
        print("no samples"); return
    m = compute_ed_metrics(y_true, y_pred)
    print(f"sym-er (Symbol Error Rate): {m['sym-er']:.4f}%")
    print(f"seq-er (Sequence Error Rate): {m['seq-er']:.4f}%")

if __name__ == "__main__":
    main()
