# Hooktheory2kern 后处理规则

源码：`hooktheory_to_kern-main/convert_to_kern.py`（1045 行）
本文档总结将 Hooktheory JSON 事件流转换为 Humdrum **kern** 格式时，**后处理阶段**的所有细节规则——即 `_build_body` / `_apply_beaming` / `duration_to_kern` 三个核心函数所实现的：小节/网格切分、时值分解、连音（tie）标记、束线（beam）标记、和声对齐等。

参考实现位于 `benchmark/SheetSage/hooktheory_to_kern-main.zip`。SheetSage 项目中的 `tools/sheetsage_ly_to_kern.py` 是参考此规则集、针对 SheetSage `output.ly` 输入重新实现的版本。

---

## 1. 总体流程

```
events (JSON) → _build_body → _apply_beaming → to_kern 拼装
```

`_build_body` 产出带 `[ ] _` tie 标记但**无 beam 标记**的 body；`_apply_beaming` 在其上叠加 `L`/`J` beam 标记。两步串行，tie 优先于 beam。

---

## 2. 网格切分（time_points 构造）

`_build_body` L744-749：

```
time_points = sorted(set(
    bar_boundaries +                          # 每小节起点
    [e.beat for e in events] +                # 每个事件起点
    [e.beat + e.duration for e in events]     # 每个事件终点
))
```

- **小节边界**：从 0 起，每 `beats_per_bar` 一个，直到 `num_beats`（L738-742）
- **事件起/终点**：所有 melody/harmony/key_change 事件的起拍和终拍
- 去重 + 排序后，相邻两点形成一个个 **grid slice**（最小切片）
- 过滤掉 `> num_beats` 的点（L749）

→ 结果：每个 slice 内部和声不变、旋律音不变、不跨小节线。一切 tie 都发生在 slice 边界。

---

## 3. 小节线（barline）输出规则

L764-775：

| 条件 | 输出 |
|---|---|
| `start_beat == 0` | `= 1\t= 1`（**带空格**，仅第 1 小节） |
| `start_beat > 0` 且 `start_beat % beats_per_bar ≈ 0` | `={bar_number}\t={bar_number}` |
| 同上且该拍有 key_change | `={bar_number}\|\|\t={bar_number}\|\|`（双竖线） |

- `bar_number = int(start_beat / beats_per_bar) + 1`
- epsilon = `Decimal("0.0005")`

**注意**：第 1 小节用 `= 1`（带空格），其余用 `=N`（不带空格）——这是原版的实际行为。`tools/sheetsage_ly_to_kern.py` 把第 1 小节也写成 `=1`（无空格），与原版有 byte 差异。

---

## 4. 转调（key_change）处理

L758-786：

- 若 slice 起点有 key_change 事件，barline 改为 `=N||`
- 当 `start_beat > epsilon` 时，在 barline 之后、melody 之前，插入两行：
  ```
  {sig_str}\t{sig_str}      # 如 *k[f#c#g#d#a#]
  {key_str}\t{key_str}      # 如 *d#:
  ```
- 第 1 小节（`start_beat == 0`）不重复输出 key 头（已在全局 header 里）

---

## 5. 和声（harmony）对齐规则

L788-793, L817-819：

- 每个 slice 起点查 harmony 事件，取其 token 作为 `harm_token_for_step`
- 若 slice 无 harmony 事件 → `harm_token_for_step = "."`
- **仅在该 slice 的第一个 decomposed 音符上输出和声**（`idx == 0 and not harm_printed`），其余分片输出 `"."`
- grace note 已打印过和声后，后续 grace/分片都输出 `"."`

→ 和声只出现在它起始的那一拍，跨 slice 的延续不重复。

---

## 6. 时值分解 `duration_to_kern`

L75-110：

```python
frac = Fraction(duration_beats).limit_denominator(96)
KERN_VALUES = sorted([...], key=lambda x: -x[0])   # 从大到小
decomposed = []
while remaining > 0 and len(decomposed) < 50:
    for value, kern_str in KERN_VALUES:
        if remaining >= value:
            decomposed.append(kern_str)
            remaining -= value
            break
    else:
        break    # 剩余 < 1/96 无法表示，丢弃
```

### KERN_VALUES 表（21 项，从大到小）

