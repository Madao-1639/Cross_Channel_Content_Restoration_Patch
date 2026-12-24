# -*- coding: utf-8 -*-
"""生成 `resource/original_stage.json`：**原版每个「被插入的行」随行的画面演出指令**。

用途（洞 1）：文本表的 `insert`（242 段 / 1,095 行）原先只发 `15+14(+2e)` —— 名字框、
正文、语音齐，**原版随行的立绘 / 背景 / CG 没带入** ⇒ 出现「有台词的语音与名字框、
画面却是空屏或别人」。本表把这些行的原版画面演出补上。

做法：对每个插入行的**随行区间**（上一句对话结束 → 本句对话开始，与 `original_audio.json`
的「属于其后的那行」同一口径）跑 `tool.wsc2ws2.convert_range` —— **与就地插入用的是同一个
转换器**，所以坐标适配（`steam_x()`）、PNA/CG 改名、`39` 帧号形态全部一致。

**只保留画面与音频演出**：剔掉文本（`14`）、名字框（`15`）、语音（`2e`）、选项（`0e`/`0f`）、
跳转/出口（`06`/`07`/`ff`）—— 前四者由写盘器另行处理；**立绘/背景/CG/BGM/SE 全部保留**
（原版随行的音要跟着台词走；名字在原版 `Bgm.arc`/`Se.arc` 里都在）。

产出：顶层 `{ccs名: {行号: "十六进制字节"}}`（只含实际随行区间的行）+ 三个下划线键：
`_seam`（接缝增量字节，空则省略）、`_seam_expect`（全部接缝无条件登记的
`[{"bit","fam","pna","x"}]` 目标快照）、`_insert_expect`（插入格目标快照）。
行号口径与 CCS 一致（`行 = 对话序 + 1`）。
`CCA0030_EN` 的 `k=414..425` 单槽轮换段落有定点修正：接缝 415 只保留宿主原生族
`TCST`（见 `_SEAM_EXPECT_FAMILY_ONLY`），插入行 409 的 `TCSH` 位置由
`resource/portrait_position_overrides.json` 的 `when_row` 规则与宿主槽分离。
用法：`python script/build_original_stage.py`
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding='utf-8')

from tool import wsc                                    # noqa: E402
from tool import speaker as spk                         # noqa: E402
from tool import ws2disasm                              # noqa: E402
from tool import portrait_map as PM                      # noqa: E402
from tool.wsc2ws2 import (ConvertOptions, convert_range, decrypt_wsc,  # noqa: E402
                          _lead_code, scene_portrait_x, position_override, steam_x,
                          PORTRAIT_ATTRS, PORTRAIT_ATTRS_BY_LAYERS,
                          PORTRAIT_46_RESET, PORTRAIT_FADE, PORTRAIT_Y,
                          LAYER_ORDER, _f32)
from tool import rename_map as RN                       # noqa: E402
from tool import archprobe                              # noqa: E402

WSC = ROOT / 'resource' / 'corpus' / 'wsc'
OUT = ROOT / 'resource' / 'original_stage.json'
TM = ROOT / 'resource' / 'text_map.json'

# 剔掉：文本 / 名字框 / 语音 / 选项 / 跳转出口。
# BGM（`1e`/`1f` 及其曲目 id `0b`）与 SE（`28`）**保留** —— 原版随行的音也要跟着台词走；
# 名字在原版 `Bgm.arc`(26) / `Se.arc`(120) 里全部存在（实测插入行区间只涉 1 处 BGM、9 处 SE）。
DROP = {0x14, 0x15, 0x2e, 0x0e, 0x0f, 0x06, 0x07, 0xff}

# 定点修正：`CCA0030_EN` 的 `k=414..425` 是 Steam 宿主全程单槽 `st03 @ 0.0` 轮换的段落；
# 原版 `row 410..413` 是三人同框，但宿主骨架没有也无需为此重排原生格。接缝落在原生格 415
# 时只保留宿主本句原生绑定的 `TCST`，把前一条插入行带出的 `TCSH` 注入槽清掉，避免它成为
# 叠在 `st03` 上的僵尸槽（位置冲突另由 `resource/portrait_position_overrides.json` 分离）。
_SEAM_EXPECT_FAMILY_ONLY = {
    ('CCA0030_EN', '415'): {'TCST'},
}

# 洞 2 的 `curated_span` 默认只取说话人最后一条 `48`；若原版该行的演出还包含同场其他
# 立绘的位置调整（`a1`）或显隐，单条 48 会漏掉并把同场角色叠在宿主默认位置。
# `CCA0027` row89：原版是友贵（TCST0004A）与美希（TCYM0001A）同框，随后 `a1` 把
# 友贵移到 425、美希移到 50；改用「上一句结束→本句开始」的完整区间并只保留立绘事件。
_FULL_PORTRAIT_STAGE = {
    ('CCA0027', 89),
}

# 洞 2 若目标格的原版可见状态同时包含多角色（含在更早行加载、但当前 Steam 骨架完全
# 缺失的立绘），`curated_span` / 单条 `48` 都不足以重建，需要按原版当前可见快照整块生成。
# `CCC0026` row24：原版美希 `TCYM0041`（x362）与雾 `TCSK0001`（x0）同屏，随后 row26/28
# 只需更新美希表情；因此 row24 生成完整双人快照，row26/28 仍走普通随行区间。
_FULL_STATE_STAGE = {
    ('CCC0026', 24),
}


_WSC_CACHE = {}


def src_instrs(stem):
    if stem not in _WSC_CACHE:
        raw = (WSC / (stem + '.WSC')).read_bytes()
        try:
            _WSC_CACHE[stem] = wsc.disassemble(raw)
        except Exception:
            _WSC_CACHE[stem] = wsc.disassemble(decrypt_wsc(raw))
    return _WSC_CACHE[stem]


def _x_out(stem, row, name, x_raw):
    """原版最终 x -> WS2 `46.x`：场景覆盖 / 自动覆盖优先，否则 `steam_x()`。"""
    char = _lead_code(name)
    x_signed = x_raw - 0x10000 if x_raw >= 0x8000 else x_raw
    x_ov = scene_portrait_x(stem, char, x_signed, row)
    if x_ov is None:
        x_ov = position_override(stem, row, char)
    return x_ov if x_ov is not None else steam_x(x_raw)


def _snapshot_slots(slots, stem, row):
    """把 `rendered_slots_by_row` 的一格输出转成精简目标快照（带量化 x）。"""
    out = []
    for s in slots:
        out.append({'bit': s['bit'], 'fam': s['fam'], 'pna': s['pna'],
                    'x': _x_out(stem, row, s['name'], s['x_raw'])})
    return out


def _portrait_state_bytes(entries, stem, row, pna_layers):
    """把原版当前可见立绘快照生成为 symbolic WS2 立绘批次（供洞 2 整态补全）。"""
    chunks = []
    for s in entries:
        pna = s['pna']
        bit = s['bit']
        token = ('sq%02d' % bit).encode('ascii') + b'\x00'
        attrs = PORTRAIT_ATTRS_BY_LAYERS.get(pna_layers.get(pna.upper()), PORTRAIT_ATTRS)
        x_out = _x_out(stem, row, s['name'], s['x_raw'])
        chunks.append(b'\x34' + token + pna.encode('ascii') + b'\x00\x01\x01'
                      + b'\x39' + token + attrs
                      + LAYER_ORDER
                      + b'\x46' + token + PORTRAIT_46_RESET
                      + b'\x46' + token + b'\x00\x00\x00'
                      + _f32(x_out) + _f32(PORTRAIT_Y) + _f32(0.0) + _f32(0.0))
    if not chunks:
        return b''
    return (b'\x64\x00' + b''.join(chunks)
            + b'\x65\x00\x00\x00' + _f32(PORTRAIT_FADE) + bytes(6))


def span_of(ins, row):
    """第 `row` 行（1-based）的**随行区间** = [上一句结束, 本句开始)。

    与 `original_audio.json` 同一口径：紧邻在某句之前的演出指令属于**该句**。
    区间内没有指令时返回 None。
    """
    dlgs = [i for i in ins if i.opcode in (0x41, 0x42)]
    if not (1 <= row <= len(dlgs)):
        return None
    j = row - 1
    end = dlgs[j].offset
    start = (dlgs[j - 1].offset + dlgs[j - 1].size) if j > 0 else 0
    if start >= end:
        return None
    return start, end


def curated_span(ins, row, pna_prefix):
    """洞 2 的区间：**该说话人最后一次出图的那一条 `48` 本身**。

    洞 2 的成因与洞 1 不同：原版在这些行**没有再发 `48`** —— 那张立绘从更早某行起就一直挂在屏上、
    直到本行都没撤（如 `CCC4014` 的雾：r102 显示、此后六句「人殺し！」她一直在屏）。而 Steam 骨架
    在中途把她撤掉了。所以要补的不是「本行的随行区间」（那是空的），而是**把原版当时在屏的
    那张立绘重新摆上**。

    ⚠️ 只取那**一条 `48`**，**不要**取「它到本行」的整段：那一整段里夹着原版十几行的
    `4a` 等待与别的演出，照搬会把它们**全挤到本格之前**、打乱节奏。
    """
    dlgs = [i for i in ins if i.opcode in (0x41, 0x42)]
    if not (1 <= row <= len(dlgs)):
        return None
    end = dlgs[row - 1].offset
    for i in reversed([x for x in ins if x.opcode == 0x48 and x.offset < end]):
        if (i.fields.get('name') or '').upper().startswith(pna_prefix):
            return i.offset, i.offset + i.size
    return None


def _portrait_only(data):
    """接缝补丁只保留**立绘层**指令（34/39/46/37 占位符 + 批内 LAYER_ORDER），
    丢掉源区间里顺带转出的背景/BGM/SE/等待/蒙版 —— 那些由宿主原生行自行承担，
    不能因为补一条立绘清槽而重复播音频/盖骨架背景。"""
    out = bytearray()
    batch_open = None
    entries = []          # [(raw_bytes, is_trigger)]
    for i in _disasm(data):
        raw = data[i.offset:i.offset + i.size]
        op = i.opcode
        if op == 0x64:
            if batch_open is not None:
                # 前一批未闭合（异常）：只丢当前空壳
                batch_open, entries = raw, []
            else:
                batch_open, entries = raw, []
            continue
        if op in (0x65, 0x66):
            if batch_open is not None:
                trig = any(t for _r, t in entries)
                if trig:
                    out += batch_open
                    for r, _t in entries:
                        out += r
                    if op == 0x65:
                        out += raw
                    else:
                        # 66 本身是非立绘蒙版，已丢弃；用标准 65(0.5s,mode=0) 闭合批次
                        out += b'\x65\x00\x00\x00\x00\x00\x00\x3f' + bytes(6)
                batch_open, entries = None, []
            continue
        if batch_open is None:
            continue
        name = i.fields.get('name') or ''
        slot = i.fields.get('slot') or ''
        tag = i.fields.get('tag')
        full = (chr(tag) if isinstance(tag, int) and slot else '') + str(slot)
        trig = False
        if op == 0x34:
            trig = full.startswith('sq') and len(full) == 4
        elif op == 0x39:
            trig = name.startswith('sq') and len(name) == 4
        elif op == 0x46:
            trig = (name.startswith('sq') and len(name) == 4) or \
                   name.startswith('sm')
        elif op == 0x37:
            trig = name.startswith('sx') or name.startswith('sd')
        if trig:
            entries.append((raw, True))
        elif op == 0x04 and name == 'LAYER_ORDER':
            entries.append((raw, False))
    if batch_open is not None and any(t for _r, t in entries):
        out += batch_open
        for r, _t in entries:
            out += r
        out += b'\x65\x00\x00\x00\x00\x00\x00\x3f' + bytes(6)
    return bytes(out)


def main():
    tm = json.loads(TM.read_text(encoding='utf-8'))['scripts']
    rename, unresolved, _unchanged, _cg, conflicts = RN.build()
    if conflicts:
        raise SystemExit('CG 编号表有未入表项：%s' % conflicts[:5])
    if unresolved:
        raise SystemExit('有资源找不到出处（先跑 import_missing_voices）：%s' % unresolved[:5])
    inventory = archprobe.load_inventory()
    pna_layers = archprobe.load_pna_layers()
    # 立绘槽位：转换器发占位符，writer 按宿主实时图层状态解析（见 tool/portrait_map.py）
    # —— 立绘位号/可见性由原版精确状态机生成占位符，不猜宿主槽位。
    ccs_of = {k: s['ccs'] for k, s in tm.items()}

    out = {}
    # 需要补演出的行 → 区间 (a, b)。**两类来源、两种区间算法**：
    #   洞 1：text_map 的 `insert` 行 ⇒ **随行区间**（上一句结束 → 本句开始）；原版在这些行**重新出图**。
    #   洞 2：顶层覆盖层登记的行 ⇒ **该说话人最后一次出图 → 本行**（见 `curated_span`）。
    spans = {}
    insert_row_keys = set()                      # (ccs, row) 真正来自 insert 块的行
    pna = spk.pna_prefix()                       # {en: 立绘前四字符}
    ja2en = spk.ja_to_en()

    for _sk in sorted(tm):
        sc = tm[_sk]
        rows = [r for it in sc['items'] if it['op'] == 'insert'
                for r in range(it['src_rows'][0], it['src_rows'][1] + 1)]
        if not rows:
            continue
        ins = src_instrs(sc['ccs'])
        for r in rows:
            insert_row_keys.add((sc['ccs'], r))
            s = span_of(ins, r)
            if s:
                spans.setdefault(sc['ccs'], {})[r] = s

    STG = ROOT / 'resource' / 'text_map_stage.json'
    if STG.exists():
        for stem, per in json.loads(STG.read_text(encoding='utf-8')).items():
            ccs = ccs_of.get(stem)
            if not ccs:
                continue                             # 以 `_` 开头的说明键自然落这里
            ins = src_instrs(ccs)
            dlgs = [i for i in ins if i.opcode in (0x41, 0x42)]
            for row in (int(r) for r in per.values()):
                if not (1 <= row <= len(dlgs)):
                    continue
                if (ccs, row) in _FULL_STATE_STAGE:
                    continue
                if (ccs, row) in _FULL_PORTRAIT_STAGE:
                    s = span_of(ins, row)
                else:
                    g = dlgs[row - 1]
                    ja = ''
                    if g.opcode == 0x42:
                        o = g.operands
                        e = o.index(0, 5)
                        ja = o[5:e].decode('cp932', 'replace')
                    pre = pna.get(ja2en.get(ja, ''), '')
                    s = curated_span(ins, row, pre) if pre else None
                if s:
                    spans.setdefault(ccs, {})[row] = s

    # **出口接缝**：每个 `insert` 块结束后，到下一个最终显示格之间，原版 WSC 在该区间里的
    # 演出事件（典型：访客进场时 `49` 隐藏前一块留下的立绘）不会出现在 `spans` 里，因为
    # 下一行是 Steam 保留下来的原生格、不走 insert。把这段原版区间转出，作为 `_seam` 挂到
    # 下一个格的 `cell_stage`（写盘器在骨架原批之后、该格 `14` 之前发）。
    seam_ranges = {}
    for _sk in sorted(tm):
        sc = tm[_sk]
        ccs = sc['ccs']
        items = sc['items']
        for idx, it in enumerate(items):
            if it.get('op') != 'insert':
                continue
            b_row = it['src_rows'][1]
            nk = None
            for it2 in items[idx + 1:]:
                if it2.get('op') == 'drop':
                    continue
                kk = it2.get('k')
                if isinstance(kk, list):
                    if kk:
                        nk = kk[0]
                        break
                elif isinstance(kk, int):
                    nk = kk
                    break
            if nk is None:
                continue
            r_next = None
            for it2 in items[idx + 1:]:
                if it2.get('op') != 'ccs':
                    continue
                if 'row' in it2:
                    if it2['row'] > b_row:
                        r_next = it2['row']
                        break
                else:
                    kk = it2['k']
                    r0 = it2['row0']
                    r1 = r0 + kk[1] - kk[0]
                    if r1 > b_row:
                        r_next = r0 if r0 > b_row else b_row + 1
                        break
            if r_next is None:
                continue
            ins = src_instrs(ccs)
            dl = [i for i in ins if i.opcode in (0x41, 0x42)]
            if not (1 <= b_row <= len(dl) and 1 <= r_next <= len(dl)):
                continue
            a_off = dl[b_row - 1].offset + dl[b_row - 1].size
            b_off = dl[r_next - 1].offset
            # 即使区间的原版事件为空也必须登记接缝：Steam 骨架可能在该原生格前
            # 自己发 `37 *`/换槽，而原版状态是延续的；登记后由下面写精简目标快照
            # （`_seam_expect`），由写盘器做最小扰动差量对账与硬断言，既补回缺失
            # 也清掉注入残留槽。
            seam_ranges.setdefault((ccs, _sk, nk), []).append((a_off, b_off, r_next))

    # 这些行**不在 `tool/rename_map` 的覆盖面内**（它只扫 12 宿主的切片区间）⇒
    # 按同一条规则（档位 0 → 1）本地补全立绘改名；目标不存在就不入表，
    # 转换器 `emit_portrait_block` 会跳过它（绝不产出悬空引用）。
    _snap_ccs = set(spans) | {c for c, _r in insert_row_keys} | \
        {c for c, _sk, _nk in seam_ranges} | {c for c, _r in _FULL_STATE_STAGE}
    for ccs in sorted(_snap_ccs):
        for i in src_instrs(ccs):
            if i.opcode != 0x48:
                continue
            nm = (i.fields.get('name') or '').upper()
            t = RN.portrait_target(nm, inventory)
            if t:
                rename[nm] = t

    _snap_cache = {}

    def _rows_snap(ccs):
        if ccs not in _snap_cache:
            _snap_cache[ccs] = PM.rendered_slots_by_row(
                src_instrs(ccs), rename, inventory)
        return _snap_cache[ccs]

    _direct_stage = {}
    for _ccs, _row in sorted(_FULL_STATE_STAGE):
        _snaps = _rows_snap(_ccs)
        if 1 <= _row <= len(_snaps):
            _direct_stage[(_ccs, _row)] = _portrait_state_bytes(
                _snaps[_row - 1], _ccs, _row, pna_layers)

    _insert_by_ccs = {}
    for _ccs, _r in insert_row_keys:
        _insert_by_ccs.setdefault(_ccs, set()).add(_r)
    _ccs_list = sorted(set(spans) | set(_insert_by_ccs) | {c for c, _r in _direct_stage})
    for ccs in _ccs_list:
        per = spans.get(ccs, {})
        src = (WSC / (ccs + '.WSC')).read_bytes()
        ins = src_instrs(ccs)
        acc = {}
        _rows = sorted(set(per) | _insert_by_ccs.get(ccs, set())
                       | {r for c, r in _direct_stage if c == ccs})
        for row in _rows:
            keep = _direct_stage.get((ccs, row), b'')
            if row in per and not keep:
                a, b = per[row]
                opts = ConvertOptions(slice_mode=True, pool_start=0, rename_map=rename,
                                      available=inventory, pna_layers=pna_layers,
                                      slot_context=ins,
                                      symbolic_clear_style='family')
                data, _rep = convert_range(src, ccs, opts, start_offset=a, end_offset=b)
                if (ccs, row) in _FULL_PORTRAIT_STAGE:
                    keep = _portrait_only(data)
                else:
                    keep = b''.join(data[i.offset:i.offset + i.size]
                                    for i in _disasm(data) if i.opcode not in DROP)
            if keep:
                acc[str(row)] = keep.hex()
        if acc:
            out.setdefault(ccs, {}).update(acc)

    seam_out = {}
    seam_expect = {}
    for (ccs, stem, nk), rlist in sorted(seam_ranges.items()):
        src = (WSC / (ccs + '.WSC')).read_bytes()
        ins = src_instrs(ccs)
        chunks = []
        for a, b, r_next in rlist:
            if a >= b:
                continue
            opts = ConvertOptions(slice_mode=True, pool_start=0, rename_map=rename,
                                  available=inventory, pna_layers=pna_layers,
                                  slot_context=ins, symbolic_clear_style='family')
            data, _rep = convert_range(src, ccs, opts, start_offset=a, end_offset=b)
            chunks.append(_portrait_only(data))
        keep = b''.join(chunks)
        r_expect = rlist[-1][2]
        snaps = _rows_snap(ccs)
        exp_snap = []
        if 1 <= r_expect <= len(snaps):
            exp_snap = _snapshot_slots(snaps[r_expect - 1], ccs, r_expect)
        _only = _SEAM_EXPECT_FAMILY_ONLY.get((stem, str(nk)))
        if _only is not None:
            exp_snap = [s for s in exp_snap if s['fam'] in _only]
        if keep:
            seam_out.setdefault(stem, {})[str(nk)] = keep.hex()
        seam_expect.setdefault(stem, {})[str(nk)] = exp_snap
    # 插入行目标状态（只记**可渲染**的立绘快照；目标 PNA 缺失的变体按设计跳过，不计入期望）
    insert_expect = {}
    for _sk in sorted(tm):
        sc = tm[_sk]
        ccs = sc['ccs']
        snaps = _rows_snap(ccs)
        per = {}
        for it in sc['items']:
            if it.get('op') == 'insert':
                a, b = it['src_rows']
                vals = []
                for r in range(a, b + 1):
                    slots = snaps[r - 1] if 1 <= r <= len(snaps) else []
                    vals.append(_snapshot_slots(slots, ccs, r))
                per.setdefault(str(it['at_k']), []).extend(vals)
            elif it.get('op') == 'split':
                n = len(it.get('at') or [])
                if n:
                    per.setdefault(str(it['k']), []).extend([None] * n)
        if per:
            insert_expect[_sk] = per

    # 幂等 + **字节确定**：内容相同就不写盘；写盘用显式 LF 字节（`write_text` 在 Windows
    # 会把 `\n` 转成 `\r\n`，于是同一份内容在不同机器/不同历史上会得到不同字节 ⇒ 不可复现）。
    # 此前无条件重写 ⇒ 每跑一次都刷新 mtime，把"本轮产物是否真的变了"这条线索抹掉
    # （复核 A8 正好踩在这个坑上：未先快照就跑生成器，覆盖了负责人构建时的那份）。
    blob = json.dumps({'_说明': __doc__.split('产出')[0].strip(),
                       '_seam': seam_out, '_seam_expect': seam_expect,
                       '_insert_expect': insert_expect, **out},
                      ensure_ascii=False, indent=0).encode('utf-8')
    if OUT.exists() and OUT.read_bytes() == blob:
        print('（%s 内容未变，不重写）' % OUT.relative_to(ROOT))
    else:
        OUT.write_bytes(blob)
    n_scr = len(out)
    n_row = sum(len(v) for v in out.values())
    n_bytes = sum(len(h) // 2 for v in out.values() for h in v.values())
    n_seam = sum(len(v) for v in seam_out.values())
    print('写出 %s：%d 个脚本、%d 行带画面演出、接缝 %d 处、共 %d 字节'
          % (OUT.relative_to(ROOT), n_scr, n_row, n_seam, n_bytes))


def _disasm(data):
    # `convert_range` 返回的是**未混淆**（plain）字节 —— 不要再走 `ws2.decode`（那会二次 rot6）
    from tool import ws2disasm
    return ws2disasm.disassemble(data)


if __name__ == '__main__':
    sys.exit(main())
