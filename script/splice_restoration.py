"""把源 WSC 的删除区间就地插入调用脚本（不做「追加独立还原脚本」那种接线）。

统一形状（见 doc/call-chain.md）
-------------------------------
    新宿主 = [前段: Steam 原生，源 0..keep-1]
           + [保留的解锁指令]（切除区内「旗标全库唯一」的组的 `0b` + 成就子调用，置于插入段前端；多数宿主没有）
           + [插入段: 源 lo_eff..hi 的切片转换（含场景末尾事件）]
           + [出口尾段: Steam 原档「末句对话之后」的字节，含原出口]

要点
----
* **保留宿主的全部开场件**（第一句对话之前的载图/BGM/鉴赏钩子）：插入点落在
  第一句对话之前的那个 `15` 上，开场件原样留在前段里。
* **`14` 的 id = 字符串池出现序**（原生语料实测：全语料 0..n-1 连续）。插入段的
  `pool_start` 必须等于前段保留下来的对话数，否则池序号错位。
* **不需要重编号**：插入点之后不再保留宿主的任何对话（尾段只有演出指令与出口），
  所以插入段之后的池序号不会被别的 `14` 用到。
* **出口取 Steam 原档**：插入不改宿主的出口，一律保留原档的 `07` 目标；
  `01 mode=0x85` 的文件内偏移按新布局重算。
* 12 个宿主全部**没有** `06` / `01` / `0f`（已实测），所以拼接不破坏任何绝对偏移，
  唯一的例外是 `CCC0000` 出口尾段里的 `01`，由本脚本重算。

只读校验：`--check`；写入：`--write`（会先备份 asset/Rio.arc）。
"""
import argparse
import hashlib
import io
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tool import archprobe, arcbuild, cgunlock, portrait_map as PM, rename_map as RN, ws2, ws2disasm, wsc  # noqa: E402
from tool.wsc2ws2 import ConvertOptions, convert_range  # noqa: E402

if hasattr(sys.stdout, 'buffer'):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

WSC_DIR = ROOT / 'resource' / 'corpus' / 'wsc'
RIO = ROOT / 'asset' / 'Rio.arc'
STEAM_RIO = ROOT / 'backup' / 'Rio.arc'
BACKUP = ROOT / 'asset' / 'Rio.arc.before_inline_splice'

# 逐场景参数从 `resource/scene_slices.json` 读 —— 那份表是「还原范围」的唯一来源，
# 剧情顺序 = `order`，`lo`/`hi` 为源 WSC 的对话序号（含端点），
# `keep` = 前段保留的宿主对话数，`head_overlap` = 宿主开头与源内容完全一致的连续块长度。
# （原先在此内联的 SCENES/TAIL_HOSTS 已迁出，避免与其它工具各写一份。）
def _load_slices():
    import json as _json
    p = Path(__file__).resolve().parent.parent / 'resource' / 'scene_slices.json'
    if not p.exists():
        raise SystemExit('缺少 %s' % p)
    d = _json.loads(p.read_text(encoding='utf-8'))
    return d


_SL = _load_slices()
SCENES = _SL['scenes']
TAIL_HOSTS = _SL['tail_hosts']


def load(path):
    return {n.decode('utf-16-le').upper(): v for n, v in arcbuild.read_raw(path)}


def rebase_offsets(data, base):
    """把切片**内部**的文件内绝对偏移整体平移 `base` 字节（拼接前必须做）。

    切片由 `convert_range` 独立生成，它只知道切片自己的坐标系；里面 `06 <u32 目标>`
    与 `01` 的 `a`/`b` 记的都是切片内偏移。拼到宿主前缀之后，这些值要整体加
    `len(prefix)`，否则会指向前缀区里的无关位置（实测多处落在指令中间）。
    规则按 **opcode** 定义（`06` 无条件跳转、`01` 条件），**与 `01` 的 `mode` 无关**。
    返回 (新字节, 改动处数)。
    """
    ins = ws2disasm.disassemble(data)
    out = bytearray(data)
    n = 0
    for i in ins:
        if i.opcode == 0x06:
            out[i.offset + 1:i.offset + 5] = struct.pack('<I', i.fields['target'] + base)
            n += 1
        elif i.opcode == 0x01 and i.fields.get('mode') != 0:
            for _field, _off in (('a', 8), ('b', 12)):
                _v = i.fields.get(_field) or 0
                if _v:
                    out[i.offset + _off:i.offset + _off + 4] = struct.pack('<I', _v + base)
                    n += 1
    return bytes(out), n