| 分数（以四分音符=1） | kern 串 | 说明 |
|---|---|---|
| 4 | `1` | 全音符 |
| 7/2 | `2..` | 双附点二分 |
| 3 | `2.` | 附点二分 |
| 2 | `2` | 二分 |
| 7/4 | `4..` | 双附点四分 |
| 3/2 | `4.` | 附点四分 |
| 1 | `4` | 四分 |
| 7/8 | `8..` | 双附点八分 |
| 3/4 | `8.` | 附点八分 |
| 2/3 | `6` | 八分三连音 |
| 1/2 | `8` | 八分 |
| 3/8 | `16.` | 附点十六分 |
| 1/3 | `12` | 十六分三连音 |
| 1/4 | `16` | 十六分 |
| 3/16 | `32.` | 附点三十二分 |
| 1/6 | `24` | 三十二分三连音 |
| 1/8 | `32` | 三十二分 |
| 1/12 | `48` | 六十四分三连音 |
| 1/16 | `64` | 六十四分 |
| 1/24 | `96` | 六十四分三连音 |

关键点：
- `limit_denominator(96)`：把任意 Decimal 时值吸附到 1/96 网格（六十四分三连音精度）
- **贪婪分解**：从最大可表示值开始扣，保证用最少的音符表示一个 slice
- `max_notes = 50`：防死循环上限

---

## 7. 连音（tie）标记规则 —— 最核心

L817-840。对每个 grid slice 的每个 decomposed 音符 `idx`，判定两层 tie：

### 7.1 外层 tie（事件 vs slice 边界）

一个旋律事件若跨过 slice 边界，则跨边界的分片必须 tie：

```
note_end = active_mel.beat + active_mel.duration
is_tie_start = |active_mel.beat - start_beat| < eps  AND  note_end > end_beat + eps
is_tie_end   = active_mel.beat < start_beat - eps    AND  |note_end - end_beat| < eps
is_tie_middle= active_mel.beat < start_beat - eps    AND  note_end > end_beat + eps
```

- `is_tie_start`：事件恰好在本 slice 起点开始，且延伸到本 slice 之后 → 开 tie
- `is_tie_end`：事件在本 slice 起点之前开始，且恰在本 slice 终点结束 → 闭 tie
- `is_tie_middle`：事件在本 slice 起点之前开始，且延伸到本 slice 之后 → 中间 tie

### 7.2 内层 tie（slice 内部分片）

`is_internal_tie = len(decomposed_durations) > 1`

当一个 slice 被分解成多个 kern 音符（如 slice 时值 3/4 → `4. + 8`），这些分片之间也要 tie，即使事件本身没跨 slice。

### 7.3 标记决策表

| is_internal_tie | 条件 | idx==0 | idx==last | 中间 |
|---|---|---|---|---|
| True | is_tie_start | `[` | `_` | `_` |
| True | is_tie_middle | `_` | `_` | `_` |
| True | is_tie_end | `_` | `]` | `_` |
| True | 既非 start/middle/end | `[` | `]` | （无标记） |
| False | is_tie_start | `[` | — | — |
| False | is_tie_end | — | `]` | — |
| False | is_tie_middle | — | — | `_` |
| False | 无外层 tie | 无标记 | 无标记 | 无标记 |

**注意 1**：`is_internal_tie` 的 "既非 start/middle/end" 分支（L836）只在 `idx==0` 给 `[`、`idx==last` 给 `]`，**中间分片不加标记**——这是原版的实际行为（看起来像 bug 但忠实复刻）。

**注意 2**：**休止符（rest）也走 tie 逻辑**。当 `active_mel` 为 None 时 `mel_token = dur_str + "r"`，但后续 tie 判定**不排除 r**——所以跨 slice 的长休止会输出 `4.r[` / `2r_` / `8r]`。`tools/sheetsage_ly_to_kern.py` L192 显式跳过休止符 tie（`if "r" in body: return token`），这是与原版的唯一实质行为差异。

---

## 8. 束线（beam）标记规则

`_apply_beaming` L848-913，在 `_build_body` 输出之上叠加。

### 8.1 可束线判定 `_is_beamable_note`（L944-960）

```
if "r" in token: return False          # 休止符不束线
if "q" in token: return False          # grace 不束线
clean = 去掉 [ ] _
for d in ["8","16","32","64","12","24","48"]:
    if clean.startswith(d) and (后续为空或非数字):
        return True
return False
```

→ 仅八分及更短（含三连音）的**真实音符**可束线。

### 8.2 beat 边界判定（L881-891）

```
raw_next_pos = current_beat_position + duration
next_beat_integer    = int(raw_next_pos + eps)
current_beat_integer = int(current_beat_position + eps)
crossed_boundary   = next_beat_integer > current_beat_integer
is_at_boundary     = |raw_next_pos - round(raw_next_pos)| < eps
crosses_or_ends_beat = crossed_boundary OR (is_at_boundary AND duration < 0.99)
```

