# sheetsage_kern_evaluate

SheetSage（音频→ly）输出转换为 Humdrum **kern** 格式，并与 hooktheory2kern 原版逻辑对比、与 a2s 标注真值计算 SER。

## 流程

1. **ly→kern 转换**：`tools/sheetsage_ly_to_kern.py` 把 SheetSage 的 `output.ly` 转成 kern
2. **保真度对比**：`tools/ref_convert.py`（hooktheory 原版逻辑复刻）对照，35 首里 34 首 byte-identical
3. **批量转换**：`sheetsagely2kern898/` 含 898 首预测 kern
4. **SER 评估**：`tools/compute_ser_898.py` 用 a2s 的 `compute_ed_metrics` 算 sym-er / seq-er
5. **可视化**：`tools/对比输出/` 三栏乐谱对比图

## 关键结果

- 与 hooktheory2kern 原版：35 首样本 34 首 byte-identical，唯一差异是休止符 tie 标记
- 898 首 vs a2s 标注：**sym-er 47.01%**，seq-er 100%（含转录误差，非纯转换误差）

详见 `实验记录.md` 和 `tools/hooktheory2kern的后处理规则.md`。

## 依赖

- lilypond（或 docker `chrisdonahue/sheetsage`）— ly 渲染
- verovio + cairosvg — kern 渲染
- music21 — kern 解析
- a2s-transformer（`my_utils/metrics.py` + `my_utils/word_level_tokeniser.py`）— SER 计算