def load_rename_map():
    """资源重命名表。直接调用构建器，不经过 tmp/ 中转文件。"""
    rename, unresolved, unchanged, _cg, conflicts = RN.build()
    print('资源重命名表 %d 条；无需改名且已存在 %d 个' % (len(rename), len(unchanged)))
    if conflicts:
        raise SystemExit('CG 编号表有未入表项：%s' % conflicts)
    if unresolved:
        raise SystemExit('有资源找不到出处，先跑 script/import_missing_voices.py：%s'
                         % unresolved[:10])
    return rename


def src_instrs(stem):
    return wsc.disassemble((WSC_DIR / (stem + '.WSC')).read_bytes())


# ---------------------------------------------------------------------------
# 「保留 CG 解锁」原则：Steam 删节版里 CG 的解锁指令若随切除一起丢掉，对应画廊
# 条目就永远无法解锁、成就链也断。全语料 658 处的组形状完全统一：
#     [前奏: 16 清框 / 64 / 37 清立绘，可有可无] + [33 <槽> <CG.PNG>] + [0b <旗标> 01 ×1..2]
#     + [04 CG_ACHIEVEMENT]
# 两个旗标：第一枚落在 menu_gallery.lua 的 CG 表域（1120..1248），第二枚（1260..1509）
# 引擎/成就侧自用。组内不含文件内绝对偏移。
#
# **三分区判据（用户裁定）**：
#   A) 被删格（= 被替换/被丢弃的 Steam 格）之前已无存活内容承载解锁 → 把被覆盖区间里的
#      **Steam 侧**解锁组前置到该删格前的**存活格前缀末尾**（现行拼接点就是前缀末尾，
#      因为 `ins_at` 恰在第一个被删格的 `15` 上）。旗标别处还有置位点也不能丢 —— 那样只是
#      保住「最终可解锁」，丢了**解锁时机**（实测教训：`EVCC0100` 由此从 `CCA0025C` 拍点
#      推迟到 `CC4YOU` 才点亮，玩家中途查画廊仍是锁）。
#   B) 被替换区间里的 Steam 显示若在插入段里有**同名替换**（同一张 CG 换了名字，见
#      `resource/cg_map.json`）→ 仍然只搬 **Steam 的 A/B**，绝不拿原版编号冒充 Steam
#      编号（两套编号体系互不通用，见 doc/file-formats.md「CG 解锁的旗标域」）。
#   C) **原版独有的解锁一律抛弃**：原版 A 落在 `menu_gallery.lua` 的 CG 表域、B 落在引擎/
#      成就侧，两者都是原版编号，本作的 `CG_PAGE`/`CG_ACHIEVEMENT` 只认 Steam 编号 ⇒
#      搬过去只会点亮别的条目或把计数成就推高。还原段显示的 CG（`EVCC9XXX`）因此不带解锁。
#
# **搬运范围仍只有 `[0b ×N][04 CG_ACHIEVEMENT]`**：解锁与成就只依赖旗标写入与成就子调用，
# `33` 显示与前奏是被还原段替换掉的 Steam 演出，搬了就会在接缝闪 Steam 替代图。
# ---------------------------------------------------------------------------

