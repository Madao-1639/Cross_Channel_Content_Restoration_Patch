简体中文 | [English](README_en.md)

# CROSS†CHANNEL 内容还原与汉化补丁

为 Steam 版[《CROSS†CHANNEL: Steam Edition》](https://store.steampowered.com/app/812560/)还原被移除的原版剧情、CG、语音与完整 10 页 H-CG 画廊，并提供可选的简体中文语言包，同时完整保留 Steam 成就系统。

> 本补丁仅供已购买正版游戏的用户使用，不包含任何游戏本体文件。补丁本体以 [GPL-2.0](LICENSE) 发布，**完全免费、严禁商用** —— 详见 [DISCLAIMER.md](DISCLAIMER.md)；译文来源与原汉化组署名见 [CREDITS.md](CREDITS.md)。

![Banner](https://shared.steamstatic.com/store_item_assets/steam/apps/812560/library_hero.jpg?t=1573643366)

---

## 安装

本补丁采用**纯解压覆盖**方式，无需运行安装器，也不会覆盖 Steam 原版大体积资源包。

1. 从 [Releases](../../releases) 下载最新压缩包并解压。
2. 完全关闭正在运行的游戏（`AdvHD.exe`）。
   - 如果游戏目录此前安装过早期补丁，请先在 Steam 客户端右键游戏 → 属性 → 已安装文件 → **验证游戏文件完整性**，恢复纯净目录后再继续。
3. 将解压得到的全部文件及 `zh-CN` 文件夹复制到 Steam 游戏根目录，提示时选择覆盖同名文件：

```
<游戏根目录>/
├── PChip.arc            （新增：还原事件 CG 与画廊扩展图素）
├── PGraphic.arc         （新增：缺失转场蒙版）
├── PVoice.arc           （新增：还原原版语音）
├── Rio.arc              （覆盖：完整剧情脚本与 10 页画廊数据）
├── Script.arc           （覆盖：外挂资源加载、步兵补丁槽位兼容与画廊扩展）
└── zh-CN/               （新增：简体中文语言包，含文本、字体、界面汉化与授权文件）
```

游戏根目录一般位于 `<Steam 库>\steamapps\common\CROSS†CHANNEL Steam Edition`（可在 Steam 库中右键游戏 → 管理 → 浏览本地文件快速打开）。复制完成后直接从 Steam 启动游戏即可。

## 语言切换

游戏启动时会弹出设置窗口，可在「Language Pack」下拉框中自由切换两档语言：

- **中文(简体，中国)** —— 本补丁自带的简体中文语言包（首次启动自动选中）
- **English** —— Steam 官方英文文本（还原插入的剧情行显示原版日文）

切换语言后确认弹窗提示，游戏会自动重启并应用所选语言。如果只需要纯英文还原环境，也可直接删除 `zh-CN` 文件夹。

## 卸载与恢复

1. 删除游戏根目录下的 `PChip.arc`、`PGraphic.arc`、`PVoice.arc` 与 `zh-CN` 文件夹。
2. 在 Steam 库中右键游戏 → 属性 → 已安装文件 → **验证游戏文件完整性**（仅需恢复约 6.6 MB 的 `Rio.arc` 与 `Script.arc` 即可回到纯净原版）。

## 兼容可选叠加补丁

根目录的 `Script.arc` 已原生支持 `patch.arc` / `patch2.arc` / `patch3.arc` 三个叠加槽位（后注册优先，且优先级高于本补丁外挂资源）。叠加[步兵 CG 替换补丁](https://github.com/Madao-1639/Cross_Channel_Uncensored_Patch)时，只需将 `patch.arc` 复制到游戏根目录即可。

---

## 非 Windows 玩家（Wine / Proton）

在 Steam Deck 或其他通过 Proton / Wine 运行的环境下游玩本作时，过场影片可能因 Wine 的音频解码兼容性问题卡在影片前的黑屏/白屏底色，**属于游戏本体问题**，与是否安装补丁无关。

解决办法是在游戏目录打开终端，将三份影片（`CCOP.dat`、`CCOP_B.dat`、`ED.dat`）的音轨转为 PCM 16-bit：

```bash
ffmpeg -i CCOP.dat   -map 0:v:0 -map 0:a:0 -c:v copy -c:a pcm_s16le -f asf CCOP_fixed.dat
ffmpeg -i CCOP_B.dat -map 0:v:0 -map 0:a:0 -c:v copy -c:a pcm_s16le -f asf CCOP_B_fixed.dat
ffmpeg -i ED.dat     -map 0:v:0 -map 0:a:0 -c:v copy -c:a pcm_s16le -f asf ED_fixed.dat

cp CCOP.dat CCOP.dat.orig && mv CCOP_fixed.dat CCOP.dat
cp CCOP_B.dat CCOP_B.dat.orig && mv CCOP_B_fixed.dat CCOP_B.dat
cp ED.dat ED.dat.orig && mv ED_fixed.dat ED.dat
```

本补丁不改动这三份影片文件；如通过 Steam 验证游戏文件完整性，需重新转换一次。

---

## 补丁内容概览

- **无损外挂资源**：还原 CG、蒙版与原版语音均封装在独立外挂包（`PChip.arc` / `PGraphic.arc` / `PVoice.arc`），不触碰 Steam 原版大资源包。
- **完整剧情与演出还原**：在保留 Steam 原有分支与成就调用的前提下，将删减场景就地还原，修复全原版开场与缺失转场蒙版；其中 Steam 整段改写为「扭扭乐」的场景以选项分支并存，两条支线均可完整体验。
- **10 页完整 H-CG 画廊**：在画廊第 10 页补齐全部原版 H-CG，并将 Steam 原有组别中缺失的差分原地补全；新增画廊旗标与 Steam 成就域完全隔离，全部 Steam 成就与全 CG 成就计数正常触发。
- **独立简体中文语言包**：主线复用民间汉化组官方译文，Steam 新增后日谈与追加剧本已完成全量语义复审精校；附带思源黑体子集、说话人名表、系统界面图层汉化与启动设置对话框汉化，全部集中在 `zh-CN/` 目录内。

## 工程结构

```
├── asset/              待打包的独立交付文件（本地存放，不入 Git）
├── backup/             Steam 原版只读对照基准（本地存放，不入 Git）
├── doc/                技术架构、格式规范、验收标准与开发记录
├── resource/           映射表、Lua 挂钩源码、汉化资源与字体子集
├── tool/               Arc / WS2 / WSC / PNA / LNG / Lua 字节码通用库
├── script/             构建、画廊扩展、全量验收与纯解压打包脚本
├── releases/           打包输出目录（构建后生成）
└── VERSION             版本号唯一来源
```

## 构建与验收

```bash
mamba run -n EDA python script/build_patch.py          # 全流程构建并验收
mamba run -n EDA python script/build_patch.py --check  # 只跑全量验收（含 Lua 5.3 回归与画廊/成就校验）
bash script/pack.sh --no-zip                           # 组装未压缩的纯解压发布目录到 releases/
bash script/pack.sh                                    # 组装并打包发布 zip 到 releases/
```

## 反馈

遇到问题请提交 [Issue](../../issues)，附上：

- 补丁版本与复现场景（角色线与大致进度；建议附上存档，位置在 `C:\Users\<用户名>\Saved Games\MoeNovel\CROSS†CHANNEL Steam Edition`）
- 游戏弹出的错误日志（如有）与问题具体表现

## 致谢

- **主线中文译文**来自 [CROSS†CHANNEL 中文化（汉化）项目](https://github.com/MewX/cross-channel_chinese-localization_project)（群青学院·群Ｘ会 / 群青学院放送部）—— 完整署名、修改声明与授权依据见 [CREDITS.md](CREDITS.md)
- **工具链与架构经验**参考 [A Sky Full of Stars 内容还原补丁](https://github.com/Madao-1639/A_Sky_Full_of_Stars_Content_Restoration_Patch)
- **字体**采用思源黑体（Adobe Source Han Sans SC）子集，授权见 [OFL.txt](resource/fonts/sourcehan_subset/OFL.txt)
