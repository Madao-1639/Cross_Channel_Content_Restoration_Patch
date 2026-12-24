# -*- coding: utf-8 -*-
"""结构写盘器：把「还原插入格」「删格」「名字框同步」「借用语音删除」落到 ws2 字节上。

**唯一调用方**是 `script/apply_text_map.py`（经 `tool.textplan` 算出计划后交给 `rebuild`）。
它原为 `script/insert_deleted_dialogues.py`，兼作独立脚本；那个入口早已废弃
（只写结构、不含表驱动的 lng 与名字框同步，单跑会把 asset 写回旧口径且不报错）—— 已删除。

## 插什么

**只有对话，两条一组**：

    15 <prefix> 00 00                              SetDisplayName（prefix 空 = 清框）
    14 <u16 id> 00 00 "char" 00 <text> 00 00       DisplayMessage

**不搬任何演出指令**（立绘 / BGM / 渐变 / CG 一律不插）——「不新增原版不存在的演出」
是项目铁律。`text` 取**源 WSC 的日文原文**（屏幕上的中文由 lng 覆写）。

## 池序号：重算，不顺延

`14` 的 `id` 与 `0f` 各条目的 `strid` 是**同一个「文件出现序」字符串池**
（见 [wsc_to_ws2_conversion.md](../doc/wsc_to_ws2_conversion.md)）。实测全库 363 个脚本都
严格等于「按出现序分配的池序号」，所以插入后**整体重算**即可 —— 比逐条 `+n` 简单，
也不会漏掉 `0f` 夹着的条目。

## 公开 API

- `rebuild(...)` —— 主入口：在 `plan` 指定的格后插 `15+14`、按 `drops` 删格、
  按 `vc` 同步名字框、按 `del2e`/`plan2e` 增删语音、按 `stage` 补随行演出
- `src_lines(stem)` / `src_voices(stem)` —— 源 WSC 的逐行正文 / 录音名
- `spk_lc(ccs_line)` / `LC` —— 说话人标记（`%LC<名>`）
"""
import struct
from pathlib import Path

from tool import arcbuild, portrait_map as PM, speaker, wsc, ws2, ws2disasm
from tool.wsc2ws2 import decrypt_wsc, portrait_entry_bytes

ROOT = Path(__file__).resolve().parent.parent
WSC_DIR = ROOT / 'resource' / 'corpus' / 'wsc'

# 中→英说话人名反查（从 `resource/speaker_map.json` 读，不再内联一份）
SPK2LC = speaker.zh_to_en()


LC = '%' + 'LC'      # 引擎的说话人标记：`%LC<英文名>` → 查 NameTable.txt 换中文


def cstr(s):
    """CP932 NUL 结尾串。

    ⚠️ **必须用 `cp932` 而不是 `shift_jis`**（2026-09-15 更正）：Python 的 `shift_jis`
    没有微软扩展，`U+FF5E`（全角波浪号 `～`）之类编码不了，会被 `errors='replace'`
    静默写成 `?` —— 实测源 WSC 的 `５００～９００円` 插进去变成了 `５００?９００円`。
    `cp932` 把 `U+FF5E` 映到 `0x8160`，与游戏一致；项目其它工具（`tool/wsc2ws2.py`）
    用的也是 `cp932`。
    """
    return s.encode('cp932', 'replace') + b'\x00'


def mk15(prefix):
    return b'\x15' + (cstr(prefix) if prefix else b'\x00') + b'\x00'


# `2e`（语音）的 22 字节恒定尾 —— 与 `tool/wsc2ws2.py` 的 `VOICE_TAIL` 同源，
# 布局见 `tool/ws2disasm._op_2e`。少写这 12/22 字节会让引擎把后续指令吃进参数里。
VOICE_TAIL = bytes(10) + b'\x0a\x00\x00\x65' + bytes(8)