def _unlock_groups(ins, lo, hi):
    """指令流 `[lo,hi)` 字节区间内的解锁组。

    返回 [(flags_start, end, flags, file)]（end 不含）：`flags_start` = 首枚 `0b` 处，
    即**应搬运**的 `[0b ×N][04 CG_ACHIEVEMENT]` 起点；前奏与 `33` 显示只作形状识别，
    不进搬运范围。"""
    out = []
    for k, x in enumerate(ins):
        if not (lo <= x.offset < hi) or x.opcode != 0x04 \
                or str(x.fields.get('name')) != 'CG_ACHIEVEMENT':
            continue
        j = k - 1
        flags = []
        while j >= 0 and ins[j].opcode == 0x0b and ins[j].offset >= lo:
            flags.append(ins[j].fields['id'])
            j -= 1
        if j < 0 or ins[j].opcode != 0x33 or ins[j].offset < lo:
            raise SystemExit('CG_ACHIEVEMENT @0x%x 之前不是 `33` 显示，组形状超出预期' % x.offset)
        disp = ins[j]
        out.append((ins[j + 1].offset, x.offset + x.size, list(reversed(flags)),
                    str(disp.fields.get('file'))))
    return out


def _keep_groups(steam, host, lo, hi):
    """被覆盖区间 `[lo,hi)` 内需要保留的解锁指令（已编码，只有 `0b` 旗标 + 成就子调用）。

    判据见本段上方的**三分区**，与闸 `script/audit/audit_cg_unlock.py` 共用
    `tool/cgunlock.py` 的旗标域定义（A/B 值域不在这里自写一份）：
      * 搬的旗标**一律取自 Steam 档**（本函数只读 `steam[host]`）⇒ A/B 天然成立；
        插入段里同名替换的 CG 也一样：显示由还原段出，旗标仍用 Steam 的那一对；
      * **原版独有的解锁一律不搬**（C）—— 本函数看不见原版解锁，所以不会把它们带进来；
        原版编号与本作的 `CG_PAGE`/`CG_ACHIEVEMENT` 互不通用，搬过去只会解错格子、
        把 CG 计数成就推高。

    `33` 显示与前奏**不在搬运范围**：显示是被还原段替换掉的 Steam 演出，由还原段负责；
    解锁只依赖 `0b` 写旗标（机制上与显示无耦合），成就只依赖子调用。
    """
    plain = ws2.decode(steam[host.upper()])
    kept = []
    for start, end, flags, file in _unlock_groups(ws2disasm.disassemble(plain), lo, hi):
        print('  %-20s 保留解锁指令 %s（旗标 %s）' % (host, file, flags))
        assert all(cgunlock.is_domain(f) for f in flags), \
            '解锁组里出现域外旗标 %s（A=%d..%d、B=%d..%d）' % (
                flags, cgunlock.A_LO, cgunlock.A_HI, cgunlock.B_LO, cgunlock.B_HI)
        kept.append(ws2.encode(plain[start:end]))
    return b''.join(kept)


# ---------------------------------------------------------------------------
# 接缝定位统一（方针）：插入段首尾的立绘若**延续**接缝另一侧的同一角色，坐标必须一致，
# 否则该角色会在接缝处原地跳一下。中段的立绘才用还原出来的原版坐标。
# ---------------------------------------------------------------------------

def _slot_name(ins):
    tag = ins.fields.get('tag')
    return (chr(tag) if isinstance(tag, int) else '') + str(ins.fields.get('slot', ''))


def _fam(name):
    return str(name)[:4]


def _live_state(instrs):
    """一段指令流**结束时**仍在屏的立绘：{槽: (family, x 或 None)}。"""
    bound, cur = {}, {}
    for j in instrs:
        if j.opcode == 0x34:
            s = _slot_name(j)
            bound[s] = _fam(j.fields.get('file', ''))
            cur.pop(s, None)
        elif j.opcode == 0x46 and tuple(j.fields['cfg']) == (0, 0, 0):
            cur[str(j.fields['name'])] = round(j.fields['x'], 1)
        elif j.opcode == 0x37:
            n = str(j.fields['name'])
            if n == '*':
                bound.clear()
                cur.clear()
            else:
                bound.pop(n, None)
                cur.pop(n, None)
    return {s: (bound[s], cur.get(s)) for s in bound}


