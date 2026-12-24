# 验收标准

> **粒度**：本文件是**总体验收标准**，只列**模块级的必要条件与判定口径**。
> 逐项机械断言在 `script/final_verification.py`（`python script/build_patch.py --check` 一次跑完）与 `script/audit/*`，判据的来路在对应专题文档 —— **细节不在此复制**（复制一份就会随之漂移）。

## 功能验收

### 还原与调用链

- [ ] 12 个就地插入宿主：与源 CCS 对位后**恰好一次、无缺失、无重复、无倒序**，且出口集合 == Steam 原档（`script/audit/audit_inline.py`）
- [ ] `CCB2017_EN` 选项分支 —— 全项目**唯一**的「增加跳转」例外：提示句 + `0f` 两条目 + 两张分支入口清框格 + 孤岛 18 行 ↔ 源 CCS 行 31..48 + 末条 `06` → `k=80`（`final_verification.py` 的 `check_ccb2017_branch()`；形状见 [call-chain.md](call-chain.md)「选项分支」）
- [ ] 所有文件内跳转（`06`、`0f` 条目、`01` 的 `a`/`b`）的落点都是**指令首字节**
- [ ] 跳转目标脚本存在（无悬空引用）；脚本数 == Steam 原档（363 个 `*_en.ws2`，无遗留还原脚本）
- [ ] 宿主「第一句对话之前」的场景开场件（`SCENETITLE*` / `SGCC*` / 鉴赏钩子）仍在
- [ ] **CG 解锁位点「不减」**：逐宿主的 `CG_ACHIEVEMENT` 数量不减、域内 `0b` 集合不减、`CG_PAGE` 的每个条目仍可置位（`script/audit/audit_cg_unlock.py` 第一组；全库口径另见 `audit_inline.py` 的「旗标位点守恒」）
- [ ] **CG 解锁位点「不串号」**：4a 每个解锁对属于 Steam 编号集合；4b 有图名的解锁对等于 Steam **同一张图**的那一对；4c 还原段 `EVCC9XXX` 无一带解锁对（同闸第二组）—— 4b 不可省：只查集合会漏掉「合法值配错帧」
- [ ] **三分区判据**（`splice_restoration.py` 的 `_keep_groups()`）：A 被覆盖区间的 Steam 解锁**提前**到删格前的存活格前缀（合规移动，不随显示走）；B 同名替换仍只搬 Steam 的 A/B；C 原版独有解锁一律抛弃（`EVCC9XXX` 不带解锁）（形状见 [call-chain.md](call-chain.md)「解锁指令的保留」，编号体系见 [file-formats.md](file-formats.md)「CG 解锁的旗标域」）
- [ ] ws2 末尾 8 字节 == `(0x14 条数, 0f 条目数)` —— `MessageFlag.dat` 位图容量的来源，写错会实机崩溃（见 [engine-mechanics.md](engine-mechanics.md)「MessageFlag.dat」）
- [ ] 官方 Steam 脚本定点修补（`resource/script_bugfixes.json`）逐条生效，且全库 363 个脚本 0 处 `LAYER_ORDER` 之外的非法槽名（`final_verification.check_script_bugfixes()`）
- [ ] 视觉批次规范与图层遮挡守卫：相对 Steam 基线新增批外 `34`/`39`/`37`、异常 `64`/`65`/`66`、同批 `34 <slot>` 后对同槽发 `37 <slot>`（立绘同批自毁）、同句前同槽重复 `34`/覆写 `0xc9`（Steam 基线按 `text_map` 的 `drop` 口径同步忽略被删格边界，放行原生 4 处与删格造成的合法相邻）、产物端 `0x39` 帧号越界/孤儿/层数未知与无透明度改动的高槽不透明遮挡低槽均为 0（`final_verification.check_visual_batch_and_occlusion()`、`check_portrait_39_frames()`）
- [ ] 立绘占位符与差量对账：全库 `33/34/35/37/39/46` 槽名全部在 `LAYER_ORDER` 且无 `sqNN`/`sdNN`/`sxN<族>`/`smNN`/`smN<族>` 残留；接缝/插入行对齐只清注入残留槽、不覆写宿主原生槽与 `0xc9` 口型动画，已在屏同族 No-Op、仅补缺失族，并满足不缺人/无注入残留两条不变式（`script_bugfix.verify_rules_on_rio()`、`final_verification.check_script_bugfixes()`）
- [ ] 还原 stage/接缝无同 stage 双背景清屏（`46 BLACK/WHITE + 48 BGCC` 合并为单背景块；`final_verification.check_restored_bg_transitions()`）；`66` 蒙版均为 `Graphic.arc` 中现存真 PNG，且转换器合成回归通过（`verify_ws2_conventions.py`「转场 46 BLACK/WHITE+48」）