def mk2e(fname):
    """造一条 `2e` 语音指令：`\\x2e\\x28` + 通道 + NUL + 文件名 + NUL + 22B 尾。

    通道名（`charMIK` 等）= `char` + 文件名前三字母 —— 这是 **Steam 自己的**语音命名规则
    （原生语料零反例；原版名如 `MSA005B1101` 不适用，那种要走查表）。
    """
    f = fname.upper()
    if not f.endswith('.OGG'):
        f += '.OGG'
    # ⚠️ 通道名**必须查表**，不能套「char + 前缀」：
    # 原版语音名前缀是**日文名首字母**（`MSA`=見里、`FYU`=冬子），而 Steam 通道名用英文名
    # （`charMIS`/`charTOU`）—— 不是同一字母序列。真值取两处：① **原生语料实测**的
    # 「前缀→通道」（25 条，见 `backup/Rio.arc` 自己的 `2e` 指令）；② 项目表
    # `resource/speaker_map.json`（经 `tool/speaker.py`）。**查不到报错**，不许静默回退。
    ch = _NATIVE_CHAN.get(f[:3]) or speaker.voice_channel().get(f[:3])
    if not ch:
        raise ValueError('语音 %s 的前缀 %s 在「原生实测」与「项目表」里都查不到通道'
                         '（resource/speaker_map.json）' % (f, f[:3]))
    return b'\x2e\x28' + cstr(ch) + cstr(f) + VOICE_TAIL


_NATIVE_CHAN = None


def native_channels():
    """原生语料实测的「语音名前缀 → 通道名」（从出货版 `backup/Rio.arc` 的 `2e` 指令取）。"""
    global _NATIVE_CHAN
    if _NATIVE_CHAN is None:
        out = {}
        p = ROOT / 'backup' / 'Rio.arc'
        if p.exists():
            for nb, data in arcbuild.read_raw(p):
                if not nb.decode('utf-16-le').upper().endswith('.WS2'):
                    continue
                for i in ws2disasm.disassemble(ws2.decode(data)):
                    if i.opcode == 0x2e:
                        fn = (i.fields.get('file') or '').upper()
                        if fn:
                            out.setdefault(fn[:3], i.fields.get('chan'))
        _NATIVE_CHAN = out
    return _NATIVE_CHAN


_NATIVE_CHAN = native_channels()


def mk14(did, text):
    return (b'\x14' + struct.pack('<H', did) + b'\x00\x00'
            + cstr('char') + cstr(text) + b'\x00')


def spk_lc(ccs_line):
    """CCS 行的 `[说话人]` 前缀 → **完整的 `%LC<英文名>` 标记**（无前缀或认不出 = 清框）。

    ⚠️ **必须带 `%LC`**（2026-09-15 更正）：引擎是拿 `%LC<名>` 去查 `NameTable.txt`
    换成中文的，**裸英文名不会被汉化**。原先这里只返回英文名、漏了 `%LC` ——
    实测 63 处还原格的名字框直接显示 `Taichi`／`Kiri`／`Misato`。
    """
    t = (ccs_line or '').strip()
    if not t.startswith('[') or ']' not in t:
        return ''
    lc = SPK2LC.get(t[1:t.index(']')])
    return (LC + lc) if lc else ''


def opt_strid_offsets(body):
    """`0f` 指令体内各条目 strid 的偏移（body[0]=0f、body[1]=count，之后是各条目）。

    条目格式（见 `ws2disasm._parse_choice_entries`）：
        <u16 strid> <text NUL> <u8 0> <u16 label> <jump>      jump = `07 name` | `06 <u32>`

    **注意 `_read_cstring` 返回的是「NUL 之后」的位置**（`end + 1`），所以下面算完
    text 的 NUL 要 +1；早先按「NUL 本身」算，整体差 1，回读时 `0f` 直接解析失败。
    """
    offs, p = [], 2
    for _ in range(body[1]):
        offs.append(p)
        e1 = body.index(b'\x00', p + 2) + 1          # 第一条 text 的 NUL 之后
        op = body[e1 + 3]                            # jump 操作码
        p = (body.index(b'\x00', e1 + 4) + 1) if op == 0x07 else (e1 + 3 + 5)
    return offs


