# 汉化方案

## 概述

CROSS†CHANNEL Steam 版仅提供英文文本，需要实现简体中文汉化。主线译文取上游中文化项目的 CCS 语料，Steam 新增内容由本项目自译。

## 核心技术

### LNG 文件机制

LNG（Language）文件是 AdvHD 引擎的文本替换机制，用于实现多语言支持。

#### 工作原理

1. **一一对应**：每个含文本的 `.ws2` 脚本对应一个同名的 `.lng` 文件
   - `CC0TOU_en.ws2` ↔ `CC0TOU_en.lng`
2. **运行时替换**：引擎播放脚本时，把**按出现顺序数到的第 N 条文本型指令**的文本替换为 lng 的第 N 条（见下文"位置对应"）
3. **存储位置**：lng 文件与 ws2 脚本同在 Rio.arc 中
4. **覆盖完整性（已核对）**：`asset/Rio.arc` 的 363 个 `.ws2` 配 **328 个 `.lng`**，每个 `.lng` 都有对应 ws2；35 个无 lng 的 ws2 **全部是无文本的系统/动画脚本**（`AN_*`、`*_ANIME_ERASE`、`EVRET`、`LAYER_ORDER`、`mainmenu`/`title`/`start` 等，实测 `0x14` 计数均为 0）；每个含文本的 ws2 都有配套 lng
5. **就地插入后宿主 lng 必须整体重建：插入段的对话插进宿主中间，`keep` 之后的全部位置都变了，lng（位置对应）随之整体重建。** **由 `script/apply_text_map.py` 按 `resource/text_map.json` 一次产出**。 验收条件：lng 条数 == 该脚本的 `14` 条数。 注意这 12 个宿主都**没有 `0f` 选项表**，所以「池位置」就等于「`14` 出现序」；若有选项表，lng 条数还要加上选项条目数（见上文「位置对应」）。

#### LNG 文件格式（`tool/lng.py`）

```
[Header]
  uint32  count                 // 条目数
  uint16  length[count]         // 每条的字节长（含结尾 NUL 对 00 00）
[Payload]
  count 条字符串背靠背，无对齐填充
```

- **单条字符串 = UTF-16LE 编码，每字节再 XOR 0x2C**。容器本身**不做 rot6**。
- 终端 `%K`/`%P`/`%N` 等控制标记以普通文本形式随条目携带（如 `终于说出话来。%K%P`）。
- 工具：`tool/lng.py` 提供 `parse_lng` / `encode_lng` / `parse_ccs` / `strip_speaker_wrap`，全量可解析、往返编码一致。

#### 匹配机制：位置对应（对还原管线至关重要）

- lng 中**没有 id 字段**。引擎按播放顺序把第 N 条文本替换为第 N 条目。
- **索引就是指令自带的池序号**：`14` 的 `id` 与 `0f` 条目的 `strid`（同一个计数器，按**文件顺序**编号）—— 「播放序」只是**线性脚本**下的等价说法。因此**分支**不会打乱 lng：两条支线各占自己那几格， 引擎按 id/strid 取值（Steam 原生的 11 个文件内 `06` 选项、以及本项目的 `CCB2017` 选项分支都靠这条）。 反向表述也成立：**增删 `14`/`0f` 条目会让其后所有格整体错位**。
- **严格等式：`lng 条数 == `14` 条数 + Σ(0f 的 count)`**。`14` 与 `0f` 的每个条目**各占一个槽位**（一张 `0f` 表的 `count` 个选项条目各占一槽，`strid` 即槽位序），不是整张表占一槽；占位行（`%N`/`%P`）同样消耗条目。**全量核对已通过** —— `script/final_verification.py` 的 `check_lng_pairing()` 对 328 个配对逐一验证条款等式，无一例外。 （总槽位 **42,857** = Steam 侧 41,946 + 插入 1,095 − 删格 185 + 拆格 1；其中 `CCB2017` 选项分支 的 23 格（提示句 1 + 选项 2 + 清框格 2 + 孤岛 18）**不是 `insert`**，而是直接在该脚本里多出的槽位，见 [call-chain.md](call-chain.md)「选项分支」。）
- **lng 与 ws2 的池位可能整体错开**：早期 lng 按**汉化组 CCS 的行序**抄写，而 CCS 会把一句英文拆成两行中文。 现由 `script/apply_text_map.py` 按 `resource/text_map.json` **一次产出**结构 + lng：同一行的拆分记为 `span`（同一格取该行中文的字符片段，**不新增槽位**）。 池位错位一律由表的 `span` 表达，没有独立的池位对齐步骤。
- **说话人名（`0x15 %LC<Name>`）不经 lng 替换** —— 条目数核对证明 lng 只覆盖 `0x14` 与选项文本。 人名走**另一条通路**：引擎拿 `%LC<英文名>` 去查 `Rio.arc` 里的 `NameTable.txt`（UTF-16LE）。 详见下文「角色名称映射」。
- **对还原管线的影响**：位置对应意味着 ws2 的对话流一旦增删，既有 lng 全部错位。 就地插入后宿主的位置全部改变，配套 lng 必须**整体重建**（见下文实施步骤 5）。

#### 汉化实施步骤

1. ✅ **格式逆向与编码确认**：UTF-16LE 后整体 XOR 0x2C（`tool/lng.py`）
2. ✅ **工具开发**：`parse_lng` / `encode_lng` / `parse_ccs` / `strip_speaker_wrap`
3. ✅ **池位对齐**：328 个配对全部满足 `lng 条数 == 14 条数 + Σ(0f 的 count)`；早期 lng 的漏行 / 错位由 `script/apply_text_map.py` 按表一次产出修正
4. ✅ **宿主 lng 重建**：就地插入后宿主 lng 整体重建 —— 位置对应 ⇒ 其后条目全部错位。 由 `script/apply_text_map.py` 按 `resource/text_map.json` 一次产出，规则见 [wsc_to_ws2_conversion.md](wsc_to_ws2_conversion.md) §3.1
5. ✅ **语义复审**：全量语义复审已收口，正文与译文的唯一准据是 `resource/text_map.json`（最终 42,857 格）

### 翻译来源

本项目使用的译文来自两个来源：

1. **主线剧情**：复用开源的「CROSS†CHANNEL 中文化项目」（MewX 等）的官方译文
   - 质量较高，人工翻译
   - 对照文本为汉化组逐行译文（293 个同名 `.CCS` + `TXT/` 下的纯中文 `.TXT`）：
     - **格式**：293 个 `.CCS` 文件（`CCA0001.CCS`、`CCC0000.CCS` 等，与原版 WSC 脚本同名对应；`TXT/` 子目录另有 293 个同名 `.TXT` 为纯中文译文，**GBK** 编码，内容与 `.CCS` 的 `>1●` 中文行一致）`.CCS` 为 UTF-16LE + CRLF 纯文本，日中逐行对照：
```
>0○0001○最古の記憶は。          ← 0 行：日文原文
>1●0001●最久远的记忆，          ← 1 行：中文译文
```
     - **编号关系（已全语料验证）**：CCS/TXT 的 `NNNN` = **原版 WSC 对话 id + 1**。41,629 句中 41,628 句逐字匹配、顺序完全一致（唯一差异是 CCA0002 一行 staff-roll 的空白），见 [wsc_to_ws2_conversion.md](wsc_to_ws2_conversion.md) §1「全量验证结果」与警示框。
     - **用途**：lng 文本校对信源；转换器产物的配套 lng 可按 `CCS 序号 = 对话 id + 1` 直接从 CCS 的 `>1●` 行逐句生成
2. **Steam 版新增内容**（35 个脚本：7 条角色线与后日谈）：**上游无译文**，由本项目以 **GPT-5.6-sol** 机翻为底稿，已经全量语义复审逐行人工修订；译文落在 `resource/carried_lng/` 与 `resource/text_map.json`。**非人工翻译**，风格与用词可能与主线存在差异。

### 上游授权与署名义务

主线译文来自「CROSS†CHANNEL 中文化（汉化）项目」，按其授权，**本补丁整体以 GPL-2.0 发布**：禁商用、完整署名、开源。落地物：仓库根 [`LICENSE`](../LICENSE)（GPL-2.0 全文）、[`CREDITS.md`](../CREDITS.md)（完整 STAFF + 修改声明）、[`DISCLAIMER.md`](../DISCLAIMER.md)（免费/禁商用/需自备正版）。

持续义务（改动译文或分发方式时逐条对照）：