def _first_bindings(instrs):
    """一段指令流**开始时**先绑定的立绘：{槽: (family, 首个位置 x 或 None)}。"""
    out = {}
    for j in instrs:
        if j.opcode == 0x34:
            s = _slot_name(j)
            out.setdefault(s, [_fam(j.fields.get('file', '')), None])
        elif j.opcode == 0x46 and tuple(j.fields['cfg']) == (0, 0, 0):
            n = str(j.fields['name'])
            if n in out and out[n][1] is None:
                out[n][1] = round(j.fields['x'], 1)
        elif j.opcode == 0x37:
            n = str(j.fields['name'])
            if n == '*':
                out.clear()
            else:
                out.pop(n, None)
    return {s: tuple(v) for s, v in out.items()}


def _portrait_blocks(seg):
    """插入段里的立绘块：[{slot, family, pos_off}]（pos_off = 位置 46 的 x 字段偏移）。"""
    out = []
    for k, j in enumerate(seg):
        if j.opcode != 0x34:
            continue
        if k + 4 >= len(seg) or seg[k + 2].opcode != 0x04 \
                or seg[k + 3].opcode != 0x46 or seg[k + 4].opcode != 0x46:
            continue
        pos = seg[k + 4]
        out.append({'slot': _slot_name(j), 'family': _fam(j.fields.get('file', '')),
                    'x': round(pos.fields['x'], 1), 'pos_off': pos.offset,
                    'off': pos.offset + 1 + len(str(pos.fields['name'])) + 1 + 3})
    return out