### 资源

- [ ] 还原区间引用的 **CG / 背景 / 蒙版 / 立绘 / 语音**在归档里都能解析（缺失即卡死引擎）
- [ ] 根层 `asset/Graphic.arc` 含 4 个恢复的 `EFMSK_03/09/11/21.PNG`，全部 `.PNG` 成员带真 PNG 签名；语言包层 `Graphic.arc` 仍只放 3 张汉化整屏图
- [ ] 补入的还原 CG 一律落在 `EVCC9XXX` 段，任何归档都不含 `CN_` 前缀（引擎只加载 `EVCC` 前缀，见 [pna-resources.md](pna-resources.md)）
- [ ] 语音为 OGG（`.soundlevel` 缺失可接受）

### 汉化

- [ ] 每个含文本的 ws2 都有配套 lng；无 lng 的 ws2 全部是无文本的系统 / 动画脚本（`0x14` 计数为 0）；`lng 条数 == 14 条数 + Σ(0f 的 count)`（`check_lng_pairing()`）
- [ ] 对话格必带尾部控制符（`%K`/`%P`/`%N`）、选项格必不带（`check_tails`）
- [ ] 名字框与「出处台词」的发话人一致：正文取自原版 ⇒ 名字框取该源行 `[話者]`；自译格 ⇒ 保持 Steam 的（判据与逐格机械核法见 [localization.md](localization.md)「语音与角色名」）
- [ ] 实机：正文 / backlog / 存读档 / 选项为思源黑体 Medium、人名框 Bold；无乱码，无需玩家预置系统字体
- [ ] 系统界面：`Script.arc` 的 14 个成员齐备（菜单 / 设置 / 画廊可用）；`SysGraphic.arc` 的替换图层逐字节兑现、未替换图层逐字节原样（`check_sysgraphic()`）

### 两层布局与语言包字体（产物级，`final_verification`）

- [ ] `asset/Rio.arc`（根目录层）**不含** `.lng` / `NameTable.txt` —— 否则英文模式会看到中文；
- [ ] `asset/zh-CN/Rio.arc` **只含**语言成员（`.lng` / `NameTable.txt`）；
- [ ] `asset/zh-CN/{SysGraphic,Fonts,Graphic}.arc` 的成员都与根目录/Steam 原档不同（无冗余）；含 `Script.arc`（只发差异成员，官方语言包先例）；
- [ ] `asset/zh-CN/AdvHDLang.dll` 存在（引擎靠它识别语言包）；
- [ ] 语言包每个 PTF 的**内部族名**（id1）等于 `LegacyGame_utf8.lua` 请求的 `name`，且该 PTF **成员名**出现在 Lua 常量里（名字/成员名配套，否则 GDI 掉兜底字体）；
- [ ] 字体槽字符集是 `GB2312_CHARSET`，不残留 `SHIFTJIS_CHARSET`；
- [ ] 语言包 `AdvHDLang.dll` 的 `.rsrc` **只有一块 2052（简中）串表** + manifest，`LoadStringW` 逐条等于 `resource/AdvHDLang_zh.json`（否则设置界面文字全空 / 日英系统上显示日文英文；`check_lang_dll_strings()`）；串表 ID 集合 == 原件（`resource/AdvHDLang.orig.dll` 的 1033 块）；
- [ ] 中文包 ws2 副本的 `0x8f`/`0x90` 文本**全部是合法 UTF-8**，且**根层字幕全为 ASCII**；
- [ ] 安装器把 `WillPlus\AdvHD\LanguageSettings`（值名 = 游戏目录经 ANSI 转换）写成 `zh-CN` 或**空串**（英文）；判定 = Steam 客户端语言 / Windows 界面语言任一为中文，已有非空值则保留，`--lang=` 可覆盖；**仅 Windows** 执行，非 Windows 平台跳过并提示在游戏内选择；
- [ ] `generate_payload` 回读：`backup + payload` 重放 == `asset`，且 `payload/zh-CN/` 与 `asset/zh-CN/` 逐文件哈希一致。