def opt_jump_fixups(body):
    """`0f` 指令体内，各条目 `06 <u32>` 跳转字段的 **(body 内偏移, 旧目标)**。

    条目里的 `jump` 是 `07 <脚本名>`（脚本名，不随布局变）或 `06 <u32>`（**文件内绝对偏移**）。
    后者必须在插入后回写 —— 实测 `CCB0007` 的 3 个选项、`CCB2007` 的 2 个都是 `06`。
    """
    out, p = [], 2
    for _ in range(body[1]):
        e1 = body.index(b'\x00', p + 2) + 1          # 第一条 text 的 NUL 之后
        op = body[e1 + 3]                            # jump 操作码
        if op == 0x07:
            p = body.index(b'\x00', e1 + 4) + 1
        else:                                        # 0x06 <u32>
            out.append((e1 + 4, struct.unpack_from('<I', body, e1 + 4)[0]))
            p = e1 + 3 + 5
    return out


def eff_names(ins, skip=frozenset()):
    """每个占位（`14` 与 `0f` 条目各占一格）的**生效名字框**：其上最近一条 `15` 的前缀，
    到此为止没有任何 `15` 则为 `None`。`skip`（指令偏移集合）视为不存在。

    引擎只认「下一句之前最后一条 `15`」—— 这就是「生效」的含义（Steam 的写法是
    每句都发一条：有名字发 `%LC<名>`、旁白发空；两条相邻时后者胜）。
    """
    out, cur = [], None
    for x in ins:
        if x.offset in skip:
            continue
        if x.opcode == 0x15:
            cur = x.fields.get('prefix') or ''
        elif x.opcode == 0x14:
            out.append(cur)
        elif x.opcode == 0x0f:
            out.extend([cur] * len(x.fields['entries']))
    return out


def drop_units(ins, drops):
    """被删格要**一并移除**的指令偏移：各被删格的 `14` + 它的**设名/清框 `15`**。

    **守卫（2026-09-25 定）**：Steam 里两格之间有时只有一条 `15`（另一条被省略），
    单看位置认不出它属于哪一格。所以逐条试删：**只要会让任何存活格的「生效名字框」改变，
    那条 `15` 就留下**。⇒ 不变式：删完单元后，每个存活格的名字框与删前逐格相同。
    （一刀切地删「紧邻的两条 `15`」实测会打坏 14 个脚本的名字框，含一处换人。）
    """
    slot, s = {}, 0
    for x in ins:
        if x.opcode == 0x14:
            slot[x.offset] = s
            s += 1
        elif x.opcode == 0x0f:
            for _ in x.fields['entries']:
                slot[x.offset] = s
                s += 1
    kill = {x.offset for x in ins if x.opcode == 0x14 and slot.get(x.offset) in drops}
    idx = {x.offset: j for j, x in enumerate(ins)}
    cand = set()
    for o in kill:
        j = idx[o]
        for k in (j - 1, j + 1):
            if 0 <= k < len(ins) and ins[k].opcode == 0x15:
                cand.add(ins[k].offset)
    if not cand:
        return kill
    base = eff_names(ins, kill)
    keep = {o for o in cand if eff_names(ins, kill | {o}) != base}
    return kill | (cand - keep)