- `crossed_boundary`：跨过整数拍
- `is_at_boundary`：落在整数拍上
- `crosses_or_ends_beat`：跨拍 **或** 落在拍上（且不是整拍长音符）
- epsilon = `Decimal("0.0001")`
- 魔法数 `0.99`：排除四分及以上长音符触发"落在拍上"

### 8.3 分组与标记 `_finalize_beam_group`（L915-942）

```
current_beat_position 累加；遇 =barline 或非 tab 行 flush
若 is_beamable:
    加入 beam_group
    若 crosses_or_ends_beat: flush
否则:
    flush；原样输出该行
flush 时:
    if len(group)==1: 原样输出
    else:
        首个: {clean}L{tie_mark}
        末个: {clean}J{tie_mark}
        中间: {clean}{tie_mark}
```

- `L` = beam 开头，`J` = beam 结尾
- tie 标记 `[ ] _` 与 beam 标记 `L J` 共存：先剥离 tie 标记，插入 `L`/`J`，再补回 tie 标记
- 例：`8cc#[` → `8cc#L[`（beam 开头 + tie 开头）

### 8.4 beat 位置回绕（L905-908）

```
if is_at_boundary:
    current_beat_position = round(raw_next_pos) % beats_per_bar
else:
    current_beat_position = raw_next_pos % beats_per_bar
```

- 遇 barline（`=` 开头行）重置为 0（L858-864）
- `% beats_per_bar`：跨小节回绕

### 8.5 beat 单位

原版 `beats_per_bar = metadata.meter['beats_per_bar']`（拍号分子），beat 长度隐含为 **1 个四分音符**（Decimal 整数累加）。即对 6/8，原版按 6 个四分拍处理 beaming，**不**按 2 个附点四分拍。

---

## 9. Grace note 处理（L795-803）

- `duration == 0` 的 melody 事件为 grace
- 在该 slice 的 harmony 输出之后、主旋律分片之前输出
- 第一个 grace 用 slice 的和声，后续 grace 用 `"."`
- grace 不参与 tie，不参与 beam（`_is_beamable_note` 排除 `q`）

---

## 10. 全局结构 `to_krn`（L714-730）

```
!!!OTL: {title}
!!!COM: {artist}
!!
**kern\t**cdata           # 双 spine: melody + chord
*clefG2\t*clefG2
{key_sig_str}             # 如 *k[f#c#g#d#a#]
{key_str}                 # 如 *d#:
{meter_str}\t{meter_str}  # 如 *M4/4
<body>
==\t==                    # 双小节线结尾
*-\t*-                    # spine 终止
<bibliography>
```

- 双 spine：`**kern`（旋律）+ `**cdata`（和弦文本）
- header 中 key_sig/key 只出现一次（第 1 小节不重复）

---

## 11. 与 SheetSage `sheetsage_ly_to_kern.py` 的差异对照

| 点 | hooktheory 原版 | sheetsage_ly_to_kern.py |
|---|---|---|
| 输入 | Hooktheory JSON events | SheetSage `output.ly` |
| 算术 | Decimal (prec=8) | Fraction（精确） |
| 第 1 小节 barline | `= 1`（带空格） | `=1`（无空格） |
| key_change / grace | 完整支持 | 不支持（ly 无这些） |
| 休止符 tie | **加** `[ _ ]` | **不加**（L192 显式跳过） |
| 内层 tie 中间分片 | 不加标记（L836 else） | 加 `_`（L218） |
| 双附点 token 解析 | 不支持（只单附点） | 支持（L268-278） |
| beaming beat 单位 | 四分拍（6/8→6 拍） | `bar_len/beats_per_bar`（6/8→1/2 拍） |
| epsilon | 0.0005 / 0.0001 | Fraction(1,1000)≈0.001 |

实测 35 首样本（4/4、无转调、无 grace）：34 首 byte-identical，唯一差异是休止符 tie（lamkNNawoDM）。

---

## 12. 关键源码定位

| 逻辑 | 行号（convert_to_krn.py） |
|---|---|
| `duration_to_kern` 时值分解 | L75-110 |
| `to_krn` 全局拼装 | L714-730 |
| `_build_body` 网格切分 + tie | L733-845 |
| 小节线规则 | L764-775 |
| key_change 规则 | L758-786 |
| harmony 对齐 | L788-819 |
| grace note | L795-803 |
| tie 决策表 | L827-840 |
| `_apply_beaming` 主循环 | L848-913 |
| `_finalize_beam_group` | L915-942 |
| `_is_beamable_note` | L944-960 |
| `_parse_duration_from_token` | L962-992 |