## 质量标准

- [ ] 全部 Arc 过 `arcbuild.verify()`（无 null padding）
- [ ] **流水线复跑 0 处改动** —— 各步幂等（先把 `asset/Rio.arc` 复位到流水线基线再复跑；报出改动即某步破坏了自己的输入）
- [ ] 归档读写字节稳定（`check_idempotency()`）
- [ ] `payload/` 由**当前** `asset/` 生成，`generate_payload.py` 的回读校验全 `[OK]` —— 成员内容与**成员顺序**都要对（`asset/` 一改必须重生成，见 [technical-solutions.md](technical-solutions.md)「打包与发布」）

## 体验验收（玩家视角）

判据是**玩过原版的人，能不能在这一版里重拾原版体验**；冲突时按项目总原则：**游戏体验 > 还原原版 > 其他**。

### E1 认得出（原版覆盖）

- [ ] 原版范围内（293 个脚本，**按 CCS 聚合**）**未承载行 = 0** —— 每一行原版文本都能在某一格读到；Steam 新增的 35 个后日谈 / 追加剧本不核（这是**必要条件、不是充分条件**）
- [ ] **差分必须「覆盖」回去，禁止「追加」** —— Steam 用摘要 / 替代文本占住原版格子的站点，必须先删替代文本再落原版（走 `scene_slices.json` 的替换通道或表内 `drop`），**不得**让玩家把同一件事读两遍- [ ] **「未承载行 = 0」与「零双写」必须同时成立** —— 只查前者对差分是**结构性盲区**；差分候选只能机械枚举给置信度，**每一处都要人工读原文裁定**（`op:drop` 不得批量套用）
- [ ] **不以「有没有 CG」判定 H／血腥场景是否还原** —— 无 CG 的纯文本场景对 CG 锚点回查是盲区，须走未承载行的语义核查- [ ] 允许的缺口只有两类：① 已登记的工作项（[restoration-targets.md](restoration-targets.md)）；② 已裁定改走选项分支的站点（`CCB2017`）

### E2 不卡眼睛（排版与演出）

- [ ] **控制标记三族逐格判、不按组批量删**（判据是「该组在原版对应位置是否存在」）：翻页族＝正文格尾 `%K%P`；纯清框族＝独立 `%P` + 正文；整屏清空族＝独立 `%P` + 连排 `%N`
- [ ] 不出现「堆字 / 整段不翻页」；还原插入的每一句独立成页（判据是**原版该句本就占一页**，与插入段长短无关）；空白拍与原版节奏一致- [ ] `15` 结构照抄 Steam —— 不得有游离的 `15`、相邻的 `15` 不得被压掉（`verify_ws2_conventions.py` 的连跑 ⊆{1,2} 断言）
- [ ] `op:drop` 的站点只删「非原版的多余正文 / 多余空行」，不得删三族成员（`drop` 删整格，见 [file-formats.md](file-formats.md)「0x15」）
- [ ] 同屏不出现同一句两遍（先查该格是否 `src:"zhfill"` 复用邻格中文）

### E3 读得通（连贯性）