def align_seam_positions(seg_plain, entry_state, exit_state):
    """把插入段首尾**延续同一角色**的立绘块的位置改成接缝另一侧的值。

    规则（见 doc/call-chain.md「接缝定位统一」）：

    * **入口**：前段末尾某槽有角色在屏 ⇒ 插入段里该槽**首条「连续链」**沿用前段的 x；
    * **出口**：尾段开头会绑定某槽 ⇒ 插入段里该槽**末条「连续链」**改用尾段的 x；
    * 两者冲突时**入口优先**（并计入 report），中段一律保留还原坐标。

    「连续链」= 同一槽内 family 不变、且中间没有 `37` 清槽的一段。换成别的角色或清槽
    都会开一条新链 —— 那之后的立绘就是**新登场的**，该用还原坐标而不是沿用接缝的值。

    返回 (新字节, 改动条数, 冲突条数)。
    """
    seg = ws2disasm.disassemble(seg_plain)
    blocks = _portrait_blocks(seg)
    if not blocks:
        return seg_plain, 0, 0
    by_pos = {b['pos_off']: b for b in blocks}

    # ---- 给每个块标注它所属的「连续链」----
    seq = 0
    chain, chain_fam, first, last = {}, {}, {}, {}
    cur_fam = {}
    for j in seg:
        if j.opcode == 0x34:
            s = _slot_name(j)
            fam = _fam(j.fields.get('file', ''))
            if cur_fam.get(s) != fam:
                seq += 1
                cur_fam[s] = fam
            chain[s] = seq
            chain_fam[s] = fam
        elif j.opcode == 0x37:
            n = str(j.fields['name'])
            if n == '*':
                cur_fam.clear()
            else:
                cur_fam.pop(n, None)
        elif j.opcode == 0x46 and tuple(j.fields['cfg']) == (0, 0, 0) \
                and j.offset in by_pos:
            b = by_pos[j.offset]
            b['chain'] = chain.get(b['slot'])
            if b['chain'] is not None:
                first.setdefault(b['slot'], b['chain'])
                last[b['slot']] = b['chain']

    target = {}

    def consider(b, x):
        if x is None:
            return None
        if b['off'] in target:
            if target[b['off']] != x:
                return 'conflict'
            return None
        target[b['off']] = x
        return 'set'

    # ---- 入口：首链 ----
    for b in blocks:
        if b['chain'] != first.get(b['slot']):
            continue
        ent = entry_state.get(b['slot'])
        if ent and ent[0] == b['family']:
            consider(b, ent[1])
    # ---- 出口：末链（入口已定的以入口为准）----
    conflicts = 0
    for b in reversed(blocks):
        if b['chain'] != last.get(b['slot']):
            continue
        ext = exit_state.get(b['slot'])
        if not (ext and ext[0] == b['family']):
            continue
        if consider(b, ext[1]) == 'conflict':
            conflicts += 1

    buf = bytearray(seg_plain)
    n = 0
    for b in blocks:
        if target.get(b['off'], b['x']) == b['x']:
            continue
        buf[b['off']:b['off'] + 4] = struct.pack('<f', target[b['off']])
        n += 1
    return bytes(buf), n, conflicts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--write', action='store_true')
    args = ap.parse_args()

    members = load(RIO)
    steam = load(STEAM_RIO)
    rename = load_rename_map()
    inventory = archprobe.load_inventory()
    print('运行时可用资源 %d 个' % len(inventory))
    pna_layers = archprobe.load_pna_layers()
    print('PNA 层数表 %d 个（决定 `39` 的帧号形态）' % len(pna_layers))

    results, reports = {}, []
    for sc in SCENES:
        host, stem = sc['host'], sc['src']
        lo_eff = sc['lo'] + sc['head_overlap']
        host_raw = members[host.upper()]
        if host_raw != steam[host.upper()]:
            raise SystemExit('%s 当前 asset 与 Steam 原档不一致（应跑在基线上，'
                             '见 check_reset_state）' % host)
        host_ins = ws2disasm.disassemble(ws2.decode(host_raw))
        dl = [i for i in host_ins if i.opcode == 0x14]
        if len(dl) < sc['keep']:
            raise SystemExit('%s 对话数 %d < keep %d' % (host, len(dl), sc['keep']))

        # ---- 插入点：第 keep 句对话之前的那条 `15`（保留宿主全部开场件）----
        if sc['keep'] < len(dl):
            first_dropped = host_ins.index(dl[sc['keep']])
            j = first_dropped - 1
            ins_at = host_ins[j].offset if host_ins[j].opcode == 0x15 else dl[sc['keep']].offset
        else:
            ins_at = dl[-1].offset + dl[-1].size
        # `keep == 0 and lo_eff == 0`（从脚本开头起整段替换为原版）时，丢弃 Steam 假开场画面/BGM，
        # 仅保留 Steam 前缀里的 Steam API 相关指令（如 `0xf0` 成就），开场演出完全取自原版。
        full_opening = (sc['keep'] == 0 and lo_eff == 0)
        if full_opening:
            prefix = b''.join(
                host_raw[i.offset:i.offset + i.size]
                for i in host_ins if i.offset < ins_at and i.opcode == 0xf0
            )
        else:
            prefix = host_raw[:ins_at]

        # ---- 解锁指令保留：被切除区间 [ins_at, 末句对话之后) 里「旗标全库唯一」的组前置 ----
        s_ins = ws2disasm.disassemble(ws2.decode(steam[host.upper()]))
        s_dl = [i for i in s_ins if i.opcode == 0x14]
        tail_off = s_dl[-1].offset + s_dl[-1].size
        groups_enc = _keep_groups(steam, host, ins_at, tail_off)

        # ---- 插入段 ----
        win = src_instrs(stem)
        wdl = [i for i in win if i.opcode in (0x41, 0x42)]
        if lo_eff >= len(wdl):
            raise SystemExit('%s lo_eff %d 越界' % (stem, lo_eff))
        start = wdl[lo_eff].offset
        # 从脚本开头起替换（`keep == 0 and lo_eff == 0`）：起点前移至原版头部回想跳表（`0x06`）之后，
        # 完整保留原版首句对话前的开场 CG / 蒙版 / BGM 等演出指令。
        if full_opening:
            head_jmps = [i for i in win if i.offset < start and i.opcode == 0x06]
            start = (head_jmps[-1].offset + head_jmps[-1].size) if head_jmps else 0
        # 插入段终点：hi 是场景末句 -> 取到该句之后、`ff` 之前的场景末尾事件（等待/停 BGM 等）；
        # hi 是交接点（场景在本脚本之后还有内容）-> 只取到该句末，不能越界吞掉后继脚本的内容。
        if sc['hi'] == len(wdl) - 1:
            end = next((i.offset for i in win
                        if i.opcode == 0xff and i.offset > wdl[sc['hi']].offset), None)
            if end is None:
                raise SystemExit('%s 末句之后找不到 ff' % stem)
        else:
            end = wdl[sc['hi']].offset + wdl[sc['hi']].size
        # 立绘位号占位符：发等长 token（sqNN/sdNN），解析时按宿主前缀真实层状态 +
        # 原版切片起点前的位号族表展开（见 tool/portrait_map.py）
        opts = ConvertOptions(slice_mode=True, pool_start=sc['keep'], rename_map=rename,
                              available=inventory, pna_layers=pna_layers,
                              slot_context=win,
                              symbolic_clear_style='bit')
        src_raw = (WSC_DIR / (stem + '.WSC')).read_bytes()
        slice_plain, rep = convert_range(src_raw, stem, opts,
                                         start_offset=start, end_offset=end)
        _pst = PM.PortraitResolverState(
            bound=PM.host_bound_from_plain(ws2.decode(bytes(prefix) + groups_enc)),
            srcfam=PM.slot_families_before(win, start))
        _resolved = PM.resolve_slice_tokens(slice_plain, _pst)
        if len(_resolved) != len(slice_plain):
            raise SystemExit('%s 切片占位符解析改变长度 %d -> %d（会破坏切片内绝对偏移）'
                             % (host, len(slice_plain), len(_resolved)))
        if _pst.warnings:
            raise SystemExit('%s 切片占位符解析告警：%s' % (host, _pst.warnings[:5]))
        slice_plain = _resolved
        if rep['exit'] is not None:
            raise SystemExit('%s 切片不应产生出口' % host)
        n_slice_dlg = rep['dialogues']
        if n_slice_dlg != sc['hi'] - lo_eff + 1:
            raise SystemExit('%s 切片对话数 %d != 源区间 %d'
                             % (host, n_slice_dlg, sc['hi'] - lo_eff + 1))
        # 切片里的**文件内绝对偏移**（`06` 目标 / `01` 的 `a`/`b`）是**切片相对**的，
        # 拼到宿主里必须整体加上前缀长度（含前置的解锁组），否则会指到别处（实测多处目标落在指令中间）。
        slice_plain, n_rebase = rebase_offsets(slice_plain, len(prefix) + len(groups_enc))
        if n_rebase:
            print('  %-20s 重定位切片内绝对偏移 %d 处（+%d）' % (host, n_rebase, len(prefix)))

        # ---- 出口尾段：Steam 原档「末句对话之后」 ----
        tail = bytearray(steam[host.upper()][tail_off:])
        # 尾段里的 `01`：外部偏移按新布局重算（`a`/`b` 都要；与 mode 无关）
        # ---- 接缝定位统一：首尾延续同一角色的立绘沿用接缝另一侧的坐标 ----
        # 入口状态按「前段 + 前置解锁指令」算：搬运范围只有 `0b`/`04`，不影响立绘状态，
        # 与按前段单独算等价；拼在一起算只是防未来搬运范围再变时漏更新。
        slice_plain, n_seam, n_conf = align_seam_positions(
            slice_plain,
            _live_state(ws2disasm.disassemble(ws2.decode(prefix + groups_enc))),
            _first_bindings(ws2disasm.disassemble(ws2.decode(bytes(tail)))))
        if n_seam:
            print('  %-20s 接缝定位统一：改写 %d 个立绘块的位置%s'
                  % (host, n_seam, '（入口/出口冲突 %d 处，入口优先）' % n_conf if n_conf else ''))
        if n_conf:
            print('  %-20s ⚠ 接缝入口与出口对同一角色的坐标不一致 %d 处，已按入口取值'
                  % (host, n_conf))
        seg_enc = ws2.encode(slice_plain)
        base = len(prefix) + len(seg_enc)
        fixed = 0
        for i in (x for x in s_ins if x.offset >= tail_off):
            if i.opcode != 0x01 or i.fields.get('mode') == 0:
                continue
            for _field, _off in (('a', 8), ('b', 12)):
                _v = i.fields.get(_field) or 0
                if not _v:
                    continue
                rel = i.offset - tail_off
                tail[rel + _off:rel + _off + 4] = ws2.encode(
                    struct.pack('<I', base + (_v - tail_off)))
                fixed += 1
        # 尾表：插入段让 `0x14` 条数变了，末尾 8 字节必须按**最终流**重算（明文，见 tool/ws2.py fix_trailer）
        new_host = ws2.fix_trailer(bytes(prefix) + groups_enc + seg_enc + bytes(tail))

        # ---- 校验 ----
        ni = ws2disasm.disassemble(ws2.decode(new_host))
        if sum(i.size for i in ni) != len(ws2.decode(new_host)):
            raise SystemExit('%s 解析不完整' % host)
        ids = [i.fields['id'] for i in ni if i.opcode == 0x14]
        if ids != list(range(len(ids))):
            raise SystemExit('%s 对话 id 不连续：%s..%s' % (host, ids[:3], ids[-3:]))
        ni_starts = {y.offset for y in ni}
        n_chk = 0
        for x in (y for y in ni if y.opcode == 0x01 and y.fields.get('mode') != 0):
            for _field in ('a', 'b'):
                _v = x.fields.get(_field) or 0
                if not _v:
                    continue
                n_chk += 1
                if _v not in ni_starts:
                    raise SystemExit('%s @0x%x 的 `01` %s=%d 未指向指令'
                                     % (host, x.offset, _field, _v))
        if n_chk:
            print('  %-20s `01` 外部偏移 %d 处全部落在指令首字节' % (host, n_chk))
        results[host.upper()] = new_host
        reports.append((host, len(host_raw), len(new_host), len(ids), sc['keep'],
                        fixed, [i.fields.get('name') for i in ni if i.opcode == 0x07],
                        rep))

    # ---- 第二个脚本：截掉与插入段重合的头部 ----
    # `from_dialogue` 由实测的 lng 对位定出（源 1112 起 B 有 26/97/21/56/59/67 六个长连续块，
    # 起点正是 B 的第 220 条对话）。截头后 `14` 的 id 必须重编号成 0..n-1 ——
    # 「id = 字符串池出现序」在原生 363 个脚本上成立（9 个反例都是有 `0f` 选项表的脚本，
    # 跳号来自选项文本占槽），截头会让 id 从 220 起，不重编号池序号就错位。
    for th in TAIL_HOSTS:
        host = th['host']
        # 必须从 **Steam 原档** 截，不能从当前 asset 截：asset 里这份可能已经截过了，
        # 再截一次会变成「截两次」（实测 352 → 132 句），违反幂等性。
        raw = steam[host.upper()]
        ins = ws2disasm.disassemble(ws2.decode(raw))
        dl = [i for i in ins if i.opcode == 0x14]
        k = th['from_dialogue']
        if k >= len(dl):
            raise SystemExit('%s 对话数 %d <= from_dialogue %d' % (host, len(dl), k))
        j = ins.index(dl[k]) - 1
        cut = ins[j].offset if ins[j].opcode == 0x15 else dl[k].offset
        # ---- 解锁指令保留：截掉的头部 [0, cut) 里「旗标全库唯一」的组，`0b`+成就子调用置于产物前端 ----
        groups_enc = _keep_groups(steam, host, 0, cut)
        new_host = bytearray(groups_enc + raw[cut:])
        ni = ws2disasm.disassemble(ws2.decode(bytes(new_host)))
        n_dl = [i for i in ni if i.opcode == 0x14]
        for idx, i in enumerate(n_dl):
            # ni 的 offset 已经是相对 new_host 起点（=1 时按 cut 减会双重偏移）
            new_host[i.offset + 1:i.offset + 3] = ws2.encode(struct.pack('<H', idx))
        new_host = bytes(new_host)
        chk = ws2disasm.disassemble(ws2.decode(new_host))
        ids = [i.fields['id'] for i in chk if i.opcode == 0x14]
        if ids != list(range(len(ids))):
            raise SystemExit('%s 截头后 id 重编号失败' % host)
        if sum(i.size for i in chk) != len(ws2.decode(new_host)):
            raise SystemExit('%s 截头后解析不完整' % host)
        if any(i.opcode in (0x06, 0x01) for i in chk):
            raise SystemExit('%s 截头后出现绝对偏移指令，需重算' % host)
        results[host.upper()] = new_host
        reports.append((host, len(raw), len(new_host), len(ids), '-',
                        0, [i.fields.get('name') for i in chk if i.opcode == 0x07], None))

    print()
    print('%-20s %-9s %-9s %-7s %-7s %-6s %s' %
          ('宿主', '原大小', '新大小', '对话数', 'keep', '重算b', '出口'))
    for host, o, n, nd, keep, fixed, ex, rep in reports:
        print('%-20s %-9d %-9d %-7d %-7s %-6s %s' % (host, o, n, nd, keep, fixed, ex))

    # 幂等性：产出必须等于当前 asset 里的那份（即 asset 已是本变换的固定点）。
    # 这条能抓住「从当前 asset 做增量」而不是「从原档重建」这类错误
    # —— CCD5001B 的截头一度就是那样，二次运行会再截一次（352 → 132 句）。
    drift = [h for h, v in results.items()
             if h in members and members[h] != v]
    if drift:
        print()
        print('[幂等] 以下成员与当前 asset 不一致（首次运行正常；若已写入过请查原因）：')
        for h in drift:
            print('   %-20s %d -> %d 字节' % (h, len(members[h]), len(results[h])))
        if args.check:
            raise SystemExit('[中止] 非幂等')
    else:
        print()
        print('[幂等] 12 个成员与当前 asset 逐字节一致（已是固定点）')

    if not (args.write or args.check):
        print('\n（未指定 --check / --write，仅预览）')
        return 0
    if args.check:
        print('\n[--check] 未写入')
        return 0

    # 备份判据 = **内容**（不是"存在即跳过"）：目标与本步备份不同才刷新，
    # 否则 `.before_*` 会永远停在最早那次、失去"本步之前的回滚点"的作用。
    if not (BACKUP.exists() and arcbuild.same_file(BACKUP, RIO)):
        arcbuild.write_arc(arcbuild.read_raw(RIO), BACKUP)
        print('\n[备份] asset/Rio.arc -> %s' % BACKUP)

    out, replaced = [], []
    for name_bytes, data in arcbuild.read_raw(RIO):
        name = name_bytes.decode('utf-16-le')
        new = results.get(name.upper())
        if new is not None:
            replaced.append(name)
            data = new
        out.append((name_bytes, data))
    arcbuild.write_arc(out, RIO)
    print('[写入] 替换 %d 个成员：%s' % (len(replaced), sorted(replaced)))
    back = {n.decode('utf-16-le').upper(): v for n, v in arcbuild.read_raw(RIO)}
    for k, v in results.items():
        if back[k] != v:
            raise SystemExit('[失败] 回读不一致：%s' % k)
    count, size, _ = arcbuild.verify(RIO)
    print('[回读] 校验通过（%d 成员，%d 字节，无 padding）' % (count, size))
    return 0


if __name__ == '__main__':
    sys.exit(main())
