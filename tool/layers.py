"""两层产物布局：**根目录外挂/脚本层**（与语言无关）＋ **语言包层**（`zh-CN/`，只放中文相关）。

## 交付形态（纯解压覆盖，0 触碰 Steam 原版大包）

    asset/                     根目录层（直接复制到游戏根目录即可）
      PChip.arc                独立外挂：37 张还原 CG（EVCC9XXX）+ 画廊 H-CG 扩展图素（SYS_GalleryCgH.pna）
      PGraphic.arc             独立外挂：4 张 Steam 缺失转场蒙版（EFMSK_03/09/11/21.PNG）
      PVoice.arc               独立外挂：1,558 条还原语音（48000 Hz）+ 967 条 .soundlevel 侧车
      Rio.arc                  剧情脚本与扩展 CG_PAGE.WS2（不含 .lng / NameTable.txt）
      Script.arc               基于 Steam 原版挂入 p_arc_routes.lua（兼容 patch/patch2/patch3 槽位）与 p_gallery_hook.lua
      zh-CN/                   语言包层（位于 <游戏目录>/zh-CN/）
        Rio.arc                328 条 .lng + NameTable.txt + 承载 UTF-8 字幕的 ws2 副本
        SysGraphic.arc         汉化 UI 图层（只放改动的 pna）
        Fonts.arc              思源黑体子集 PTF ×2
        Script.arc             仅 2 个语言差异成员（LegacyGame_utf8.lua + ui_language.lua）
        Graphic.arc            3 张中文整屏图
        AdvHDLang.dll          位置门 UTF-8 字幕 hook + 设置界面 2052 中文串表

## 判定口径

* **语言成员**：`.lng` 与 `NameTable.txt`（换语言只动这两类）；
* 根目录层**不得**出现语言成员（否则英文玩家/未来英化包会看到中文）；
* 语言包层只放"该归档里与语言相关且确有差异"的成员，不整包复制；
* 验收用 `effective(name)`（**Steam 原版基线 + 独立外挂包 + 根层覆写 + 语言包按成员覆盖**）
  得到"玩家实际读到的视图"。

用法：

    from tool import layers
    layers.base_arc('Rio.arc')        # asset/Rio.arc
    layers.patch_arc('Chip2.arc')     # asset/PChip.arc
    layers.pack_arc('Rio.arc')        # asset/zh-CN/Rio.arc
    layers.effective('Chip2.arc')     # 合并视图（backup/Chip2.arc + asset/PChip.arc）
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / 'asset'
BACKUP = ROOT / 'backup'
PACK = BASE / 'zh-CN'

LANG_SUFFIXES = ('.LNG',)
LANG_NAMES = ('NAMETABLE.TXT',)

# 原版大包 → 对应独立外挂归档（通过根层 Script.arc 的 p_arc_routes.lua 路由加载）
PATCH_ARCS = {
    'Chip2.arc': 'PChip.arc',
    'Graphic.arc': 'PGraphic.arc',
    'Voice.arc': 'PVoice.arc',
}

DELIVERABLE_ROOT_ARCS = (
    'PChip.arc',
    'PGraphic.arc',
    'PVoice.arc',
    'Rio.arc',
    'Script.arc',
)


def is_language_member(name_bytes):
    up = name_bytes.decode('utf-16-le').upper()
    return up.endswith(LANG_SUFFIXES) or up in LANG_NAMES


def base_arc(name):
    return BASE / name


def patch_arc(name):
    """给定 Steam 原版大包名或外挂名，返回对应 `asset/P*.arc` 路径（无映射返回 None）。"""
    mapped = PATCH_ARCS.get(name, name if name in PATCH_ARCS.values() else None)
    return (BASE / mapped) if mapped else None


def pack_arc(name):
    return PACK / name


def read_layer(path):
    """读一层归档；文件不存在返回 []。"""
    if path is None:
        return []
    from tool import arcbuild
    path = Path(path)
    if not path.exists():
        return []
    return arcbuild.read_raw(path)


def write_layer(path, members, expect_count=None):
    """写一层归档（`arcbuild.write_arc` 自带"内容相同则跳过"与原子替换），写完 verify。"""
    from tool import arcbuild
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    arcbuild.write_arc(members, path)
    arcbuild.verify(path, expect_count=expect_count)
    return path


def _overlay(layers_list):
    """按顺序按成员名（大小写不敏感）叠加多层归档，后层覆盖前层。"""
    out = []
    idx = {}
    for entries in layers_list:
        for nb, data in entries:
            key = nb.decode('utf-16-le').upper()
            i = idx.get(key)
            if i is None:
                idx[key] = len(out)
                out.append((nb, data))
            else:
                out[i] = (nb, data)
    return out


def effective(name):
    """合并后的玩家实际视图：
    - 若存在独立外挂映射（Chip2/Graphic/Voice），基线取 `backup/<name>`，再叠加外挂 `asset/P*`
      （若兼容过渡期 `asset/<name>` 仍存在且无外挂包，则回退读 `asset/<name>`）；
    - 否则基线取 `asset/<name>`（不存在时回退 `backup/<name>`）；
    - 最后叠加语言包层 `asset/zh-CN/<name>`（按成员优先）。
    """
    p_path = patch_arc(name)
    if p_path is not None and p_path.exists():
        seq = [read_layer(BACKUP / name), read_layer(p_path)]
    elif base_arc(name).exists():
        seq = [read_layer(base_arc(name))]
    else:
        seq = [read_layer(BACKUP / name)]
    pack = read_layer(pack_arc(name))
    if pack:
        seq.append(pack)
    return _overlay(seq)


def effective_dict(name):
    return {nb.decode('utf-16-le').upper(): d for nb, d in effective(name)}