- [ ] **台词切分可接受（裁定）** —— 按英文句的语义划分点切分、「适当的语句零散化」可接受（上下文连贯、意境相同即可）；只有四种情形算缺陷：① 切分破坏词或专名；② 某片只剩标点或语气字；③ 上下文连贯或意境被破坏；④ 两半之间插进了别的台词 / 说话人 / 新译正文（判缺陷必须写明命中哪一条）
- [ ] 无悬空、无自相矛盾 —— 不得「插半句」（逗号断头、指代无所指）；新译与还原段不得互相打脸- [ ] **译注可以出现（裁定 · 不得误杀）** —— 原版中文本地化自带的「（译注：…）」「※…」照搬进成品不算缺陷；仅当**本项目自撰**的说明混进台词框时才处理- [ ] **选项 / 菜单译法不要求逐词一致（裁定）** —— 不同语境用不同中文是正常的；只有**同屏或同族两个不同英文动作撞成同一个中文**才算缺陷- [ ] 格间源行号单调不减、无倒序、无整段错挂（`script/audit/audit_inline.py`）
- [ ] 范围排除：民汉文本**既有**的语病、错字不属本项；新增或本批改写的文本的错误计入

### E4 动线完整

- [ ] 分支与选项全部可达，选项支两侧文本成对、无悬空选项- [ ] 还原段引用的 CG / 背景 / 蒙版 / 语音齐备，不卡死引擎- [ ] 实机：至少一位测试者完整通关一条角色线（见「实机测试清单」）

### 判级（逐站点归零制）

**缺陷以「站点」为单位管理，不以比例管理** —— 一处逗号断头、一处名字框串人、一句没翻页，对玩家都是完整的一次出戏；第 30 处和第 1 处同样成立。

- E1 / E2 / E3 / E4 **全部 pass / fail**：每一处缺陷要么修掉，要么**逐条明确裁定**为下述两种之一，否则不得关闭- 出路只有两种：① **已登记工作项**（写进 [restoration-targets.md](restoration-targets.md)，注明缺口范围与计划）；② **经裁定的原版既有 / 豁免**（写明判据，由项目负责人**逐条确认**，不接受「批量归类后整体放行」）
- **禁止**用覆盖率、平均分、「某桶 N/M 场可放行」这类**聚合指标**作为放行依据 —— 聚合数字只能用于安排工作量（统计器有已知漏报，「没测出来」不等于「没问题」）

## 落地门槛（写盘前）

1. **规则不能代替判断，只能提供置信度** —— 结构四条、哨兵、逐格内容比对都是**机械判据**，职能是圈定要判的位置；「产物 == 表」的内容比对是**同义反复**（只验了写盘器忠实，没验内容对不对）
2. **必须 293 场全量语义校对**，且对着**落地后的真实产物**读（落地前的结论一律作废）；未逐字通读的场次**不得放行**；本批改动区域逐格回读3. **机械检查是独立的第二道** —— 两者**同向**才算数；任一不同向 ⇒ 退回**单独语义判断**，不用阈值 / 规则兜

**顺序**：落表 → 重跑管线（机械全绿） → 293 场全量语义校对 → 修订 → 才谈「可发布」。
差分形态识别（改写 / 整段删+新写 / 压缩概述）见 [restoration-targets.md](restoration-targets.md)。

## 回归测试清单

每次修改后必须重新执行（脚本都是项目根的执行入口）：

- [ ] `python script/build_patch.py --check` —— 四道闸：表自洽、表 ↔ 产物对账、行号对位、全量验收- [ ] 流水线复跑 **0 处改动**（先复位 `asset/Rio.arc` 到流水线基线再跑 `build_patch.py`）
- [ ] `python script/audit/audit_inline.py`（合并播放序与出口一致性）、`python script/audit_choices.py`（池位连续性、条数等式、选项槽位形态）
- [ ] `python script/audit/audit_row_alignment.py` —— **行号对位闸**：`op=ccs` 区间块必须与 Steam 的台词流逐格对齐（名字框 vs 源行说话人成片不符即错位；已在流水线「写盘之后」，机理见 [localization.md](localization.md)「区间块的行号对齐」）
- [ ] 改过 `tool/ws2disasm.py` / `tool/wsc2ws2.py` 时：`python script/audit/verify_ws2_conventions.py` 与 `python script/audit/convert_wsc.py --outdir tmp/converted_ws2_new`（`parse failures` / `count mismatch` / `roundtrip bad` 须全为 0）
- [ ] `python script/generate_payload.py` —— 回读校验全 `[OK]`