def rebuild(raw, ins, plan, drops=frozenset(), vc=None, del2e=frozenset(), plan2e=None,
            stage=None, cell_stage=None, cell_expect=None, insert_expect=None,
            pna_layers=None, seam_stage=None):
    """按 plan={占位序: [(prefix, text, zh), ...]} 在指定占位**之后**插入、
    按 drops={占位序} **删格**、按 `vc={占位序: 名}` **同步名字框**、按 `del2e={语音文件名}` **删语音**；
    并重算池序号与**文件内跳转**。

    - `stage={at_k: [字节…]}`：插入行随行原版演出（按 `plan[at_k]` 一一对应）。
    - `cell_stage={槽位: 字节}`：洞 2 单格补演出；`seam_stage={槽位: 字节}`：接缝增量演出
      （解析时传入本句宿主刚原生绑定的族集合，做整实体跳过 + 空批剔除）。
    - `cell_expect` / `insert_expect`：目标立绘快照（`[{'bit','fam','pna','x'}]`），由
      `_align_expect` 做最小扰动差量对账：只清注入残留槽、已在屏的同族不动、只补缺失族。
    - `pna_layers`：`{PNA名: 记录数}`，决定差量补绑的 `39` 帧号形态。
    """
    out = bytearray()
    remap = {}                      # 旧指令偏移 → 新输出偏移
    fix = []                        # (新输出里的绝对位置, 旧目标)
    pos, pool, si = 0, 0, 0
    buf15 = None                    # 尚未发出的最后一条 `15`
    buf_pfx = ''
    kill = drop_units(ins, drops) if drops else set()
    nxt = {ins[j].offset: ins[j + 1] for j in range(len(ins) - 1)}
    pna_layers = pna_layers or {}
    WARN = []
    pstate = PM.PortraitResolverState(warnings=WARN)
    snap = {}
    after_terminator = False
    pre_staged = set()

    def _targets_of(x):
        ts = []
        if x.opcode == 0x06:
            t = x.fields.get('target')
            if t:
                ts.append(t)
        elif x.opcode == 0x01 and x.fields.get('mode') != 0:
            for field in ('a', 'b'):
                v = x.fields.get(field) or 0
                if v:
                    ts.append(v)
        elif x.opcode == 0x0f:
            for e in (x.fields.get('entries') or []):
                if e.get('jump_op') == 6 and e.get('target'):
                    ts.append(e['target'])
        return ts

    def _active_families():
        return tuple(sorted(li.family for li in pstate.layers.values()))

    def _native_cell_fams():
        return {li.family for li in pstate.layers.values()
                if li.origin == 'native' and li.native_this_cell}

    def _set_mapping(bit, slot, fam):
        if bit is None:
            return
        pstate.srcmap[bit] = slot
        pstate.srcfam[bit] = fam
        pstate.owner[slot] = bit
        for b2, s2 in list(pstate.srcmap.items()):
            if s2 == slot and b2 != bit:
                pstate.srcmap.pop(b2, None)

    def _align_expect(tag, exp_slots, is_seam=False):
        """按需差量对账：只清注入残留槽、保护宿主原生槽、同族在屏 No-Op、仅补缺失族。"""
        if exp_slots is None:
            return
        items = []
        for e in exp_slots:
            if isinstance(e, dict):
                items.append({'bit': e.get('bit'),
                              'fam': (e.get('fam') or '').upper(),
                              'pna': e.get('pna') or '',
                              'x': float(e.get('x', 0.0))})
            else:
                items.append({'bit': None, 'fam': str(e).upper(),
                              'pna': '', 'x': 0.0})
        items.sort(key=lambda it: (it['bit'] is None, it['bit'] if it['bit'] is not None else 999))
        want_counts = {}
        for it in items:
            want_counts[it['fam']] = want_counts.get(it['fam'], 0) + 1

        # 1) 逐期望条目匹配当前在屏同族槽：优先本 bit 已映射槽，其次原生槽，再按槽号
        matched = {}
        used = set()
        for idx, it in enumerate(items):
            fam = it['fam']
            cand = [(slot, li) for slot, li in pstate.layers.items() if li.family == fam
                    and slot not in used]
            if not cand:
                continue
            bit = it['bit']
            cand.sort(key=lambda kv: (
                0 if (bit is not None and pstate.srcmap.get(bit) == kv[0]) else 1,
                0 if pstate.owner.get(kv[0]) in (None, bit) else 1,
                0 if kv[1].origin == 'native' else 1,
                int(kv[0][2:]) if kv[0][2:].isdigit() else 999))
            slot = cand[0][0]
            matched[idx] = slot
            used.add(slot)

        # 2) 只有**注入来源**且未被匹配的多余槽才清；原生槽绝不清理
        extra_slots = sorted(
            (slot for slot, li in pstate.layers.items()
             if slot not in used and li.origin == 'inj' and not li.native_this_cell),
            key=lambda s: int(s[2:]) if s[2:].isdigit() else 999)
        for slot in extra_slots:
            pstate.clear(slot)

        # 3) 同步保留在屏槽的原版位号映射
        for idx, slot in matched.items():
            it = items[idx]
            _set_mapping(it['bit'], slot, it['fam'])

        # 4) 仅对当前不在屏（未匹配）的期望条目差量补绑
        bind_chunks = []
        claimed = set(used)
        for idx, it in enumerate(items):
            if idx in matched:
                continue
            fam = it['fam']
            bit = it['bit']
            if bit is None:
                free = next((s for s in PM.ST_SLOTS if s not in pstate.layers), None)
                if free is None:
                    raise ValueError('立绘状态不符 @%s: 无空闲槽补绑 %s' % (tag, fam))
                target = free
            else:
                target, extras = pstate.resolve_bind(bit, fam)
                bad = [s for s in extras
                       if s in pstate.layers and pstate.layers[s].origin == 'inj'
                       and s not in claimed]
                for s in bad:
                    pstate.clear(s)
                    extra_slots.append(s)
            pna = it['pna']
            if not pna:
                raise ValueError('立绘状态不符 @%s: 快照缺少 PNA（%s）' % (tag, fam))
            bind_chunks.append(portrait_entry_bytes(target, pna, it['x'], pna_layers))
            if bit is None:
                pstate.bind(target, fam, origin='inj')
            else:
                pstate.note_after_bind(target, fam, bit)
            claimed.add(target)

        if extra_slots:
            extra_slots = sorted(set(extra_slots),
                                 key=lambda s: int(s[2:]) if s[2:].isdigit() else 999)
        if extra_slots or bind_chunks:
            clear_bytes = b''.join(b'\x37' + s.encode('ascii') + b'\x00'
                                   for s in extra_slots)
            fade = 0.5 if extra_slots else 0.3
            out.extend(b'\x64\x00' + clear_bytes + b''.join(bind_chunks)
                       + b'\x65\x00\x00\x00' + struct.pack('<f', fade) + bytes(6))

        # 5) 双不变式硬断言：不缺人 + 无注入残留
        got = {}
        inj = {}
        for slot, li in pstate.layers.items():
            got[li.family] = got.get(li.family, 0) + 1
            if li.origin == 'inj':
                inj[li.family] = inj.get(li.family, 0) + 1
        for fam in sorted(set(want_counts) | set(got) | set(inj)):
            w = want_counts.get(fam, 0)
            g = got.get(fam, 0)
            i = inj.get(fam, 0)
            if w > g:
                raise ValueError('立绘状态不符 @%s: 缺人 fam=%s 期望 %d 产物 %d'
                                 % (tag, fam, w, g))
            if i > w:
                raise ValueError('立绘状态不符 @%s: 注入残留 fam=%s 注入 %d 期望 %d'
                                 % (tag, fam, i, w))

    def _apply_cell_hooks(si_, tag, include_expect=True):
        if cell_stage and cell_stage.get(si_):
            out.extend(PM.resolve_stage_stream(cell_stage[si_], pstate))
        if seam_stage and seam_stage.get(si_):
            out.extend(PM.resolve_stage_stream(
                seam_stage[si_], pstate, frozen_fams=_native_cell_fams()))
        if include_expect and cell_expect and si_ in cell_expect:
            _align_expect(tag, cell_expect[si_], is_seam=True)

    def _has_15_before_next_14(idx_i):
        for j in range(idx_i + 1, len(ins)):
            if ins[j].offset in kill:
                continue
            op = ins[j].opcode
            if op == 0x14:
                return False
            if op == 0x15:
                return True
            if op in (0x07, 0xff):
                return True
        return False

    for idx_i, i in enumerate(ins):
        out += raw[pos:i.offset]
        pos = i.offset + i.size
        if i.offset in kill:
            if i.opcode == 0x14:
                si += 1
            continue
        # 控制流分支快照恢复：只在终结指令之后、且该偏移有快照时恢复（不覆盖顺序合流）
        if after_terminator and i.offset in snap:
            _ns = snap[i.offset].clone()
            _ns.warnings = WARN
            pstate = _ns
        # 遇到跳转指令时为尚无快照的目标记录当前状态
        if i.opcode in (0x01, 0x06, 0x0f):
            for _t in _targets_of(i):
                if _t not in snap:
                    snap[_t] = pstate.clone()
        # `plan[-1]` ⇒ 补在脚本最前（首格之前）
        if i.opcode == 0x14 and si == 0 and plan and -1 in plan:
            _st = (stage or {}).get(-1, [])
            _ie = (insert_expect or {}).get(-1)
            _last_pfx = None
            for _j, (prefix, text, _zh, *_v) in enumerate(plan[-1]):
                if _j < len(_st) and _st[_j]:
                    out.extend(PM.resolve_stage_stream(_st[_j], pstate))
                if _ie and _j < len(_ie) and _ie[_j] is not None:
                    _align_expect('insert k=-1#%d' % _j, _ie[_j])
                if _v and _v[0]:
                    out += mk2e(_v[0])
                out += mk15(prefix)
                out += mk14(pool, text)
                pool += 1
                _last_pfx = prefix
            if buf15 is None and _last_pfx != buf_pfx:
                out += mk15(buf_pfx)
        # 到了非 `15` 指令：先把缓冲的 `15` 发出（若下面那格要改名，先改）
        if i.opcode != 0x15 and buf15 is not None:
            if i.opcode == 0x14 and vc and si in vc:
                buf15 = mk15(vc[si]); buf_pfx = vc[si]
            out += buf15
            buf15 = None
        elif i.opcode == 0x14 and vc and si in vc:
            out += mk15(vc[si]); buf_pfx = vc[si]
        # 前导 0x0e 紧接 0x0f：0x0f 格的 stage/expect 必须在 0x0e 之前发出
        if i.opcode == 0x0e:
            _nx = nxt.get(i.offset)
            if _nx is not None and _nx.opcode == 0x0f:
                _has_hook = bool(
                    (cell_stage and cell_stage.get(si))
                    or (seam_stage and seam_stage.get(si))
                    or (cell_expect and si in cell_expect))
                if _has_hook:
                    _apply_cell_hooks(si, 'cell k=%d' % si)
                    pre_staged.add(_nx.offset)
        # 单格补演出 + 目标快照对齐（0x14 与 0x0f 格；前导 0x0e 已发出的跳过）
        if i.opcode in (0x14, 0x0f) and i.offset not in pre_staged:
            _apply_cell_hooks(si, 'cell k=%d' % si)
        # `plan2e={占位序: 文件名}` ⇒ 给该格补挂一条 `2e`（发在缓冲的 `15` 之前）
        if i.opcode == 0x14 and plan2e and si in plan2e and si not in drops:
            out += mk2e(plan2e[si])
        # 0x15：缓冲；执行流里先发上一条缓冲，再缓存当前
        if i.opcode == 0x15:
            if buf15 is not None:
                out += buf15
            remap[i.offset] = len(out)
            buf15 = bytes(raw[i.offset:pos])
            buf_pfx = i.fields.get('prefix') or ''
            after_terminator = False
            continue
        remap[i.offset] = len(out)
        # 跨块守卫放在 remap 之后 ⇒ 跳转落到该指令时也会执行守卫
        if i.opcode == 0x33:
            _s33 = (i.fields.get('slot') or '').lower()
            if _s33 == 'ev' and pstate.inj_bg:
                for _sb in sorted(pstate.inj_bg):
                    out += b'\x37' + _sb.encode('ascii') + b'\x00'
                pstate.inj_bg.clear()
            elif _s33 in pstate.inj_bg:
                pstate.inj_bg.discard(_s33)
        if i.opcode == 0x34:
            _s = PM._raw_slot(i)
            _f = (i.fields.get('file') or '')[:4].upper()
            for _s2, _li in sorted(pstate.layers.items()):
                if _li.family == _f and _s2 != _s and _li.origin == 'inj':
                    out += b'\x37' + _s2.encode('ascii') + b'\x00'
                    pstate.note_after_clear(_s2)
        if i.opcode == 0x2e and del2e and (i.fields.get('file') or '') in del2e:
            after_terminator = False
            continue
        body = bytearray(raw[i.offset:pos])
        new_at, at_key = [], None
        if i.opcode == 0x14:
            at_key = si
            struct.pack_into('<H', body, 1, pool)
            pool += 1
            new_at = plan.get(si, [])
            si += 1
        elif i.opcode == 0x0f:
            for off in opt_strid_offsets(body):
                struct.pack_into('<H', body, off, pool)
                pool += 1
            for boff, tgt in opt_jump_fixups(body):
                fix.append((len(out) + boff, tgt))
            si += len(i.fields['entries'])
            at_key = si - 1
            new_at = plan.get(at_key, [])
        elif i.opcode == 0x06:
            fix.append((len(out) + 1, i.fields.get('target')))
        elif i.opcode == 0x01 and i.fields.get('mode') != 0:
            for _field, _off in (('a', 8), ('b', 12)):
                _v = i.fields.get(_field) or 0
                if _v:
                    fix.append((len(out) + _off, _v))
        out += body
        if i.opcode == 0x34:
            _s = PM._raw_slot(i)
            pstate.note_native_bind(_s, (i.fields.get('file') or '')[:4].upper(),
                                    i.fields.get('file') or '')
        elif i.opcode == 0x37:
            pstate.note_native_clear(i.fields.get('name') or '')
        elif i.opcode == 0xc9:
            pstate.mark_c9(i.fields.get('name') or '')
        _st = (stage or {}).get(at_key, []) if at_key is not None else []
        _ie = (insert_expect or {}).get(at_key) if at_key is not None else None
        for _j, (prefix, text, _zh, *_v) in enumerate(new_at):
            if _j < len(_st) and _st[_j]:
                out.extend(PM.resolve_stage_stream(_st[_j], pstate))
            if _ie and _j < len(_ie) and _ie[_j] is not None:
                _align_expect('insert k=%s#%d' % (at_key, _j), _ie[_j])
            if _v and _v[0]:
                out += mk2e(_v[0])
            out += mk15(prefix)
            out += mk14(pool, text)
            pool += 1
        if new_at:
            _last_pfx = new_at[-1][0]
            if (not _has_15_before_next_14(idx_i)) and _last_pfx != buf_pfx:
                out += mk15(buf_pfx)
        if i.opcode in (0x14, 0x0f):
            pstate.end_cell()
        after_terminator = i.opcode in (0x06, 0x07, 0x0f, 0xff)

    if buf15 is not None:
        out += buf15
    out += raw[pos:]
    if WARN:
        raise ValueError('portrait placeholder unresolved: %s' % WARN[:5])
    bad = 0
    for o, tgt in fix:
        nt = remap.get(tgt)
        if nt is None:
            bad += 1
            continue
        struct.pack_into('<I', out, o, nt)
    if bad:
        print('   ⚠ %d 处文件内跳转的目标不是指令边界，未回写' % bad)
    return bytes(out)