1. **署名不删**：上游项目名、仓库 URL、官网、出品方「群青学院·群Ｘ会」、完整 STAFF 名单留在 `CREDITS.md`；上游 `.CCS` 文件头部的三条注释（含 `imewx@qq.com`）逐字节保留（293/293 现状已满足）。
2. **标注修改**：`resource/corpus/ccs/` 是上游文件的**修改版**（UTF-8 BOM → UTF-16LE、13 处笔误字），修改清单在 `CREDITS.md`；改语料时必须同步更新该清单。
3. **许可证随物分发**：`LICENSE` + `CREDITS.md` + `DISCLAIMER.md` 必须随 Releases 一起分发（**当前尚未打进安装器与 `payload/`** —— 见 [restoration-targets.md](restoration-targets.md)「剩余工作」）。
4. **不得商用**：补丁不得售卖、付费下载、捆绑收费整合包或赞助变现。
5. **仓库必须保持公开**：转为私有或闭源分发即违反 GPL-2.0。

字体是**另一条授权线**（SIL OFL 1.1，见 [字体处理](#字体处理) 与 `resource/fonts/sourcehan_subset/OFL.txt`），不能拿上游的授权覆盖字体。游戏本体素材（CG/语音/BGM/WSC 语料）著作权属 FlyingShine / MoeNovel，不在任何汉化授权内。

### 翻译策略

1. **数据来源**：主线取上游汉化组 CCS 语料、Steam 新增内容为本项目自译，两者都落在 `resource/text_map.json`（写盘的唯一依据）；lng 由 `script/apply_text_map.py` 按表一次产出，328 个配对池位对齐已全量校验通过
2. **全量语义复审**：已收口，正文与译文的唯一准据是 `resource/text_map.json`（最终 42,857 格）
3. **引用体例：英文 `\d…\d` ⇒ 中文全角 `“…”`**（不保留 `\d`）—— 英文侧 `\d…\d` 包住的片段就是**被引号括住的台词**（旁白不带）；`op:ccs` 的官方中文已自带全角引号，**自译格（`op:text` / `opt`）必须自己落实这条**（只删 `\d` 不补引号 ⇒ 屏幕上就是一句没引号的台词）。全表现状：zh 里含 `\d` 的条目 **0** 条；引号配对不完整的格见 [restoration-targets.md](restoration-targets.md)「开放问题」。
4. **增量更新**：可根据用户反馈逐步改进翻译

### 上游笔误勘误（`resource/corpus/ccs/` 副本，长期语料）

上游译组（MewX 中文化项目）CCS 语料的笔误字，统一替换为简体/惯用写法：揺→摇、抜→拔、拋→抛、強→强、恥→耻、時→时、訳→译、謝→谢、離→离、額→额、髄→髓、黒→黑、**牳→姆**（CCB2101 拟声 13 处）。
日文人名专用字（榊/梶/嶋/萩等）/拟声词/拟音语（呣/唦/唵/嘠/欸/屄/屌）等不作笔误，保留原样。

落法（**长期维护**，不**就地** pipeline hook、也**不** inline 拆段）：

1. **语料副本自包含**：把上游 MewX 项目的 **293 个 `.CCS`** 复制进 `resource/corpus/ccs/` —— pipeline 的 `CCS_DIR` **指向 resource 副本**，不再读外部 cross-channel 项目目录；
2. **勘误写进副本**：**只**对每行 **`>1` 中文列**（日文列 `>0` 不动）做这 13 字替换，**替换后的文本**是长期维护的实际语料内容；**以上游 CCS 文件**作为源，仅作语义参考；
3. **text_map 的 schema 不变**：items 全部为 `op:ccs` / `op:insert` 等引用结构（**不**拆段 inline，**不**新增字段），引用行 `row` 直接落在 **resource 副本**里读取**替换后**的中文；
4. **流水线重跑同效**，最终产物与模拟重跑 0 缺字（13 项笔误字**归零**）；
5. **语料副本必须与上游逐字节 diff 过**：建副本时曾有 **3 条 `>1` 中文列被截断成裸 `>1`**（`CCA0020` 行 181、`CCA0022`/`CCB0019` 行 122）——「缺中文列」在格数/覆盖类闸上仍是绿的，但产物会在这 3 格显示**空白**，且 `verify_text_map_structure` 的 span 可定位检查会拒绝写盘。发现与修复都以「语料副本 ↔ 上游 CCS」逐行 diff 为准（已按上游原文回填，其余行零差异）。

维护入口：`resource/corpus/ccs/`（勘误即改写副本）；MewX 的原始 `cross-channel_chinese-localization_project` 保留在上层目录仅供**追溯**，pipeline **不**读它。

### 质量状态：全量语义复审已收口

译文数据中经本项目独立复核确认的 6 条语义错配：

| 位置 | ws2 英文 | lng 中文 | 判定 |
|------|---------|---------|------|
| `CCA0025C_en.ws2` #16 | `That's because...I thought you looked lonely by\nyourself...` | `“……啊……啊啊啊……”` | 语义无关 |
| `CCA0025C_en.ws2` #37 | `I changed my mind and gave everything up.` | `呀，唔呜……痛、痛……要掉、要掉了！` | 语义无关 |
| `CCB2013_en.ws2` #60 | `Wait, maybe it was because I tried to visualize it...` | `我想要尽情地做爱！` | 语义无关 |
| `CCB2101_en.ws2` #21 | `Like a cactus.` | `在冬子的舌技够不着的那个地方，括约肌紧紧地收缩了。` | 语义无关 |
| `CCD0022A_en.ws2` #93 | `Had they noticed it?` | `其实，是我命令曜子需如实禀明高潮的次数。` | 语义无关 |
| `CCD5001A_en.ws2` [engine-mechanics.md](engine-mechanics.md)「0x33 硬载入」48 | `She stood there.` | `我也是，她也是。` | 语义无关 |

这 5 个脚本正是就地插入时重建过 lng 的宿主，**6 条错配已随之修复**。**要求**：

- 低相似度分数只是**复审优先级的信号，不等于错译**；反过来，等句数与高相似度也**不能**批准映射。 语义对位必须回到可靠锚点：`CCS 序号 ↔ 对话 id` 的位置对应，以及 [wsc_to_ws2_conversion.md](wsc_to_ws2_conversion.md) 的**全区间偏移扫描 + 全量比对**方法。
- 池位对齐（条数与连续性）已全量通过；全量语义复审已收口，正文与译文的唯一准据是 `resource/text_map.json`（最终 42,857 格）。

### 匹配逻辑总览

**目标**：让屏幕上每一格显示**原版那一句的官方中文**；只有原版确实没有的格才新译。

#### 基准与不变量

- **位置对应**：引擎按播放序替换 —— lng 第 N 条 ↔ 脚本里第 N 个**占位**（`14` 与 `0f` 的**每个条目**都占位）。 严格等式：`lng 条数 == 14 条数 + Σ(0f 条目数)`。
- **不改跳转、不加 Steam 没有的演出**；**删格只在下列「方针」判据成立时发生**。
- **原版数据是权威信源**：源 WSC（日文正文）+ 民汉 CCS（官方中文）。 ⚠️ **`CCS 行号 == 源 WSC 的对话序 + 1`**（全库 41,629 条 100% 吻合），**不是 `id + 1`** —— `id` 在部分脚本里有跳号（`CCB2007` 走 0..110 却只有 109 条对话）。

#### 五条判据，由强到弱

| # | 判据 | 性质 | 产出 |
|--:|---|---|---|
| 1 | **硬下标**：Steam 格的正文就是原版日文、且在本脚本 CCS 内**唯一命中** | 定义性 | 直接取该 CCS 行 |
| 2 | **语音锚点**：格上挂了配音 ⇒ 用**时长指纹**（末页 granule ÷ 采样率，与编码无关）认出原版录音 ⇒ 原版 WSC 里该录音**紧随**的那条对话 ⇒ CCS 行 | 机械（客观可验证） | 相邻两锚之间「槽位数 n ↔ 行数 m」，`n == m` 即机械确定（实测 91.6%） |
| 3 | **区段判定**：两侧硬下标之间，按「每行用且仅用一次、**顺序不变**」逐格判 | 语义（单独判） | `n ≠ m` 的区间交判定 |
| 4 | **选项配对**：`TXT/*.TXT` 的非选项行与 CCS 中文列**逐行一一对应**；选项块按「末项是否导航项」区分同级分页与分级菜单 | 机械 | 选项译文 |
| 5 | **新译**：以上都判为「原版没有」的格 | 语义 | 必须新译（不可回落到现成中文） |

#### 区间块（`op=ccs`）的行号对齐：必须逐格，不许「顺移吸收」

`op=ccs` 的区间条目只能表达**均匀偏移**：`row = row0 + (k - k0)`（见 `tool/textplan.py` 的 `expand_script`）。
因此**一旦 Steam 在某个位置整行删掉（或整行新增）而源 CCS 仍保留那一行，区间块就会从那里起整体错开一格**。

后果是**两重的**（实测 `CCA0002_EN`）：

1. 该段屏幕上的文本永远**落后演出/语音一行**（立绘、背景、`2e` 都跟着旧文本走）；
2. `script/apply_text_map.py` 的「正文取自原版、原版该行无配音 ⇒ 删掉本格 `2e`」按**前一行的配音属性**判定 ⇒ 该句录音被删（听着「没有语音」）、相邻那句的录音留下（听着「播的是下一句」）。**计数类闸全部查不出**（行数守恒、一行只消耗一次、`lng` 条数对齐都成立）—— 错位不动任何计数。**判据**（`script/audit/audit_row_alignment.py`，已进流水线「写盘之后」）：Steam 每句前的 `15 %LC<名>` 与源 CCS 每行的 `[話者]` 是**跨语言可比**的符号（经 `resource/speaker_map.json` 的 `ja ↔ en` 对齐）；错位一格的区间里对话格会**成片**对不上 ⇒ **同一脚本内 ≥2 个相邻证据（槽位间隔 ≤3）即判错位**。
单个对不上的格（Steam 把旁白改写成台词、`少女`→`Girl` 之类）不算证据。**处置规范**（照 Steam 的真实结构写表，不要用顺移吸收）：

- Steam **整行删掉**而原版有 ⇒ 用 `insert`（`at_k` + `src_rows`）把那行作为**额外一格**还原，并把其后区间的 `row0` 顺移 +1（口径见「内容忠实性原则」：还原而不是删掉）；
- Steam **把一行拆成两格** ⇒ `split`（`at` 切点）+ 用 `drop` 掉相邻的 Steam 格，让两片正好占住 Steam 的两格；
- Steam **多出空标记格**（`%N`）⇒ `ctrl`，不要拿来顶替正文。

已定案件：`CCA0002_EN` —— Steam 删掉了原版 `CCS#129`（`%FF%LC` 全屏奥義字 `桐原流奥義積極直撃`），旧表用 `[0,192] → row0=1` 顺移吸收它，导致 `k=128..193`（66 格）落后一行、`TOU_0007…TOU_0024` 共 **16 条**被误删。
现表：`[0,127] → 1` + `insert@127（row 129）` + `[128,191] → 130` + `split k=192（row 194）` + `drop k=193`。

#### 定位「原处」（某句出处存疑时）

某格正文**出处存疑**（不在任何 CCS 行里、又判不出是改写还是新增）时，用**它两侧"挂原句"的格**定出原处：

> 左邻格承接的原版行号 → 右邻格承接的原版行号，**这个区间就是本段的「原处」**。

区间内的原版各行就是判据（Steam 这一句是在改写其中哪一行、还是另有新写）。**不要拿整库搜关键词** —— 同一段落在跨脚本/姊妹场景里常有重复写法，搜出来的不是本段的那一行。已用它定案过：`CCA0015_EN` 槽139 的「我回头一看…」与 `CCB1004_EN` 槽19 的同一句，原处都是「擦眼镜→看见内裤→睡迷糊→大腿」那一拍（原版行 128–136 / 12–17）。

#### 每格的动作（`text_map.json` 里 `action` 的取值）

| 动作 | 含义 | 中文来源 |
|---|---|---|
| `keep` | 取原版某一行（`rows` 给出） | 该 CCS 行的官方中文 |
| `split` | 与邻格共用一行，按**英文分句点**切开 | 该 CCS 行的**片段** |
| `opt` | 选项 | 官方 TXT 的选项译文 |
| `translate` | 原版没有 | **新译**（或取自既有译文，见下） |

#### 判据分层（阈值兜底一律清除）

| 层 | 判据 | 例 |
|---|---|---|
| **定义性** | 逻辑上不可能 | 行号越界、拼接后与原行不符、行序回退、组内无锚定格 |
| **机械性** | 客观可验证 | 时长指纹精确相等、逐字符相等、行序不减 |
| **语义性** | **一律交 subagent 单独判** | 切分点、新增/改写、孤儿行归属、锚点同一性、菜单结构 |

#### 范围

原版覆盖**整条主线**（共同线 + 循环/分岐章节 + **全部 6 条个人线** + 终章）——**293 个脚本 / 41,924 格**；Steam 追加的是**角色后日谈与追加剧本**（35 个脚本 / 13,388 格），边界见 `resource/original_scope.json`。
范围内的文本由本项目匹配；范围外的沿用既有译文。

#### 落地形式

判定结果固定为 **`resource/text_map.json`**（每脚本一份，以 Steam 槽位序为准）——它是写盘的**唯一依据**，见该文件头的说明。

#### 方针

1. **只针对 Steam 与原版共有的脚本**（293 个）。Steam 新增脚本（35 个：7 条角色线 + 后日谈）**完全保留**，不做结构改动。
2. **最终效果 = 并集，交集用原版覆盖**：
   - 原版有、Steam 删了 → **还原**；
   - Steam 新增、原版没有 → **只要与所匹配的原版上下文很好地吻合，就采用**（保留 + 就地翻译）。判法：

     - **符合语境 ⇒ 采用**：读下来连贯、不矛盾、不重复、能接上原版前后文。**成段的「加演」——在原版场景里展开的演出扩展，只要读得通，就采用**；**场景节奏与原版不同（更长、多几拍）不构成删除理由**。
     - **「插话」⇒ 删**：把内容塞进一个**原本连贯的语义单元**（排比、问答对、同一句话的延续）**中间**，使该单元断裂 —— 即便单看读得通，也**破坏了语义连贯性**，不算符合语境。
     - **仍然一律删除的两类**（即使读得通）：① **对"略过/删减部分"的交代**（Steam 给自己删掉的内容打的圆场）；② **对 H 内容的改写**。 ⚠️ 排除项②**只限于"改写"**（把既有内容替换掉）；**在原版之上"加写"新演出不算改写** —— 加写按上面的判据走（读得通即采用，**H 加戏也一样**）。
     - **定序与定内容一律以原版为准，包括定序依据**：Steam 那一段的**英文序列**可能与**原版行序列整体错开**（"挪位"），**英文不得作为定序或对位的依据**。
   - 两边都有 → **用原版的文本**；
   - **不因"看起来多余"而删格** —— 删格只在上面那两类排除（交代／H **改写**）或「插话」成立时发生。
3. **语音与台词语义完全对应**。
4. **语音被切分 ⇒ 台词也切分**，切分点取**英文台词的分句边界**。
5. **引用同一语音的文本，台词必须一致**（主要适用于跨姊妹场景）。

#### Steam 追加剧本的对照资料

汉化组（群青学院·群Ｘ会）另有两份追加剧本，已核对与产物的对应关系 —— **它们是同一内容的另一种译法，不是缺失文本**。原件是 **PDF**（`../CROSS_CHANNEL_Original/追加剧本（简繁双版本）/`），留档时按句末标点重切为**一句一行**。**译者署名逐字保留**：每份转录的文件头写明「翻译／牙刷　＠群青学院·群Ｘ会（http://crosschannel.cn/）」及原作版权声明，`index.json` 的 `attribution` 另记繁体版的繁化者 Tam。只剥掉了与正文无关的重复阅读警告：

| 剧本 | 规模 | 对应产物 | 结论 |
|---|---|---|---|
| 追加剧本２《朋友塔》 | 1,150 行正文 + 5 行文件头署名（21 节：星期一 1-1 … 5-∞） | `CC_30A`（937 槽） | 逐句吻合（5-gram 投票 985 票，无第二候选） |
| 追加剧本１ | 167 行正文 + 5 行文件头署名（天台酒宴／桃园结义／桃源乡；源 PDF 无小节标记，故无节标题行） | **无对应** | 特征词（大吟醸／优美子／绫香／桃园乡）在全部 328 个 lng 与 363 个 ws2 英文里 0 命中；5-gram 投票最高仅 22 票、无场景胜出 ⇒ Steam 未收录该剧本 |

- `CC_30A` 的汉化 lng 采纳汉化组的文本，没有使用 AI 重译；其非中文只有 **34 格电波语**。
- **逐格匹配已完成**（一次性脚本，产出后已删除；源 PDF 名与 sha256 记在 `index.json`，可据此复现）：`CC_30A` 937 格 × 剧本 1,150 行的**单调 DP 对齐**（相似度 = 字符 2-gram Dice，阈值 0.34）配上 **223 格（23.8%）**；其中相似度 ≥0.9 的 50 格多为 `††` 与短句、且与本补丁现用文本相同 ⇒ **没有可替换收益**，该资料只作人工比对。明细在 `resource/reference/extra_scenario/CC_30A_EN_alignment.tsv`。
- **留档（无消费者）**：`resource/reference/extra_scenario/` —— `追加剧本1.txt` / `追加剧本2.txt`（一句一行，**文件头保留译者署名与版权声明**，小节标题写成 `# ` 注释行）、`index.json`（源 PDF 名 + sha256、行数、节名、映射结论、对齐统计）、`CC_30A_EN_alignment.tsv`。只供后续参考/分析，不进流水线。
- 电波语的口径两份产物**一致：都保留 ASCII 乱码，不翻译**。写法不同（剧本为纯字母如 `ipbf tayi`；游戏为 `PYF[E...!` / `GLF,SBWR`，带 ``/`\p` 控制符），且游戏侧末尾循环段比剧本多 ⇒ **不能严格 1:1 互换**。
- 外语梗／拟音同样保留（`Rally-Ho！`、`Hex！`、`Quick & Draw。`、`MENG XING。` 等），邻格中文里给出解释（如 `CCA0013#198` 的「夏日惩言」对应 `#197` 的 `Summer Oops。`）—— 这是汉化组的一贯口径，不属漏译。
- 对照资料与原 lng 的**字符级重合率只有 28.4%**（剧本依日文原版、游戏 lng 依 Steam 精简英文），**不能整段替换**；只能用来看「该场景该处汉化组怎么处理」。

覆盖度自查：`script/audit/audit_translation_coverage.py`（只读；按 `latin`／`kana`／`symbol`／`ctrl` 分类列出产物里所有非中文格子）。当前基线：328 个 lng / 56,245 格，`lng 条数 == ws2 槽位数` 328/328，空白格 0，与英文逐字相同 23 格（全为符号/`†`），非中文 = 拉丁 137（本项目 82 / 第三方 55）、假名 4、纯符号 1508、仅控制符 1640。

#### `lng` 覆盖不到的文本指令 `0x8f`（已解决：语言包 DLL 的位置门）

`lng` 的池槽位只覆盖 `0x14`（对话格）与 `0f` 条目；`0x8f`（**语音 + 字幕行**，`<通道>\x00<语音文件>\x00<u8 a><文本>\x00`）**不在其中**，文本在 ws2 里、由引擎在**加载期**用 `MultiByteToWideChar(0x3A4=932, …)` 转宽字符（`sub_4BA880`，码页是调用点立即数）。
全库共 **31 条，全部在 `CC_30A_EN`**（朋友塔 · 美希死亡独白）。**实测（单变量，别再重复）**：

| 写进去的 | 观察 |
|---|---|
| UTF-16LE / UTF-8 / GBK 中文（含语言包 ws2 副本） | 全部乱码（引擎无码页选择分支） |
| cp932 日文 | 正常（说明改法与渲染链路没问题） |
| 文本清空 | backlog 回落成同句 `0x14` 的 lng 中文，但**丢掉朗读行**（已否决） |

**采用的方案**：语言包里的 `AdvHDLang.dll` 换成我们编译的版本（`tool/hook/advhdlang_hook.c`），它做两件事：

1. **位置门（主）**：在脚本操作数解析器 `sub_4CD400` 入口（运行时 RVA `0xCD400`）打 5 字节 `E9`，解析期间记录该条指令的 opcode；只有 `0x8f`/`0x90` 才把码页换成 `CP_UTF8`。⇒ 与内容无关：译文随便改，**不重编 DLL**。
2. **白名单（仅当位置门装不上时）**：输入与构建期自动生成的白名单逐字节相等才转换（兜底）。

两条判据互斥；另有两条保护：非 ASCII 才处理（纯 ASCII 两解等价，直接放行）、非合法 UTF-8 一律原样走 932（避免把路径里的 `†` 之类误当 UTF-8）。**工作流**（都在流水线里，见 `build_patch.py`）：
```
resource/captions_zh.json            译文（`old` = ws2 原文，脚本内唯一；`new` = 中文，台词加“”）
  → script/apply_caption_utf8.py     写进 asset/zh-CN/Rio.arc 的 ws2 副本（只换文本字节）
  → script/build_lang_dll.py         扫语言包字幕生成兜底白名单 → 编译 DLL（资源取自原件）
```

构建期闸（`final_verification.check_caption_utf8()`）：语言包 8f/90 文本必须**全部是合法 UTF-8**，且**根层字幕必须全为 ASCII**（英文模式不加载本 DLL）。

#### 不处理（已明确排除）

- **51 处 Steam 悬空语音引用**：`asset` 与 `backup` 的悬空引用完全相同（同一 7 个脚本、同一 51 个文件名），**我方新增 0 处**，是 Steam 原档自带；且全部落在还原范围之外（`CCE0001` 45 处、`CC_22D` 1 处、`CC2KIR` 1 处、其余 4 脚本各 1 处），玩家侧仅表现为该格无声音。
- **其他已否决的编码通路**：`0x8d`/`0x8e`（文本进 lng 池，但 handler 需要给不了的运行时上下文，实测闪退）、字体码位重映射（要动字体，已否决）。
- **`AN_001S.PNA`（Steam 原生死脚本）**：`asset` 与 `backup` 的 `AN_001s.ws2` **逐字节相同**，其中有 `34 AN_001S.PNA`；但 Steam 出厂三个归档（`Graphic`/`Chip1`/`Chip2`）**都没有这个文件**，且**没有任何脚本调用 `AN_001S`**（全库只有 `AN_001` 被 `CCA0002_EN`/`CC_30A_EN` 用 `0x04` 调用）⇒ **不可达死脚本，悬空引用永不执行**。原版 WSC 语料里也没有 `AN_*`（这批是 Steam 独有）。判定口径同上：asset 与 backup 完全相同 ⇒ 我方新增 0 处。

### 语音与角色名：必须与「出处台词」严格一致

**验收标准**：一格显示的**语音**与**角色名（名字框）**，必须与**该格正文的出处**一致 —— 正文取自哪，音与名就跟哪。

| 该格正文的出处 | 语音 | 名字框 |
|---|---|---|
| **原版直接汉化**（Steam 保留了原版这句） | **Steam 的**（同一句的录音，只是采样率 / 命名不同） | 原版该行的 `[話者]` |
| **Steam 切分**（Steam 把原版一句的录音切成多段、各配一段英文） | **Steam 的切分段**（一段对一段） | 原版该行的 `[話者]` |
| **原版被删减**（Steam 删了这句、连带录音） | **新增原版录音** | 原版该行的 `[話者]` |
| **原版该行本就无配音** | **无语音**（与原版一致） | 原版该行的 `[話者]`（旁白 ⇒ 清空） |
| **自译 / Steam 自有**（`op=text` 等） | Steam 的 | Steam 的 |

**实现**（全在写盘器 `script/apply_text_map.py`，随表逐格推导，不靠人工补表）：

- **名字框**：`expand_script` 按该格源行的 `[話者]` 生成（经 `speaker_map` → `%LC<英文名>`；旁白 ⇒ 清空；复合 / 集体名 ⇒ 用集体名），`rebuild(..., vc=…)` 改写紧邻该格的 `15`；
- **语音**：
  - 「原版该行无配音」⇒ `rebuild(..., del2e=…)` **删掉**该格的 `2e`；
  - 「原版有配音却没挂」⇒ `rebuild(..., plan2e={占位序: 文件名})` **补挂**一条 `2e`（`mk2e`）；
  - **补挂的选段**由 `script/gen/build_voice_plan.py` 生成 `resource/voice_plan.json`：**时长指纹只用来找候选，定案看台词**（候选录音在 Steam 侧绑定的那一格，其显示中文须与本格**逐字相同**）；
  - **要新增的原版录音**：`resource/original_audio.json` 记「原版每一行有没有配音」（WSC 的 `0x23`）；缺的录音从原版归档导入 `asset/Voice.arc`；
- **删格 = 删整格**：`drop` 去掉该格的 `14`，**连同它的设名 `15` 与清框 `15`**（`drop_units()`，带「**不改动任何存活格名字框**」的守卫 —— Steam 里两格之间有时只有一条 `15`，单看位置认不出归属，所以逐条试删、会改名字框的就留下）；该格挂的 `2e` 也**一并删**（否则语音会"漂"到下一格）；
- ⚠️ **切分格一律用 Steam 的切分段**，不许按"整行"处理。

> **两条必须记牢的事实**：① **语音与台词是严格绑定的** —— 两版里录音都紧邻它那一句，所以「录音 ⇒ 那句话」唯一确定；② 时长相同**只能提供候选**（不同录音同长很常见），必须再核台词。

> ⚠️ **已废弃的路子**：「某格缺语音 ⇒ 从 Steam 的池子里挑一段**同长**录音挂上去」。
> 实测该分类 177 条里 **154 条是假象**（那些格在 Steam 原档里**本来就有语音**），而且挑出来的候选**连角色都错**（时长碰撞 ⇒ 挑到别的角色的录音）。
> **正解只有两分**：原文出自原版但 Steam 保留了这句 ⇒ **用 Steam 那句的**；Steam 把原版这句删了 ⇒ **新增原版录音**。
> 不存在"借同长录音"这条路。**已知原生错例（非补丁引入）**：`CCA0019_EN` / `CCB1009_EN`（姊妹对）里「大叔们」那格播的是**上一段「古生代」那句**的声音 —— Steam 把前一句的英文录进了后者的槽位，而后者自己的英文全库不存在。处置为换挂原版日配 `YKI030A0019.OGG`（`voice_plan.json` 登记补挂、`text_map_vc.json` 的 `del2e` 删借用录音）。**切分行的语音归哪一片**：

- **一行切成「台词 + 译注/注释」** ⇒ 语音只属于**台词那一片**（`※…`、`（译注…）` 不是被念的，**不挂**）；
- **一行切成多句台词** ⇒ 语音属于**句首那一片**（`2e` 紧邻句首的 `14`）；
- Steam 若本来就把该行的录音**切成多段**（各配一句英文）⇒ **每段各挂一片**（照 Steam 的切法）。

> 因此判据是「**这一片是不是这句话的起点**」，**不是**「该行有配音 ⇒ 每一片都要有」——后者会把译注片和后续片都挂上，反而造成音文不符。

### 位置表文本的复核：两把机械标尺

1. **锚点逐字符对账**：对齐正确时 `lng[k] 去标记后 == 其锚点 CCS 行的中文`，可判定、不需语义判断。搜索偏移必须 **d=0 优先**、再按 |d| 递增（否则 `……` 这类重复串会先命中假偏移）。
2. **保序覆盖对账**：把 lng 每行回查源 CCS 中文列，贪心保序分配行号，量化**未使用的 CCS 行（内容丢失）／重复使用（玩家可见重复）／次序回跳（乱序）**。

⚠️ **向 Steam 英文对齐是错误方向**（英文是 MoeNovel 的改写，不是权威信源）；目标序列只能是 **CCS 中文列**。
⚠️ **分支字母脚本必须先剔除**（`CCD1001A_EN` 的源覆盖 A/B/C/D 四个分支，逐行对账会产出几千条假「丢失」）。
⚠️ **无源（机翻）脚本是最大盲区**：「是否忠实英文」对机翻几乎恒真，须换判据（**术语/人名一致性可机械核验**）。

## 字体处理

### 最终方案：思源黑体（Source Han Sans SC）整体替换

Steam 原版 Fonts.arc 只有 FOT-Matisse Pro M/B 两个槽位（纯日文明朝体，不含简体汉字字形）。本补丁用思源黑体（Adobe Source Han Sans SC，TrueType 2.005R）整体替换：
- **M 位**（`FOT-MatissePro-M.PTF`） = **思源黑体 Medium**——对话框正文（Txt01）、backlog（LogText01）、整页视读层与存/读档/选项等界面共用这个族名源；
- **B 位**（`FOT-MatissePro-B.PTF`） = **思源黑体 Bold**——对话框人名框（Name01）的族名（输入框 inputLine 与正文同参 Medium）。

源字形来自 `resource/fonts/sourcehan_subset/{SourceHanSansSC-Medium,Bold}.ttf`（fontTools 子集化结果，各 ~4.1 MB），码点清单持久化在 `resource/fonts/sourcehan_subset/codepoints.txt`（**9759 项**，由 `script/gen_font_codepoints.py` 生成）。码点来源（**全部声明性**，不读 asset/ 成品，与流水线双端解耦）：

1. **`resource/text_map*.json`** 的 `zh` / `names` 字段
2. **上游 CCS `*.CCS`（MewX 中文化项目）只取 `>1` 中文列**（text_map 的 `op:ccs`/`row` 指向 CCS 行的**源文本**，pipeline 写盘时**实际读到的内容**）
3. **`resource/carried_lng/*.lng`**（35 个接手 lng，`build_patch.py carry_carried_lng()` 显式带入 Rio.arc）
4. **`resource/speaker_map.json`**（`build_nametable.py` 的唯一来源：名字框实际渲染文本 + voice/PNA 路径名）
5. **语言包 `Script.arc` 的 Lua 字符串常量**（系统 UI 文本；由 `script/build_script_arc.py` 现算，**不落副本**）
6. **结构性兜底**：GB2312 全表 6763 汉字 + ASCII / CJK 标点 / 全角 / 假名（U+3040..30FF）/ 通用标点/符号_blocks（U+2000..28FF）—— 不依赖文本采样的完备性。**不扫**的（明确排除）：CCS 的 `>0` 日文列（**不进渲染层**）、Rio .ws2 内 CP932 字面量（**文件名/路径/label 池**，不是显示文本）。

全量源 TTF **不入库**（~40 MB），放到 `resource/fonts/sourcehan_full/`（缺失时**幂等跳过**——流水线里 `build_fonts_arc.py` 只用**已有子集** `sourcehan_subset/`，无全量源也可运行）；可用环境变量 `SOURCEHAN_FULL_DIR` 指向其他目录。**用 TrueType 而不是 CFF OTF**：引擎文本层走 GDI `CreateFontIndirectW`，`lfCharSet=GB2312_CHARSET`（134）过滤器在 CFF OpenType（`OTTO`）下无法匹配；思源黑体官方简体发行主形为 CFF OTF，因此选用 Adobe 同时发布（同 2.005R 版本号）的 TrueType 版本作为源。
### 引擎加载链（简体显示的关键）

`LegacyGame_utf8.lua` 常量表定义三组字体配置（族名等值为 UTF-8 Lua 字符串）：

| 变量 | 语义 | 本补丁值 |
|---|---|---|
| `g_fonts.name` | 对话框正文（Txt01）与 backlog（LogText01）/整页 add 调用**共用**（同一寄存器源，反汇编确认） | `Source Han Sans SC Medium` |
| `g_fonts2.name` | 菜单族名选择器 `getFontName()` 的返回值：仅当语言补丁标志与第二语言标志同时开启时返回此值，否则返回 `g_fonts.name` | `Source Han Sans SC Medium` |
| `g_fonts3.name` | 对话框人名框（Name01） add 调用的族名 | `Source Han Sans SC Bold` |

`g_fonts.file` / `g_fonts3.file` 分别指向 `Fonts.arc` 的 `FOT-MatissePro-M.PTF` / `FOT-MatissePro-B.PTF`；`g_fonts2.file = None`（菜单选择器直接用族名匹配，不需要再加载一次）。

加载路径：引擎启动 → `CLegacyFontInfo:create` 按 `file` 名从 `Fonts.arc` 取 PTF → 按上节机制解压 → `AddFontMemResourceEx` 注册到进程字体表 → 后续 `add('system','Txt01'/'Name01', family, size, ...)` 以 `lfCharSet=GB2312_CHARSET` 经 GDI 匹配该族名 → 渲染。**族名匹配发生在进程内注册的字体表上，与系统字体表无关：玩家无须额外安装任何字体。**

### 构建流程（脚本）

1. **`script/gen_font_codepoints.py`**（码点清单）：仅当上述**声明性来源**更新时**重跑**；输出 `resource/fonts/sourcehan_subset/codepoints.txt`；
2. **`script/subset_sourcehan.py`**（子集化）：读 codepoints.txt 运行 fontTools 裁剪思源黑体**全量源 TTF**（~40 MB，**不入库**），产出 Medium/Bold 两份子集；目录缺失时**幂等跳过**；
3. **`script/build_fonts_arc.py`**（归档）：按**纯字面量 LZSS**（通过 `tool/ptf.py` 统一语义）**从子集直接打包**，产 `asset/Fonts.arc`；**双端回读 + `arcbuild.verify()` 两道闸**。流水线在 `script/build_patch.py` 里以 **gen_font_codepoints → subset_sourcehan → build_fonts_arc** 顺序编排；Script.arc 由 `script/build_script_arc.py` **自产**（见「Script.arc（Lua 脚本）」）。

字体机制与 backlog 渲染的关系：backlog 层创建函数（`sub_4986A0`）对自家图层**硬编码**开启二次膨胀边绘制（`mov dword ptr [esi+4],1`，位于 `0x498918`/`0x4989DE`）——文字轮廓先被向外膨胀 1px 形成边缘层，再叠加原字形。原版明朝体横向笔画极细，在该 1px 边缘叠加下产生肉眼可见重影；思源黑体笔画粗度足以使膨胀边缘与原字体对齐，不再产生可见差异。

### PTF 封装格式（完整机制）

PTF 是引擎 `sub_4591E0` 加载的 LZSS+XOR 复合封装，载入字体后通过 `AddFontMemResourceEx` 注册到进程字体表：
- 存档头 4 字节 = 解压后大小（LE u32）；
- 后接 LZSS 字节流：flag 字节按 **bit0 先出** 消费 8 位；bit=1 → 1 字节 literal；bit=0 → 2 字节 token（距离源 = `(b1>>4) + 16*b0`，12-bit 环形窗 0x1000；长度 = `(b1 & 0xF) + 2`）；
- **环形窗存的是 XOR 后的字节**，写指针从 1 起（对应 `0x4593CD: mov esi,1`）；
- 解压输出逐字节与 `0x2C` 异或得到标准 OpenType/TrueType 文件。

本仓库打包器（`tool/ptf.py`）只生成 **纯字面量 LZSS**（flag=0xFF、每 8 字节前 1 flag），不做 match token：格式任意合法、与解压端语义严格一致、膨胀率固定 ~12.5%。字体文件熵高，LZSS 压缩对它无实际收益（原版 M 位 15.6 MiB 明文打出 17.6 MiB 的 PTF，同样膨胀），原版打包器也只是通用压缩包装器，因此本项目数据与机制**不依赖原版 match-token 语义的存在性**。

## 系统界面汉化

### Script.arc（Lua 脚本）—— **自产**

Steam 原版**本身就有** `Script.arc`（`backup/Script.arc`，14 个成员：13 个 Lua 5.3 字节码 +
`LegacyGame.inc`），但它是**日文配置**。本补丁不改结构、不做汉化重写，只在自己这一侧**替换常量**：

| 成员 | 改动 | 语义 |
|---|---|---|
| `ui_language.lua` | 语言包开关的两处 `false` → `true`（`getLangPatchFlag()` 的 `LOADBOOL` B 字段 + `setInitLang()` 的布尔常量） | `getFontName()` 据此选 `g_fonts2` 槽；引擎据此启用语言包 |
| `LegacyGame_utf8.lua` | `g_fonts{,2,3}.name` → 思源族名；`CharSet` → `GB2312_CHARSET` | 字体槽。`.file` 不动 —— 它是 `Fonts.arc` 的**成员名**，仍为 `FOT-MatissePro-M/B.PTF` |

**实现**：`script/build_script_arc.py` 用 `tool/luac53.py` 的 `load()` / `dump()` 解析并**重序列化**
字节码，只改常量表里的值 —— 指令、行号、upvalue、调试信息全部原样保留。`tool/luac53.dump()`
的往返正确性有闸：`backup/Script.arc` 的 **13 个 Lua 成员逐个 dump→load 后与原文逐字节相同**。

**语言包只发差异成员**（2 个）：官方 IMHHW 的 `zh-CN/Script.arc` 只有 1 个成员（302 字节）即生效
⇒ 「按成员覆盖」成立。核对差异：`python script/build_script_arc.py --diff`。

#### 原版成员列表（14 个）

| 文件名 | 用途 | 汉化相关性 |
|--------|------|-----------|
| `menu_config.lua` | 设置菜单 | ✅ 包含界面文本 |
| `menu_gallery.lua` | 画廊菜单 | ✅ 包含界面文本 |
| `menu_base.lua` | 菜单基础框架 | ✅ 包含界面文本 |
| `ui_language.lua` | 语言设置 | ✅ 多语言支持 |
| `ui_button.lua` / `ui_GaugeBar.lua` / `ui_scrollbar.lua` | UI 组件 | 可能包含文本 |
| `GameInfo.lua` / `VersionInfo.lua` | 游戏信息 | 可能包含文本 |
| `LegacyGame.lua` / `LegacyGame_utf8.lua` | 游戏主逻辑 | 可能包含文本 |
| `ArcFileName.lua` / `VariableSize.lua` / `LegacyGame.inc` | 配置文件 | 不包含文本 |

#### 不做的事

- **不改 `menu_config` / `menu_gallery` 等 12 个成员**：它们的界面文字由 `SysGraphic.arc` 的图层汉化承担（见下节），改 Lua 既无必要也会与 Steam 原版版本脱节。
- **不整包采用任何上游 `Script.arc`**：构建只读 `backup/`（Steam 原版）。

### SysGraphic.arc（系统界面图片）—— 同名图层替换

系统界面文案烙在 PNA 图层里，引擎按**记录下标**取图层显示（见 [engine-mechanics.md](engine-mechanics.md)「PNA 二进制布局」）——把汉化图换进对应图层即完成 UI 汉化，**不需要动 Lua、不需要改脚本引用**。* **素材**：`resource/SysGraphic/<pna 名>/L<图层下标>.png`（子目录名 = 归档内的 pna 成员；文件名 = 图层记录下标。由项目负责人制作并导入）；* **落盘**：`script/apply_sysgraphic.py`（流水线**写盘的最后一步**）——解析 `asset/SysGraphic.arc` 里的同名 pna，逐图层换入替换图后重序列化写回；* **尺寸**：允许与原图层不同（中文常比英文宽）——记录表的宽高与数据块大小随新图更新，图层 x/y（左上角锚点）与画布尺寸一律不动。实测 `sys_config_P1` 的 153 张替换图里 75 张变了尺寸，全部仍落在 1280×720 画布内；* **限制**：`SYS_GalleryBrowser.pna` / `Sys_Msw.pna` 是「记录表未覆盖全文件」的签名扫描件（数据区尾部有机制未查明的字节），**不支持写回** —— 若将来要汉化它们，需先做引擎侧调查；* **写回规则**（记录表 w/h == IHDR 不变量、数据块布局、往返回归）见 [pna-resources.md](pna-resources.md)「PNA 图层替换」；* **验收**：`final_verification.check_sysgraphic()` 逐张对账（替换图 == 产物图层、未替换图层与 Steam 原档逐字节相同）。* **素材内容靠眼睛看**：机器只能对账像素，判不了「字写了什么」。已发生的两类只能人工抓的缺陷 —— ① 两张说明文字装反（`sys_config_P2#002`/`#006`）；② **标签右侧被裁掉半个字**（`sys_config_P2#080`、`#092`、`#106`、`#116` 四张只剩「全」，而原文是「全部」）。逐张扫一遍的工具：`python script/audit/sysgraphic_contact_sheet.py`（只读，产接触表到 `tmp/ui_sheets/`，带 `L<下标>` 标注；需装有 Pillow 的环境）。**成员名集合**：本项目以 `backup/` 的 Steam 原版为基线，只按图层换入**自制**汉化素材 —— 归档成员集合（30 个）、pna 记录数、图层坐标一律保持 Steam 原样，**不整包替换**该归档。**被判切修复的图层**：`sys_config_P2` 的 `L80`/`L92`/`L106`/`L116`（两色两态各一对）原图只有 `勾+全`、宽 40，右侧末尾还有半列像素 —— 即「部」被裁掉。修复只重绘文字区（x < 21 的复选框原像素不动）：思源黑体 Medium **17.25px**、8× 超采样后 LANCZOS 下采样（字号由原「全」的墨迹 17×17 反推），文字色沿用各图原色（蓝 `#5B91DC` / 灰 `#666666`）+ alpha 蒙版，图宽 40 → 56，图层 x/y 不变。

## 语言包（`zh-CN/`）：中文文本与汉化 UI 的载体

AdvHD ≥1.9 的原生机制：游戏目录下以 locale 命名的文件夹（`zh-CN/`）内放归档与 `AdvHDLang.dll`，即被识别为语言包；引擎**按成员**优先读包内版本、其余回落根目录。
本补丁因此把产物切成两层（见 [technical-solutions.md](technical-solutions.md)「发布形态」）：

| 层 | 放什么 | 不放什么 |
|---|---|---|
| 根目录 `asset/` | 与语言无关：ws2（含还原插入）、还原 CG、补入语音 | `.lng`、`NameTable.txt`、汉化 UI/字体/整屏图 |
| 语言包 `asset/zh-CN/` | `.lng`（328）、`NameTable.txt`、汉化 `SysGraphic`/`Graphic`、思源字体、中文 Lua `Script.arc` | 与语言无关的资产 |

**所选语言存在注册表**：`HKCU\Software\WillPlus\AdvHD\LanguageSettings`，值名 = **游戏目录整路径**（经系统 ANSI 代码页转换：`†` 在 GBK 系统上变 `?`，故本机值名是 `CROSS?CHANNEL Steam Edition`），值 = 语言包目录名（`zh-CN`）或**空串**（英文）。注册表的三种状态行为不同（值**不存在**时引擎会在"恰好一个语言包目录"的情况下无视语言环境直接启用它）—— 机制见 [engine-mechanics.md](engine-mechanics.md)「语言包」。* **默认语言由安装器按玩家环境判定**：Steam 客户端语言 / Windows 界面语言任一为中文 ⇒ 写 `zh-CN`，否则**显式写空串**（挡住上面那条自动启用）；已有非空值则保留玩家选择，`--lang=zh-CN|en` 可强制覆盖。判定与映射见 `tool/language_detect.py`、[technical-solutions.md](technical-solutions.md)「默认语言」。**仅 Windows**：注册表是 Windows 专有机制，非 Windows 平台安装器会跳过这一步（玩家在游戏设置界面自己选）。* 旧引擎的 `HKCU\Software\MoeNovel\<游戏>` 下的 `altLanguage` / `altLanguageSet` 与本作**无关**：这两个串在脱壳 exe 与全部游戏文件里都不存在（新旧两版都查过），本作语言只认上面那条共享键。

### 启动设置界面的汉化（`AdvHDLang.dll` 的 2052 串表）

引擎启动先弹设置对话框，其**全部文字**（含标题、按钮、选项）都是 `LoadStringW(<语言包DLL>, id)`，ID 范围 `101`–`155` + `201`（机制见 [engine-mechanics.md](engine-mechanics.md)「启动设置对话框」）。因此：

| 项 | 做法 |
|---|---|
| 译文来源 | `resource/AdvHDLang_zh.json`（56 条，**唯一来源**）；以官中 IMHHW 译文为基础、按本作英文原意校正 |
| 写盘 | `script/build_lang_dll.py` 用 `windres` 把 2052 串表与码页 hook 一起链接成 `asset/zh-CN/AdvHDLang.dll` |
| 只发 2052 | 多带 1033/1041 会在日文/英文系统上抢先在 `LoadStringW` 回退序里生效（官中同样只发 2052） |
| 排版约定 | `108`–`114` 的首/尾空格（引擎拼数字用）、`\n` 换行、`152` 必须是 `English`（“不装语言包”那一项的显示名）都不改 |
| 不补译 `115`–`117` | 本作英文与日文都只留 `-`（该版本剔除了这三项标签），补译等于自添演出 |
| 换语言要重启 | 引擎在 `CBN_SELCHANGE` 里只弹「需重启」确认框并 `ShellExecuteW` 重启自己，**不实时重绘** |
| 字体 | 对话框模板写死 `MS Shell Dlg` 8pt，中文靠 GDI 字体链接渲染，**无需**换字体 |


### 语言包字体自洽：名字 / 成员名 / 字符集三者对齐

引擎选字体 = Lua `LegacyGame_utf8.lua` 的 `g_fonts{,2,3}.name`（**GDI 族名**）+ `.file`（`Fonts.arc` 成员名）+ `.CharSet`；`getFontName()` 的规则是：
```lua
if getLangPatchFlag() and getAltLanguage() then return g_fonts2.name else return g_fonts.name end
```

⇒ **`g_fonts2` 就是语言包字体槽**。官方 IMHHW 的做法可作范例（`zh-CN/` 实测）：

| | 原版（本作 Steam 英文） | IMHHW（官方中文） | 本补丁 |
|---|---|---|---|
| `g_fonts` | `FOT-マティス Pro M` / `FOT-MatissePro-M.PTF` / `SHIFTJIS_CHARSET` | （日文字体） | `Source Han Sans SC Medium` / `FOT-MatissePro-M.PTF` / `GB2312_CHARSET` |
| `g_fonts2` | `Tahoma`，`file=nil`，`SHIFTJIS_CHARSET` | `Noto Sans CJK SC` / `NotoSansCJKsc-Regular.PTF` / `GB2312_CHARSET` | `Source Han Sans SC Medium`，`file=nil`，`GB2312_CHARSET` |

规则：**语言包字体用独立名字**，且三处一致 ——

* PTF **内部族名**（name 表 id1）= Lua 请求的 `name`（`Source Han Sans SC Medium/Bold`）；* PTF **成员名**沿用原版 `FOT-MatissePro-M/B.PTF`（Lua 的 `file` 字段按此查 `Fonts.arc`）；* `CharSet = GB2312_CHARSET`（引擎把 `GB2312_CHARSET` 作为全局常量暴露给 Lua；`SHIFTJIS_CHARSET` 会让中文按日文字符集匹配）。

禁止把语言包字体伪装成原版族名（`FOT-マティス Pro`）：那会让 `g_fonts2` 指向原版名字、与官方设计相反，且字体名/成员名/字符集三处耦合，任一处变动都会掉进 GDI 兜底字体。子集 name 表若被改写，用 `script/fix_font_names.py`（EDA 环境，fontTools）恢复成思源本名。

验收：`final_verification.check_font_names()` 断言「Lua 引用的每个 `.PTF` 都在语言包 `Fonts.arc` 里」、「每个 PTF 的内部族名等于 Lua 请求名」、「字符集是 `GB2312_CHARSET` 且不残留 `SHIFTJIS_CHARSET`」（纯标准库实现，见 `tool/ttfnames.py`）。

## 图片汉化（`Graphic.arc` 的整屏图）

Steam 版 `Graphic.arc` 里有几张**整屏图**内嵌日文/英文文本（标语、封面、图鉴页），需要换成中文。
汉化组已把**原版**（日文）图汉化，本项目把它们加工到 Steam 的画布尺寸后替换。

### 涉及资源

| 归档成员名 | 内容 | 尺寸（Steam） | 文本 |
|---|---|---|---|
| `efcca0030.png` | 标语图（一句台词） | 1280×720 | 英文 → 中文 |
| `SGCC0003.png` | 封面 | 1280×720 | 日文标题 → 中文 |
| `sgcc0011.png` | 图鉴页 | 1280×720 | 英文说明 → 中文 |

### 为什么不能直接替换

三张汉化图来自仓库外信源（**原版**游戏归档的汉化 CG），与原版 `Chip_E.arc` / `Chip_S.arc` 里的同名图**尺寸一致**（800×600 / 396×493 / 424×391）；而 Steam 版把它们重制过：* 原生所在的 `Graphic.arc` 画布统一 **1280×720**；* `efcca0030`：Steam 版 = 原版**等比放大 1.6 倍**后上下裁 120px（判据：两边文字中心归一化坐标都是 (0.500, 0.499)，字号比 1.64 ≈ 1280/800）；* `SGCC0003` / `sgcc0011`：Steam 版是 **RGBA 透明底**（画布四角 alpha=0），原版图是 **RGB**。

### 加工口径

1. **实际内容的大小与中心位置与 Steam 版一致** —— 按内容的包围盒缩放、平移，使内容与 Steam 版的内容在 1280×720 画布上重合（宽、高分别求缩放，中心对齐）；
2. **原版自带的右下阴影边 → 透明** —— 从四角 flood fill 深色连通区，置 alpha=0。

| 成员名 | 源 | 内容包围盒 → Steam 内容包围盒 | 缩放 | 贴图位置 |
|---|---|---|---|---|
| `efcca0030.png` | 手工排版的中文版 | 全屏文字图，与 Steam 版同位（文字水平中心 639.5 vs 640、顶边 338 vs 338） | 1:1 | (0,0) |
| `SGCC0003.png` | 原版 396×493 ×1.6 | 星空 (7,25–378,468)×1.6 → (380,60–899,677) | (0.8745, 0.8707) | (370,25) |
| `sgcc0011.png` | 原版 424×391 | 橙色底 (7,5–406,371) → (441,195–838,558) | (0.9950, 0.9918) | (434,190) |

### 落地形式

* **待替换图**：`resource/graphic_overrides/`，文件名 = 归档内目标成员名（**大小写敏感**）；* **清单**：同目录 `manifest.json`（key = 归档名，value = 成员名列表；路径不重复登记，替换图就是同目录的同名文件）；* **工序**：`script/apply_graphic_overrides.py`（就地同名替换、不增删成员、幂等、回读校验），已接进 `script/build_patch.py`（写盘开头，素材快照之后）。 因 `Graphic.arc` 不再与 Steam 原档逐字节相同，`script/final_verification.py` 已把它移出 `OPTIONAL`。 安装器与 `generate_payload.py` 本就包含 `Graphic.arc`，无需改动。

### 已知取舍

* **外围**：Steam 版卡片外围是**白色留白**；本项目的图按口径把原版的右下阴影边改成了**透明**，卡片外围没有边框。 若要更贴近 Steam 版观感，可改为「以 Steam 版为底 + 内容替换」。* **边缘残留**：flood fill 只清近纯黑（max<90）的连通区，阴影与内容之间的 1–2px 抗锯齿灰边会保留。* **清晰度**：`SGCC0003` 源图只有 396×493，放大 1.395 倍会变软；所用路径是「原版先 ×1.6、再缩回」，比直接从原版放大更锐利（边缘强度 stddev 65.55 vs 58.13）。

## 角色名称映射

> **唯一来源是 [`resource/speaker_map.json`](../resource/README.md)**。
> 本节两张表**只作历史记录**；判定结果与取值一律以资源表为准（个别条目已被表推翻，见下）。
> 消费方：`tool/speaker.py`（读取层）、`tool/wsc2ws2.py`（`SPEAKER_MAP`/`VOICE_CHANNEL`）、`tool/writer.py`、`script/audit/audit_lng_semantics.py`；`NameTable.txt` 由它经 `script/build_nametable.py` 生成。

- **日文名**取自原版 WSC 的 0x42 说话人字段（游戏自带数据）；
- **中文名**取自汉化组 CCS 的 `>1●` 行 `[...]` 前缀（与 WSC 说话人逐句配对， 33 个名字全量提取，频次与 WSC 侧完全一致）；
- **英文名**取自 Steam ws2 的 `%LC` 字段；
- **语音前缀**取自原版语音文件名前三字母（与随后说话人逐句配对，10,693 条）；
- **通道**取自 Steam `2e` 语音指令的 charXXX（与随后 `%LC` 配对）；
- **立绘 PNA 前缀**取自原版 0x48 立绘名前四字符（与同剧本语音前缀共现验证，全部 10 个主前缀以显著优势收敛）。

完整转换器侧的日文→英文映射**不在文档也不在代码里内联**，而在 `resource/speaker_map.json`（`ja` 列）—— 转换器经 `tool/speaker.py` 读它（`tool/wsc2ws2.py` 的 `SPEAKER_MAP` 就是该表的视图），其中 Matron/Lunch Lady/Hayasugi 等英文名为低置信度推断（表里标 `confidence: low`）。**语音通道的权威规则**（原生语料实证，`char + 语音名前 3 字母`）：

Steam 侧**自己的**语音名（`MIK_0686.OGG` 等）满足 `通道 = char + 前三字母`（`MIK→charMIK` 2818 次、`MIS→charMIS` 2810 次、`KIR→charKIR` 2417 次…… 全语料零反例）。
但**原版**语音名前缀是**日文名首字母**（`MSA`=見里、`FYU`=冬子、`YKI`=友貴、`MMN`=ママン），与 Steam 通道名（`charMIS`/`charTOU`/`charTOM`/`charOBA`）不是同一个字母序列 —— **不能套规则，必须查表**。
转换器侧的实现见 `tool/wsc2ws2.py` 的 `VOICE_CHANNEL`。

> ⚠️ 外部样本给全部还原脚本一律写 `charCN`，而**原生语料里没有这个通道名**。
> 现资产按角色查表（查表点在 `tool/wsc2ws2.py` 的 `voice_channel()`，表源是 `resource/speaker_map.json` 的 `channel` 列），用到的通道全部在原生语料里真实存在。

### 角色名的实现方式：`NameTable.txt`

**结论：角色名走引擎的名字替换表，不改 ws2 字节。**表是 **UTF-16LE**，任意简体字都能写 —— 完全绕开脚本内窄字节的 CP932 限制。**该表由 `resource/speaker_map.json` 生成**（`script/build_nametable.py`，在 `script/build_patch.py` 的写盘阶段跑），不是手工维护的资产 ⇒ 前缀（`%LC`）与中文名都由生成器保证，从零重建不会丢。详见 `resource/README.md`。

**成员位置：统一前置**。`NameTable.txt` 恒位于 `zh-CN/Rio.arc` 成员列表的**最前一位**。
理由：Arc 成员顺序决定文件字节与哈希，而此前两步都用 `append` 新建成员（`apply_caption_utf8` 发 `CC_30A_EN.WS2`、本步发 `NameTable.txt`），谁先跑谁在前 ⇒ 历史产物与现流水线的顺序相反，**语言包层不发 METADATA、安装器核不到**，因此一直没暴露。引擎按成员名查表、不依赖位置（`layers.effective()` 也是按名覆盖），所以前置只把「顺序」从历史巧合变成不变量。
幂等判据必须同时看**内容与位置**：只比内容会把「内容对、但位置不对」当成无需修改。

机制、格式与判定依据见 [engine-mechanics.md](engine-mechanics.md)「名字替换表」与 [engine-mechanics.md](engine-mechanics.md)「名字替换表」。要点：

- 脚本里 `15 %LC<英文名> 00 00` 的 `%LC` 是**引擎命令标记**；引擎拿 `%LC<英文名>` 去查 `Rio.arc` 里的 `NameTable.txt`，命中就替换成表右列。
- **表键必须与脚本标记一致** —— ASF 官方简中即如此（脚本 `%LF` ↔ 表 `%LF`）。
- 外部样本的表 73 行**键是对的**（与脚本 73 个 `%LC` 名字一一对应、零偏差），**但前缀写成了 `%LR`**，与脚本的 `%LC` 对不上，引擎查不到 ⇒ 名字框一直显示英文。 本项目由 `%LC` 前缀写入，天然修正。
- ⚠️ **「键对」不等于「值对」**：该表的中文列与汉化组 CCS、与台词正文有多处矛盾（35 处与另两份表不一致），其中含两个角色撞名（`Matron` 与 `Lunch Lady` 都写成「食堂阿姨」）与两处与台词自相矛盾（`Mimimi` 写成「美美美」而台词是「咪咪咪」；`Akira` 写成「明」而台词是「阿基拉」）。**35 处已逐条判定，11 处改动**（依据见 `resource/speaker_map.json` 的 note）。**为什么不能让 `%LC` 直接写中文**：引擎对**脚本内窄字节**按 **CP932** 解码（见 [engine-mechanics.md](engine-mechanics.md)「文本编码路径」），简体专用字（见/雾/贵/樱/游/纱/师/长/丰/咪…）不在 CP932 里，写不进去。
所以文本汉化必须走宽字符通路：正文/选项走 `.lng`，人名走 `NameTable.txt`。

字体侧无碍：思源黑体子集配 `CharSet = GB2312_CHARSET` 已能渲染简体 ✓

### 映射表的构成（73 行，落地形式为 `Rio.arc` 的 `NameTable.txt`）

> **判定结果以 `resource/speaker_map.json` 为准**，下表只记录来源分类。
> ⚠️ 例子里的错值会被下游原样继承 —— 见 [wsc_to_ws2_conversion.md](wsc_to_ws2_conversion.md) §1 警示框。

除上面两张主表外，还有三批补充，来源各不相同：

| 批次 | 例子 | 依据 |
|---|---|---|
| **机械派生** | `(Taichi)`→（太一）〔保留全角括号〕、`Taichi's Voice`→太一的声音、`Miki/Kiri`→美希／雾、`Dead Misato`→见里的尸体、`Taichi (Delusional)`→太一（妄想） | 由基表按括号/斜杠/后缀组合（**组合名分隔符统一用全角斜杠 `／`**） |
| **从台词中文反推** | `Poko`→波可（"那只狗就改叫波可"）、`Akira`→阿基拉（"谢谢你，阿基拉"）、`Michiru`→美知留、`Fukuhara`→福原、`Tomokichi`→友吉、`Misako`→美佐子、`Usamimi`→兔耳 | 这些角色只在 **Steam 独有剧情**里出现（无源 WSC 可配日文名），但**台词本身点名了中文写法** —— 取同名英文台词对应的 lng 中文 |
| **泛称/非人名** | `Dr. Oldman`→老医生、`Vet`→兽医、`Student`→学生、`Male Student A`→男生A、`Female Students`→女学生们、`Anatomy Model`→人体模型（台词自证）、`Announcement`→广播、`All`→众人、`All together`→众人、`Scream`→惨叫、`Attacker`→袭击者、`Recording`→录音、`Shark`→鲨鱼 | 语义直译 |

`Dr. Oldman` 的语境：台词里他自称**老夫**、被误认成女性、名字是「剖腹产薰」——映射取泛称**老医生**（对应英文 `Dr. Oldman`），不提前剧透真名。**已无「表外名字」**：`Mimi`(78) / `Mimimi`(17) 的台词中文是「咪咪」/「咪咪咪」，已按简体写入。

### 实施步骤

1. ✅ **映射表建立**（三方数据实证，见上文两表）
2. ✅ **一致性检查**：人名以 `resource/speaker_map.json` 为准，已与汉化组 CCS 逐条判定（35 处判定、11 处改动）
3. ✅ **资源名映射**：语音前缀 / 通道 / PNA 前缀三套代码体系已核实，可直接用于资源定位（`tool/wsc2ws2.py` 的 `VOICE_CHANNEL`）
4. ✅ **名字落地**：经 `NameTable.txt` 注入（前缀已修正），**待实机验证显示效果**

## 与脚本转换管线的衔接

就地插入宿主时，汉化需同步处理：

1. **宿主 lng 整体重建**：`0x14` 与选项条目各占一个池槽位，位置对应 ⇒ 插入后其后所有条目全部错位，必须重建（现由 `script/apply_text_map.py` 按表产出）。
2. **文本来源**：转换器逐句保留 WSC 对话 id，按「CCS 序号 = id + 1」从汉化组 `.CCS` 的 `>1●` 行取中文；**尾部控制符照抄源文本**（`%K` / `%K%P` / `%N` / `%P`）。
3. **人名**：ws2 里的 `%LC<英文名>` **保持原样**；中文由 `Rio.arc` 的 `NameTable.txt` 替换。
4. **字体**：管线自建 `Fonts.arc`（思源黑体子集，已含汉字字形）。

## UI 汉化优先级

项目专注于游戏流程，UI 汉化优先级较低：

### 高优先级（必须）

- ✅ 剧情文本汉化（lng 文件）与池位对齐
- ✅ 字体支持（Fonts.arc）
- ✅ 角色名汉化（`NameTable.txt`）

### 中优先级（建议）

- ✅ 全量语义复审：已收口，正文与译文的唯一准据是 `resource/text_map.json`（最终 42,857 格）
- ⏳ 菜单文本润色

### 低优先级（建议）

- ❌ 帮助文档汉化
- ⏳ 系统界面图片汉化，见上文「SysGraphic.arc」

> 验收标准见 [acceptance-criteria.md](acceptance-criteria.md)「汉化」一节，此处不再重复。