## 实机测试清单

- [x] 至少一位测试者完整通关一条角色线- [x] 12 个还原场景全部触发、CG 与语音正常、结束后正常续接- [x] 接缝处无重复台词、无缺失、无倒序；立绘 / BGM / SE / 蒙版正常；场景标题卡仍在- [x] 剧情文本、名字框、系统界面图片文案显示简体中文，无乱码、无越界错位- [x] `01` 条件出口处的场景能正常续接（不黑屏循环空对话框、不点击无反应）
- [x] **消息数变多的还原场景不闪退**（定点样本 `CCB0013_EN`，`15 → 235` 句；机制见 [engine-mechanics.md](engine-mechanics.md)「MessageFlag.dat」）
- [x] Steam 成就、保存 / 读取、菜单与系统功能不受影响- [ ] 文本层重排处（插入 `15`+`14` 的那些站点，如 `CCA0002_en`）的演出正常 —— 快进通关未单独盯过- [ ] `CCB2017` 两条分支各走一遍：扭扭乐（Steam 原段）→ 续接 `k=80`；一小时的Ｈ赌约 → 孤岛 18 行 → 回 `k=80`；并确认**选完选项后提示句消失**（不与下一句连成一段）、扭扭乐段台词带全角引号- [ ] `CCB2017` 分支专有项：H 分支首行立绘差分、`0b 1240` / `0b 1491` 不触发（已裁定，见 [restoration-targets.md](restoration-targets.md)「例外处理」）
- [ ] 安装器**安装 / 卸载链路**在干净环境的实机验证（已有实机通关是直接覆盖 `asset/`）
- [ ] **启动设置对话框随语言选择变中文**：语言包生效时界面文字/标题为中文（下拉项显示「中文(简体，中国)」）；在设置里改成 English → 确认重启后界面回到英文（机制见 [engine-mechanics.md](engine-mechanics.md)「启动设置对话框」）
- [ ] **英文系统 / 日文系统**上只装了语言包目录时：设置界面仍是中文（单一块 2052 的回退行为），中文靠 GDI 字体链接渲染、无豆腐块（字体写死为 `MS Shell Dlg`，不能换）
- [ ] 安装器**第一步选界面语言**（中文 / English，默认值取自环境，`--ui-lang=` 可跳过），选定后**只输出该语言**；阶段之间有清屏 + 分隔线（非终端时退化为空行）；游戏默认语言用 `--lang=zh-CN|en` 强制；冻结成单文件 exe 后默认语言判定仍能读到 Windows 界面语言（`ctypes` 打包问题见 [technical-solutions.md](technical-solutions.md)「发布形态」）
- [ ] 首次安装的**默认语言**：中文环境安装后直接是中文；把 Steam 客户端语言和系统语言都看作非中文时默认英文（可用 `--lang=zh-CN|en` 强制，实机确认注册表值名与引擎读取一致）

## 发布标准

- [ ] 全部验收标准检查通过、无已知严重 bug- [ ] `asset/` 全部归档 + `payload/` 增量与 `METADATA.json`（回读校验通过）+ 安装器可执行文件 + `SHA256SUMS`
- [ ] 用户文档（安装 / 使用 / 卸载、常见问题、版权与授权）、版本号与更新日志（`VERSION`）、已知问题与兼容性说明- [ ] E1 / E2 全部 pass；E3 / E4 的未达项逐条列入「已知问题」清单- [ ] 安装包在干净环境测试通过