def src_lines(stem):
    """源 WSC 的 {CCS 行号: 日文文本}。

    ⚠️ **映射是「对话序 + 1」，不是「`id` + 1」**（2026-09-15 实测更正）：
    `id` 在部分脚本里**有跳号**（`CCB2007` 的 id 走 0..110 而只有 109 条对话、
    `CCB0007` 走 0..162 而只有 160 条），拿 `id + 1` 当 CCS 行会整体错位 ——
    实测 `CCB2007` 会差 2 行（插入的日文变成前两句、与中文对不上）。
    改用对话序后在**全库 41,629 条上 100% 吻合**（逐条比日文正文，去掉 `[说话人]`
    包裹与控制符后逐字符相等）。

    `build_host_lng.py` 用的是 `id + 1`；它在 12 个宿主上实测正确（那些脚本的 id 恰好
    连续），但对有跳号的脚本会错 —— 见 `doc/localization.md`「匹配逻辑总览」。
    """
    p = WSC_DIR / (stem + '.WSC')
    if not p.exists():
        return {}
    raw = p.read_bytes()
    try:
        instrs = wsc.disassemble(raw)
    except Exception:
        instrs = wsc.disassemble(decrypt_wsc(raw))
    dlg = [i for i in instrs if i.opcode in (0x41, 0x42)]
    return {k + 1: i.fields.get('text', '') for k, i in enumerate(dlg)}


def src_voices(stem):
    """源 WSC 的 {CCS 行号: 原版录音名}（`0x23` 紧随其后那条对话）。

    行号口径与 `src_lines` 一致（对话序 + 1）。无录音的行不入表。
    """
    p = WSC_DIR / (stem + '.WSC')
    if not p.exists():
        return {}
    raw = p.read_bytes()
    try:
        instrs = wsc.disassemble(raw)
    except Exception:
        instrs = wsc.disassemble(decrypt_wsc(raw))
    out, pend, d = {}, None, 0
    for i in instrs:
        if i.opcode == 0x23:
            pend = (i.fields.get('name') or '').split('.')[0]
        elif i.opcode in (0x41, 0x42):
            if pend:
                out[d + 1] = pend.upper() + '.OGG'
                pend = None
            d += 1
    return out
