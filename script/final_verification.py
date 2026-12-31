"""Full acceptance verification for the built patch in asset/.

Checks: Arc integrity (no padding), call-chain completeness, resource
classification rules, resource pairing, and rebuild idempotency (SHA256
stability).
"""
import collections
import hashlib
import json
import re
import shutil
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from tool import (archprobe, arcbuild, layers, lng as lngmod, luac53, peres,  # noqa: E402
                  pna, portrait_map as PM, ptf, script_bugfix, ttfnames, ws2,
                  ws2disasm)

# 控制台按 UTF-8 输出（与流水线里其余脚本一致）。缺这一句时，**失败消息里任何 GBK 编不出的字符
# 都会在 `print` 处抛 UnicodeEncodeError、把整套验收中止** —— 而失败消息恰恰是带 `−`/`⇒` 那些。
# 2026-09-25 实测：`check_insert_counts` 第一次真的走到 `fail()` 时就这么崩了（见 doc/lessons-learned.md「闸的通用要求」）。
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

ASSET = Path('asset')
STEAM_RIO = {m[0].decode('utf-16le'): m[1]
             for m in arcbuild.read_raw(Path('backup/Rio.arc'))}
STEAM_IDX = {k.upper(): v for k, v in STEAM_RIO.items()}

# 就地插入接线（见 doc/call-chain.md）：源 WSC 的删除区间直接插进宿主脚本，
# **不引入任何独立还原脚本、不增加跳转**。宿主保留 Steam 原档的出口，
# 所以这里的判据就是「宿主的出口集合 == Steam 原档的出口集合」。
# 12 个宿主全部没有 `06` / `01` / `0f` 绝对偏移，插入不破坏指针；
# `01` 的 `a`/`b`（文件内偏移）在重排脚本后必须重算（写盘器 / 切片重定基）。
HOSTS_INLINE = ['CCA0025C_en.ws2', 'CCB1014C_en.ws2', 'CCB2013_en.ws2', 'CCB2101_en.ws2',
                'CCC0000_en.ws2', 'CCC3027_en.ws2', 'CCC4022_en.ws2', 'CCD0022A_en.ws2',
                'CCD1001B_en.ws2', 'CCD4003A_en.ws2', 'CCD5001A_en.ws2', 'CCD5001B_en.ws2']
# 每个宿主的对话数（`14` 条数）。逐值由 script/audit/audit_inline.py 与源 CCS 对位核对，
# 要求「恰好一次、无缺失、无重复、无倒序」。
# 宿主对话数（`14` 条数）现由 `script/apply_text_map.py` 按 `resource/text_map.json` 一次产出：
# 还原插入（`insert`）增格、`drop` 减格、同一行的拆分记为 `span`（**不**增格）。
# （早期的 `script/realign_lng_to_ws2.py` 会为「CCS 有一行以 `%` 开头」插 `15`+`14`，
#  已于 2026-09-22 废弃 —— 实测它不改任何脚本、贡献为 0。）
INLINE_DIALOGUES = {
    'CCA0025C_en.ws2': 573, 'CCB1014C_en.ws2': 572, 'CCB2013_en.ws2': 547,
    'CCB2101_en.ws2': 237, 'CCC0000_en.ws2': 384, 'CCC3027_en.ws2': 809,
    'CCC4022_en.ws2': 615, 'CCD0022A_en.ws2': 359, 'CCD1001B_en.ws2': 906,
    'CCD4003A_en.ws2': 948, 'CCD5001A_en.ws2': 1112, 'CCD5001B_en.ws2': 352,
    # ⚠️ 上列 12 个值**必须等于 `resource/text_map.json` 各宿主的 `n_final`**（每次表加了
    # 插入段或删格都要同步）。2026-09-20 起已把「对话数 == 表 n_final」交给哨兵
    # `verify_text_map.py` 做机械断言 —— 这里的硬编码是**独立**的第二道，别让它过期。
}

failures = []
passes = 0


def ok(msg):
    global passes
    passes += 1
    print('[OK] %s' % msg)


def fail(msg):
    failures.append(msg)
    print('[FAIL] %s' % msg)


def name_of(entry):
    return entry[0].decode('utf-16le')


def load_arc(path):
    """读归档；`asset/<归档>` 自动按**两层**合并（语言包按成员覆盖根目录）。"""
    p = Path(path)
    if p.parent == ASSET:
        return {name_of(m): m[1] for m in layers.effective(p.name)}
    return {name_of(m): m[1] for m in arcbuild.read_raw(path)}


def check_arc_integrity():
    print('\n== Arc integrity (外挂交付件 + 语言包) ==')
    root_arcs = ['PChip.arc', 'PGraphic.arc', 'PVoice.arc', 'Rio.arc', 'Script.arc']
    pack_arcs = ['Rio.arc', 'Fonts.arc', 'Graphic.arc', 'Script.arc', 'SysGraphic.arc']
    for f in root_arcs:
        path = ASSET / f
        if not path.exists():
            fail('根层交付件缺失: asset/%s' % f)
            continue
        try:
            count, size, _end = arcbuild.verify(path)
            ok('asset/%s verified (%d members, %d bytes, no padding)' % (f, count, size))
        except Exception as e:
            fail('asset/%s failed verify(): %s' % (f, e))
    for f in pack_arcs:
        path = layers.pack_arc(f)
        if not path.exists():
            fail('语言包交付件缺失: asset/zh-CN/%s' % f)
            continue
        try:
            count, size, _end = arcbuild.verify(path)
            ok('asset/zh-CN/%s verified (%d members, %d bytes, no padding)' % (f, count, size))
        except Exception as e:
            fail('asset/zh-CN/%s failed verify(): %s' % (f, e))


def check_call_chain(rio):
    print('\n== Call chain ==')
    names_upper = {n.upper(): n for n in rio.keys()}

    for name, data in rio.items():
        if not name.upper().endswith('.WS2'):
            continue
        stem = name.upper()[:-4]
        steam = STEAM_IDX.get(name.upper())
        if steam is None:
            continue
        now = [i.fields.get('name') for i in ws2disasm.disassemble(ws2.decode(data))
               if i.opcode == 0x07]
        was = [i.fields.get('name') for i in ws2disasm.disassemble(ws2.decode(steam))
               if i.opcode == 0x07]
        if stem in {h.upper()[:-4] for h in HOSTS_INLINE}:
            if now != was:
                fail('%s 出口与 Steam 原档不一致：%s != %s' % (name, now, was))
            else:
                ok('%s 出口保持 Steam 原档 %s' % (name, now))
        elif now != was and name.upper() not in STEAM_IDX:
            fail('%s 是 Steam 原档没有的脚本，其出口不该被改动' % name)

    for entry in HOSTS_INLINE:
        h_ws2 = entry.upper()
        if h_ws2 not in names_upper:
            fail('宿主脚本缺失: %s' % h_ws2)
            continue
        jumps = [i.fields.get('name') for i in
                 ws2disasm.disassemble(ws2.decode(rio[names_upper[h_ws2]])) if i.opcode == 0x07]
        for tgt in jumps:
            if (tgt + '.ws2').upper() not in names_upper:
                fail('跳转目标缺失: %s.ws2' % tgt)


def check_inline_splice(rio):
    """就地插入接线的回归守卫（doc/call-chain.md「就地插入 + 首尾合并」）。"""
    print('\n== Inline splice ==')
    idx = {k.upper(): v for k, v in rio.items()}
    for name, expect in sorted(INLINE_DIALOGUES.items()):
        data = idx.get(name.upper())
        if data is None:
            fail('script missing: %s' % name)
            continue
        ins = ws2disasm.disassemble(ws2.decode(data))
        dlgs = [i for i in ins if i.opcode == 0x14]
        ids = [i.fields['id'] for i in dlgs]
        if ids != list(range(len(ids))):
            fail('%s 对话 id 不连续（`14` 的 id = 字符串池出现序）' % name)
            continue
        if sum(i.size for i in ins) != len(ws2.decode(data)):
            fail('%s 指令解析不完整' % name)
            continue
        if len(dlgs) != expect:
            fail('%s 对话数 %d != 预期 %d' % (name, len(dlgs), expect))
            continue
        lng_name = name[:-4] + '.lng'
        lng_members = [k for k in rio if k.upper() == lng_name.upper()]
        if not lng_members:
            fail('%s 缺少配套 lng' % name)
            continue
        from tool import lng as lngmod
        entries = lngmod.parse_lng(rio[lng_members[0]])
        if len(entries) != len(dlgs):
            fail('%s lng %d 条 != 对话 %d 条' % (name, len(entries), len(dlgs)))
            continue
        ok('%s: %d 句对话 / %d 条 lng，id 连续' % (name, len(dlgs), len(entries)))

    cc = ws2disasm.disassemble(ws2.decode(idx['CCC0000_EN.WS2']))
    for i in (x for x in cc if x.opcode == 0x01 and x.fields.get('mode') == 0x85):
        tgt = next((y.fields.get('name') for y in cc if y.offset == i.fields['b']), None)
        if tgt is None:
            fail('CCC0000_en var-133 第二出口偏移 %d 未指向指令' % i.fields['b'])
        else:
            ok('CCC0000_en var-133 第二出口指向 %s' % tgt)

    # `01` 的外部偏移（`a` 指令内 +8 / `b` 指令内 +12）必须落在指令首字节（0 = 无此目标）。
    # **按 opcode 定义、与 `mode` 无关**（见 doc/engine-mechanics.md「场景出口与条件双出口」）。
    # 这一条覆盖全库：重排脚本字节（汉化/还原插入删格）后漏重算，引擎就会跳到指令中间。
    n_off, bad_off = 0, []
    for _sname in sorted(k for k in idx if k.endswith('.WS2')):
        _sins = ws2disasm.disassemble(ws2.decode(idx[_sname]))
        _sstarts = {_x.offset for _x in _sins}
        for _x in (_y for _y in _sins if _y.opcode == 0x01 and _y.fields.get('mode') != 0):
            for _field in ('a', 'b'):
                _v = _x.fields.get(_field) or 0
                if not _v:
                    continue
                n_off += 1
                if _v not in _sstarts:
                    bad_off.append('%s @0x%x %s=%d' % (_sname, _x.offset, _field, _v))
    if n_off == 0:
        fail('`01` 外部偏移检查数为 0（闸空转）')
    elif bad_off:
        for _b in bad_off[:10]:
            fail('`01` 外部偏移未指向指令：%s' % _b)
        if len(bad_off) > 10:
            fail('（另有 %d 处未列出）' % (len(bad_off) - 10))
    else:
        ok('`01` 的 a/b 外部偏移 %d 处全部指向指令首字节' % n_off)


def check_lng_pairing(rio):
    print('\n== LNG pairing ==')
    idx = {k.upper(): v for k, v in rio.items()}
    bad = []
    for name in sorted(k for k in rio if k.upper().endswith('.WS2')):
        ins = ws2disasm.disassemble(ws2.decode(rio[name]))
        n_dlg = sum(1 for i in ins if i.opcode == 0x14)
        n_opt = sum(i.fields['count'] for i in ins if i.opcode == 0x0f)
        # lng 是位置对应的：第 N 条 ↔ 第 N 个 `14`；选项文本也占池槽位
        # （见 doc/localization.md「位置对应」）
        expect = n_dlg + n_opt
        lng_name = name[:-4] + '.lng'
        data = idx.get(lng_name.upper())
        if expect == 0:
            if data is not None:
                bad.append('%s 无文本却有 lng' % name)
            continue
        if data is None:
            bad.append('%s 缺配套 lng' % name)
            continue
        n = len(lngmod.parse_lng(data))
        if n != expect:
            bad.append('%s lng %d 条 != 对话 %d + 选项 %d' % (name, n, n_dlg, n_opt))
    # 就地插入的 12 个宿主是本项目产出的，必须严格通过；
    # 其余是表外 lng 遗留的已知债务（待语义复审），只报告不判失败。
    host_bad = [b for b in bad if b.split()[0].upper() in
                {h.upper() for h in HOSTS_INLINE}]
    debt = [b for b in bad if b not in host_bad]
    if host_bad:
        fail('本项目产出的宿主 lng 配对异常 %d 处：%s' % (len(host_bad), host_bad[:8]))
    else:
        ok('12 个就地插入宿主的 lng 条数 == `14` 条数 + `0f` 条目数')
    if debt:
        print('[债务] 表外 lng 条数不符 %d 处（待语义复审）：%s'
              % (len(debt), debt[:8]))


def check_ccb2017_branch(rio):
    """`CCB2017_EN` 的选项分支（本项目**唯一**的「新增跳转」例外，见 doc/call-chain.md）。

    形状：`k=30` 之后 = 提示句 `14`（旁白、尾 `%K`）+ `0e`(2 条目) + `0f`(2)
    + 清框格 B `14 '%P'` + 孤岛(18 行) + `06` → 回 `k=80` + 清框格 A `14 '%P'`；
    条目 A → 清框格 A、条目 B → 清框格 B（提示句尾 `%K` 只留框，选完必须清框 ——
    原生每条分支的落点都是纯标记 `%P`）。
    本闸是它**唯一的机械守卫**：提示句形态、两张清框格（形态/位置/无前导 `15`）、落点、
    条目形态、孤岛行数与源行对位、尾表。
    """
    print('\n== CCB2017 branch ==')
    import re as _re

    from tool import lng as lngmod
    from tool import writer as W

    idx = {k.upper(): v for k, v in rio.items()}
    name = 'CCB2017_EN.WS2'
    data = idx.get(name)
    if data is None:
        fail('script missing: %s' % name)
        return
    plain = ws2.decode(data)
    ins = ws2disasm.disassemble(plain)
    if sum(i.size for i in ins) != len(plain):
        fail('%s 指令解析不完整' % name)
        return
    starts = {i.offset: i for i in ins}
    dlgs = [i for i in ins if i.opcode == 0x14]
    chooses = [i for i in ins if i.opcode == 0x0f]
    if len(chooses) != 1 or chooses[0].fields['count'] != 2:
        fail('%s：应恰有 1 张 `0f` / 2 个条目，实测 %d 张' % (name, len(chooses)))
        return
    ch = chooses[0]
    j = ins.index(ch)
    if ins[j - 1].opcode != 0x0e or ins[j - 1].fields.get('form') != 'choice-hdr':
        fail('%s：`0f` 之前不是选项头 `0e`' % name)
        return
    # 选项头的**前一条**必须是指示句 `14`（旁白、尾 `%K` 留框）—— 原生惯例（56 处选项里 42 处旁白、45 处尾 `%K`）
    if ins[j - 2].opcode != 0x14:
        fail('%s：`0e` 之前不是提示句 `14`（实测 %s）'
             % (name, ws2disasm.opcode_name(ins[j - 2].opcode)))
        return
    ptxt = ins[j - 2].fields.get('text') or ''
    if not ptxt.endswith('%K') or ptxt.endswith('%K%P'):
        fail('%s：提示句尾标记应为 `%%K`（不带 `%%P`），实测 %r' % (name, ptxt[-8:]))
        return
    if ins[j - 3].opcode == 0x15 and (ins[j - 3].fields.get('prefix') or '') != '':
        fail('%s：提示句应为旁白（其前一条 `15` 应空前缀），实测 %r'
             % (name, ins[j - 3].fields.get('prefix')))
        return
    ents = ch.fields['entries']
    if [e['label'] for e in ents] != [11, 12] or any(e['jump_op'] != 6 for e in ents):
        fail('%s：条目 label/jump 形态异常 %s'
             % (name, [(e['label'], e['jump_op']) for e in ents]))
        return
    miss = [e.get('target') for e in ents if e.get('target') not in starts]
    if miss:
        fail('%s：条目 jump 目标 %s 不落在指令首字节' % (name, miss))
        return
    # 两个落点：A/B 都是**清框格 `14 '%P'`**（提示句尾只 `%K` 留框 ⇒ 选完必须清框；
    # 原生落点的主导惯例是先执行一张纯标记 `14 "%P"`：跨文件 89/95 条、文件内 25/32 条如此）。
    # ⚠️ 文件顺序是「`k=0..30` → 提示句 → 清框格 B → 孤岛 18 行 → `06` → 清框格 A → `k=31..`」
    #    ⇒ `dlgs[31]` 是提示句、`dlgs[32]` 是清框格 B、`dlgs[33..50]` 是孤岛、
    #    `dlgs[51]` 是清框格 A、`dlgs[52]` 才是 `k=31`（与 `k=80` 同理）。
    tgt_a, tgt_b = ents[0]['target'], ents[1]['target']
    PROMPT, CLEAR_B, ISLAND0, N_ISL = 31, 32, 33, 18
    CLEAR_A = ISLAND0 + N_ISL
    K31 = CLEAR_A + 1
    k31_off = dlgs[K31].offset
    for _tag, _off in (('B', tgt_b), ('A', tgt_a)):
        _x = starts.get(_off)
        if _x is None or _x.opcode != 0x14 or (_x.fields.get('text') or '') != '%P':
            fail('%s：条目 %s 的落点 %s 不是清框格 `14 \'%%P\'`' % (name, _tag, _off))
            return
        if ins[ins.index(_x) - 1].opcode == 0x15:
            fail('%s：清框格 %s @%s 前不应有 `15`（原生纯标记格不带设名/清框）'
                 % (name, _tag, _off))
            return
    nx_a = ins[ins.index(starts[tgt_a]) + 1]
    if (not (len(dlgs) > K31)
            or dlgs[PROMPT].offset != ins[j - 2].offset
            or dlgs[CLEAR_B].offset != tgt_b
            or dlgs[CLEAR_A].offset != tgt_a
            or nx_a.opcode != 0x15 or nx_a.offset + nx_a.size != k31_off):
        fail('%s：清框格/提示句的位置与槽位序不符（tgt_a=%s tgt_b=%s）'
             % (name, tgt_a, tgt_b))
        return
    # 孤岛正文：清框格 B 与清框格 A **之间**连续 18 条 `14`，且其间无 `0f`
    body = [i for i in ins if tgt_b < i.offset < tgt_a]
    island_dlgs = [i for i in body if i.opcode == 0x14]
    if len(island_dlgs) != 18 or any(i.opcode == 0x0f for i in body):
        fail('%s：孤岛区间 %s..%s 含 %d 行对话（应 18）'
             % (name, tgt_b, tgt_a, len(island_dlgs)))
        return
    # 独立 `06`：孤岛之后、清框格 A 之前，目标是 `k=80` 的设名 `15`
    jmps = [i for i in body if i.opcode == 0x06]
    if len(jmps) != 1 or ins[ins.index(starts[tgt_a]) - 1].opcode != 0x06:
        fail('%s：孤岛区间应恰有 1 个独立 `06` 且紧靠清框格 A（实测 %d）' % (name, len(jmps)))
        return
    tgt_c = jmps[0].fields['target']
    t15 = starts.get(tgt_c)
    k80_off = dlgs[K31 + (80 - 31)].offset
    if t15 is None or t15.opcode != 0x15 or k80_off != tgt_c + t15.size:
        fail('%s：孤岛末条 `06` 应指向 `k=80` 的设名 `15`（实测落点 %s）' % (name, tgt_c))
        return
    # 孤岛 18 行 = 源 CCS 行 31..48（逐行同源，去控制符/空白后比前 18 字）
    src = W.src_lines('CCB2017')

    def _n(s):
        if isinstance(s, bytes):
            s = s.decode('cp932', 'replace')
        s = _re.sub(r'(\d|%[A-Za-z])+', '', s or '')
        for c in (chr(10), chr(0x3000), ' '):
            s = s.replace(c, '')
        return s[:18]

    bad = [r for r, ins2 in zip(range(31, 49), island_dlgs)
           if _n(src.get(r, '')) != _n(ins2.fields.get('text', ''))]
    if bad:
        fail('%s：孤岛行与源 CCS 不对位（行 %s）' % (name, bad[:6]))
        return
    lng_name = [k for k in rio if k.upper() == 'CCB2017_EN.LNG']
    n_lng = len(lngmod.parse_lng(rio[lng_name[0]])) if lng_name else -1
    if n_lng != 152:
        fail('%s：lng %d 条 != 152（实际槽位）' % (name, n_lng))
        return
    ok('%s：提示句 1（旁白/尾 %%K）+ 选项分支 2 条目（A/B 各落一张清框格 `%%P`）'
       '+ 孤岛 18 行 ↔ 源 CCS 31..48 + `06`→k=80 设名；lng 152 条' % name)


def check_resource_classification(graphic, chip2):
    print('\n== Resource classification ==')
    # PChip.arc 承载 37 张 EVCC9XXX.PNG 还原 CG + 1 个画廊扩展图素 SYS_GalleryCgH.pna
    allowed_pchip_pna = {'SYS_GALLERYCGH.PNA'}
    bad_chip2 = [n for n in chip2
                 if not n.upper().startswith('EVCC') and n.upper() not in allowed_pchip_pna]
    if bad_chip2:
        fail('Chip2/PChip has unexpected members: %s' % bad_chip2[:10])
    else:
        ok('Chip2+PChip contains only EVCC* and gallery PNA (%d members)' % len(chip2))

    # CN_ 前缀一律不得残留
    bad_prefix = [n for n in list(graphic) + list(chip2) if n.upper().startswith('CN_')]
    if bad_prefix:
        fail('CN_-prefixed members must not exist (engine will ignore them): %s' % bad_prefix[:10])
    else:
        ok('no CN_-prefixed members in Graphic / PGraphic / Chip2 / PChip')

    cn_cgs = sorted(n for n in chip2 if n.upper().startswith('EVCC9'))
    if len(cn_cgs) < 37:
        fail('PChip.arc has only %d restored CGs (expected >= 37)' % len(cn_cgs))
    else:
        ok('PChip.arc has %d restored CGs (EVCC9XXX)' % len(cn_cgs))

    not_png = [n for n, v in chip2.items()
               if n.upper().endswith('.PNG') and not v.startswith(b'\x89PNG\r\n\x1a\n')]
    if not_png:
        fail('Chip2/PChip has non-PNG .PNG members (engine cannot decode): %s' % not_png[:10])
    else:
        ok('all %d Chip2/PChip .PNG members carry the PNG signature'
           % sum(1 for n in chip2 if n.upper().endswith('.PNG')))

    # 校验 PChip.arc 中的画廊扩展 PNA
    pchip_map = {n.decode('utf-16-le').upper(): d for n, d in arcbuild.read_raw(ASSET / 'PChip.arc')}
    hpna_raw = pchip_map.get('SYS_GALLERYCGH.PNA')
    if hpna_raw is None:
        fail('PChip.arc 缺少画廊扩展图素 SYS_GalleryCgH.pna')
    else:
        try:
            po = pna.parse(hpna_raw, path='SYS_GalleryCgH.pna')
            btn_ok = (
                len(po.layers) >= 3
                and all((po.layers[i].x, po.layers[i].y, po.layers[i].width, po.layers[i].height) == (196, 558, 164, 28)
                        for i in range(3))
            )
            if po.scanned or po.count != 35 or len(po.png_layers) != 35 or not btn_ok:
                fail('SYS_GalleryCgH.pna 结构或 PAGE 10 坐标异常（count=%d, pngs=%d, scanned=%s, btn_ok=%s）'
                     % (po.count, len(po.png_layers), po.scanned, btn_ok))
            else:
                ok('SYS_GalleryCgH.pna 校验通过（35 图层：PAGE 10 三态 @(196,558) 落于白框 127..612 内 + 16 组缩略图）')
        except Exception as e:
            fail('SYS_GalleryCgH.pna 解析失败: %s' % e)

    g_not_png = [n for n, v in graphic.items()
                 if n.upper().endswith('.PNG') and not v.startswith(b'\x89PNG\r\n\x1a\n')]
    if g_not_png:
        fail('Graphic/PGraphic has non-PNG .PNG members (engine cannot decode): %s' % g_not_png[:10])
    else:
        ok('all %d Graphic/PGraphic .PNG members carry the PNG signature'
           % sum(1 for n in graphic if n.upper().endswith('.PNG')))


def check_resource_pairing(rio, graphic, chip2, chip1, voice):
    print('\n== Resource pairing (inlined hosts) ==')
    available = (set(n.upper() for n in graphic)
                 | set(n.upper() for n in chip2)
                 | set(n.upper() for n in chip1)
                 | set(n.upper() for n in voice))
    idx = {k.upper(): v for k, v in rio.items()}
    # BLACK/WHITE 是引擎纯色占位图；BGM/SE 走游戏安装目录，不在本项目分发的归档里
    placeholders = {'BLACK', 'WHITE'}
    missing = []
    for host in HOSTS_INLINE:
        ins = ws2disasm.disassemble(ws2.decode(idx[host.upper()]))
        for i in ins:
            if i.opcode == 0x33:
                fn, kind = i.fields['file'].upper(), 'PNG'
            elif i.opcode == 0x34:
                fn, kind = i.fields['file'].upper(), 'PNA'
            elif i.opcode == 0x66:
                # `66` 的 name 字段**自带** .PNG 扩展名（转换器 emit_mask 就是这么写的）
                fn, kind = i.fields['name'].upper(), 'PNG'
            elif i.opcode == 0x2e:
                fn, kind = i.fields['file'].upper(), 'OGG'
            else:
                continue
            if fn.rsplit('.', 1)[0] in placeholders:
                continue
            if fn not in available:
                missing.append((host, fn, kind))
    if missing:
        fail('还原脚本引用的资源无法解析 %d 处：%s' % (len(missing), missing[:8]))
    else:
        ok('12 个就地插入宿主引用的图像/立绘/蒙版/语音全部可解析')


def check_ws2_trailer(rio):
    """**ws2 末尾 8 字节**（明文尾表）= `(0x14 条数, 0f 条目数)`。

    引擎 `sub_4CCFE0` 加载 ws2 后取 `data[size-8]`/`data[size-4]` 交给 `sub_4B60A0`
    分配「脚本已读位图」，容量 = `(n14+n0f+7)/8` 字节；而标记已读（`0x4B6330`）按**消息下标**
    写位且**不检查容量** ⇒ 表值小于实际条数就写越界堆（实机 `0xc0000374`）。
    2026-10-14 事故：流水线从未更新过这 8 字节（产物 363/363 与原档逐字节相同）⇒
    97 个脚本表值过期、其中 80 个容量不足 ⇒ 还原场景（含 12 个宿主）概率性闪退。
    Steam 原档在同样位置 **363/363 正确** —— 这就是本项的对照基准。
    """
    n = 0
    bad = []
    for name in sorted(k for k in rio if k.upper().endswith('.WS2')):
        data = rio[name]
        n += 1
        want = ws2.trailer_counts(ws2.decode(data))
        got = ws2.read_trailer(data)
        if got != want:
            bad.append('%s: 末尾 8 字节 %s != 实际 (0x14 条数, 0f 条目数) %s'
                       % (name, got, want))
    if n == 0:
        fail('ws2 尾表：一个脚本都没核到')
    elif bad:
        for m in bad[:6]:
            fail(m)
        if len(bad) > 6:
            fail('ws2 尾表：另有 %d 个脚本不合（共 %d/%d）' % (len(bad) - 6, len(bad), n))
    else:
        ok('ws2 末尾 8 字节 = (0x14 条数, 0f 条目数)：%d/%d 逐脚本相符' % (n, n))



def check_seam_sprite_clear(rio):
    """**接缝闸**：还原到脚本末尾的脚本，原版在末句之后清的立绘必须已经补上。

    机制（2026-10-14 实机）：原版在末句后 `49 <位号> b=0` 清立绘再切背景，而本补丁尾段按口径
    取自 Steam 原档（Steam 删节版那里本来没立绘 ⇒ 它不需要清）⇒ 还原段把立绘留在屏上。
    判据用**同一个助手** `ws2.seam_clear()`：对产物跑一遍，必须是 no-op（否则就是还没补）。
    """
    import re as _re
    from tool import wsc as _wsc
    from tool import portrait_map as _PM
    WSC = Path('resource/corpus/wsc')

    def _n(s):
        if isinstance(s, bytes):
            s = s.decode('cp932', 'replace')
        s = _re.sub('(' + chr(92) + 'd|%[A-Za-z])+', '', s)
        for ch in (chr(10), chr(0x3000), ' '):
            s = s.replace(ch, '')
        return s[:18]

    _tm = json.loads(Path('resource/text_map.json').read_text(encoding='utf-8'))['scripts']
    n = miss = 0
    for name in sorted(k for k in rio if k.upper().endswith('.WS2')):
        _key = name[:-4].upper()
        _sc = _tm.get(_key)
        if not _sc:
            continue
        _last = _sc.get('n_steam', 0) - 1
        _touch = False
        for _it in _sc['items']:
            if _it.get('op') in ('insert', 'split', 'drop'):
                _kk = _it.get('at_k', _it.get('k'))
                if isinstance(_kk, int) and _kk >= _last:
                    _touch = True
                    break
        if not _touch:
            continue
        stem = name[:-4].upper()
        stem = stem[:-3] if stem.endswith('_EN') else stem
        f = WSC / (stem + '.WSC')
        if not f.exists():
            continue
        stream = ws2.decode(rio[name])
        ins = [x for x in ws2disasm.disassemble(stream) if x.opcode == 0x14]
        src = _wsc.disassemble(f.read_bytes())
        sdl = [x for x in src if x.opcode in (0x41, 0x42)]
        if not ins or not sdl or _n(ins[-1].fields.get('text', '')) != _n(sdl[-1].fields.get('text', '')):
            continue                     # 只对「还原到脚本末尾」的脚本判
        n += 1
        _fams = {a[2] for o, a in _PM.effective_clear_actions(src).items()
                 if o > sdl[-1].offset}
        if not _fams:
            continue
        need = set(_PM.seam_clear_slots(stream, _fams))
        if not need:
            continue
        # 判据：末句之后、**第一处切背景（33）之前**，这些槽位必须已被 `37` 清掉
        after, cleared, seen33 = False, set(), False
        for x in ws2disasm.disassemble(stream):
            if x.opcode == 0x14:
                after, cleared, seen33 = True, set(), False
            elif not after or seen33:
                continue
            elif x.opcode == 0x33:
                seen33 = True
            elif x.opcode == 0x37:
                nm = (x.fields.get('name') or '').lower()
                cleared = set(need) if nm == '*' else cleared | {nm}
        lack = sorted(s for s in need if s not in cleared)
        if lack:
            miss += 1
            fail('%s: 原版末句后清的立绘（%s）在切背景前未补 `37`' % (name, ','.join(lack)))
    if n == 0:
        fail('接缝闸：一个「还原到末尾」的脚本都没核到')
    elif not miss:
        ok('接缝立绘清除：%d/%d 个还原到末尾的脚本都已按原版补清' % (n, n))


def _same_file(a, b, chunk=1 << 22):
    """分块比对两个文件是否逐字节相同（避免把 340 MB 整个读进内存）。"""
    if a.stat().st_size != b.stat().st_size:
        return False
    with open(a, 'rb') as fa, open(b, 'rb') as fb:
        while True:
            x, y = fa.read(chunk), fb.read(chunk)
            if x != y:
                return False
            if not x:
                return True


def check_layer_split():
    """**两层布局的产物级断言**（根目录层与语言包层的成员归属）。

      * 根目录层 `asset/Rio.arc` **不得**含 `.lng`/`NameTable.txt`（否则英文玩家会看到中文）；
      * 语言包层 `asset/zh-CN/Rio.arc` **只允许**语言成员；
      * 语言包层其余归档（SysGraphic/Fonts/Script/Graphic）只能装"与根层或 Steam 原档不同的成员"；
      * 语言包必须带 `AdvHDLang.dll`（引擎靠它识别语言包）。
    """
    print('')
    print('== 两层布局（base / zh-CN）==')
    bad = []
    for nb, _ in layers.read_layer(layers.base_arc('Rio.arc')):
        if layers.is_language_member(nb):
            bad.append('asset/Rio.arc 含语言成员 %r' % nb.decode('utf-16-le'))
    # 语言包 Rio 允许：语言成员（`.lng` / `NameTable.txt`）与**脚本副本**（承载 UTF-8 字幕；
    # 副本的存在性与内容由 check_caption_whitelist() 断言）
    for nb, _ in layers.read_layer(layers.pack_arc('Rio.arc')):
        name = nb.decode('utf-16-le')
        if layers.is_language_member(nb) or name.lower().endswith('.ws2'):
            continue
        bad.append('asset/zh-CN/Rio.arc 含非语言成员 %r' % name)
    # 官方 `zh-CN/Script.arc` 只有 1 个成员（302 字节）即生效 ⇒ 按成员覆盖成立，
    # 因此 Script.arc 也要求"成员必须与原档不同"（见 script/build_script_arc.py）。
    for name in ('SysGraphic.arc', 'Fonts.arc', 'Script.arc', 'Graphic.arc'):
        pack = layers.read_layer(layers.pack_arc(name))
        base = {nb: d for nb, d in layers.read_layer(layers.base_arc(name))}
        backup = {nb: d for nb, d in layers.read_layer(Path('backup') / name)}
        for nb, d in pack:
            ref = base.get(nb, backup.get(nb))
            if ref is not None and ref == d:
                bad.append('asset/zh-CN/%s 含与原档相同的成员 %r（多余）'
                           % (name, nb.decode('utf-16-le')))
    if not layers.pack_arc('AdvHDLang.dll').exists():
        bad.append('语言包缺 AdvHDLang.dll（引擎不会识别 zh-CN/）')
    for m in bad[:10]:
        fail(m)
    if not bad:
        names = [n for n in ('Rio.arc', 'SysGraphic.arc', 'Fonts.arc', 'Script.arc', 'Graphic.arc')
                 if layers.pack_arc(n).exists()]
        ok('语言包 %d 个归档（%s）/ 根层 Rio 无语言成员 / AdvHDLang.dll 就位'
           % (len(names), ', '.join(names)))


def _lua_strings(blob):
    """Lua 5.3 字节码里出现过的全部字符串常量（含全局名）。"""
    proto = luac53.load(blob)
    out = []
    for p in proto.walk():
        for t, v in p.constants:
            if isinstance(v, bytes):
                try:
                    out.append(v.decode('utf-8'))
                except UnicodeDecodeError:
                    pass
    return out


def check_lang_dll_strings():
    """**设置界面中文字串闸**（`zh-CN/AdvHDLang.dll` 的 RT_STRING 串表）。

    设置界面的每一条文字都是 `LoadStringW(hInstance, id)`，`hInstance` = 引擎
    `LoadLibraryW("<游戏目录>\\<语言>\\AdvHDLang.dll")` 的结果 ⇒ **界面语言 = 本 DLL 的串表**
    （见 [engine-mechanics.md](../doc/engine-mechanics.md)「启动设置对话框」）。断言：

      * 资源树只有**一块 2052（简中）串表** + manifest —— 多一块 1033/1041，日文/英文系统上就会
        优先显示日文/英文界面（官中 IMHHW 也只发 2052）；
      * ID 集合 == 原件（`resource/AdvHDLang.orig.dll` 的 1033 块）全部 ID（漏一条 = 界面空一项）；
      * 逐条 == `resource/AdvHDLang_zh.json`，且 `LoadStringW` 实测同值（“资源树真能读”的唯一凭据）。
    """
    print('')
    print('== 设置界面字串（语言包 AdvHDLang.dll）==')
    dll = layers.pack_arc('AdvHDLang.dll')
    if not dll.exists():
        fail('语言包缺 AdvHDLang.dll')
        return
    zh_path = Path('resource/AdvHDLang_zh.json')
    zh = {int(k): v for k, v in
          json.loads(zh_path.read_text(encoding='utf-8'))['strings'].items()}
    bad = []
    res = peres.read_resources(dll)
    blocks = sorted({sid // 16 + 1 for sid in zh})
    want = sorted([(peres.RT_STRING, b, 2052) for b in blocks]
                  + [(peres.RT_MANIFEST, 2, 1033)])
    if sorted(res) != want:
        bad.append('资源键集合 = %r，应为 %r（只能有一块 2052 串表）' % (sorted(res), want))
    per_lang = peres.extract_strings(res)[0]
    if sorted(per_lang) != [2052]:
        bad.append('串表语言集合 = %r，应只有 2052' % (sorted(per_lang),))
    orig_ids = sorted({sid for d in peres.extract_strings(
        peres.read_resources(Path('resource/AdvHDLang.orig.dll')))[0].values() for sid in d})
    if sorted(zh) != orig_ids:
        bad.append('表 ID 集合与原件不同：缺 %r / 多 %r'
                   % (sorted(set(orig_ids) - set(zh)), sorted(set(zh) - set(orig_ids))))
    diff = [sid for sid in sorted(zh) if per_lang.get(2052, {}).get(sid) != zh[sid]]
    if diff:
        bad.append('串表内容与 %s 不符（%d 项，首项 %d）' % (zh_path.name, len(diff), diff[0]))
    # PE 头时间戳为 0 = 链接时加了 `--no-insert-timestamp` ⇒ 同一份输入重复构建字节一致
    # （否则流水线“复跑 0 处改动”会每次都报这个文件变了）
    _ts = struct.unpack_from('<I', dll.read_bytes(), struct.unpack_from('<I', dll.read_bytes(), 0x3c)[0] + 8)[0]
    if _ts:
        bad.append('PE 头时间戳 = 0x%08x（应为 0：构建未加 -Wl,--no-insert-timestamp，复跑不幂等）' % _ts)
    if sys.platform.startswith('win'):
        real = peres.load_strings(dll, sorted(zh))
        if real is None:
            bad.append('LoadLibraryExW(DATAFILE) 失败（资源树不可读）')
        else:
            diff = [sid for sid in sorted(zh) if real.get(sid) != zh[sid]]
            if diff:
                bad.append('LoadStringW 实测与表不符（%d 项，首项 %d）' % (len(diff), diff[0]))
    for m in bad[:6]:
        fail(m)
    if not bad:
        ok('单一块 2052 串表 / %d 条与表一致 / LoadStringW 实测可读' % len(zh))


def check_lua_emitter():
    """**Lua 字节码写回闸**（`tool/luac53.dump` 的往返正确性）。

    `build_script_arc.py` 靠 `load()` → 改常量 → `dump()` 自产语言包 `Script.arc`。
    emitter 一旦偏一个字节，产物就是坏字节码 —— 而那**只在实机启动时才炸**，
    所有「成员集合 / 差异成员」类检查都是绿的。所以这里逐个断言：

      * Steam 原版 `backup/Script.arc` 的**每个** Lua 成员 `dump(load(x)) == x`（逐字节）；
      * 语言包 `Script.arc` 的每个成员都能被 `load()` 解析完整（无 trailing bytes）。

    判据取「与原文逐字节相同」而不是「能解析」——**能解析不证明重序列化正确**
    （见 doc/pna-resources.md「限制与验证」）。
    """
    print('')
    print('== Lua 字节码写回（dump 往返）==')
    from tool import luac53
    backup = Path('backup') / 'Script.arc'
    if not backup.exists():
        print('[skip] 无 backup/Script.arc（Steam 原版），跳过')
        return
    n = 0
    for nb, data in layers.read_layer(backup):
        if not data.startswith(b'Lua'):
            continue
        name = nb.decode('utf-16-le')
        try:
            again = luac53.dump(luac53.load(data))
        except Exception as e:                       # noqa: BLE001
            fail('原版 %s 无法 load→dump：%s' % (name, e))
            continue
        if again != data:
            fail('原版 %s 的 dump 往返不一致（%d -> %d 字节）' % (name, len(data), len(again)))
        n += 1
    if n == 0:
        fail('原版 Script.arc 里没有 Lua 成员（计数为 0 即失败）')

    pack = layers.pack_arc('Script.arc')
    if pack.exists():
        m = 0
        for nb, data in layers.read_layer(pack):
            if not data.startswith(b'Lua'):
                continue
            try:
                luac53.load(data)
            except Exception as e:                   # noqa: BLE001
                fail('语言包 Script.arc 的 %s 不是完整字节码：%s'
                     % (nb.decode('utf-16-le'), e))
            m += 1
        if m == 0:
            fail('语言包 Script.arc 里没有 Lua 成员（计数为 0 即失败）')
        ok('原版 %d 个 Lua 成员 dump 往返逐字节一致；语言包 %d 个成员可完整解析' % (n, m))
    else:
        ok('原版 %d 个 Lua 成员 dump 往返逐字节一致（无语言包 Script.arc）' % n)


def check_font_names():
    """**语言包字体自洽**（`Fonts.arc` ↔ `LegacyGame_utf8.lua` 的字体槽）。

    引擎选字体 = Lua 的 `g_fonts{,2,3}.name`（GDI 族名）+ `.file`（`Fonts.arc` 成员名）+ `.CharSet`。
    官方做法（IMHHW 的 `zh-CN/`）= 语言包字体**用独立名字**（`Noto Sans CJK SC`），
    名字 / 成员名 / 字符集三者自洽。本补丁同理，断言：

      * Lua 引用的每个 `.PTF` 成员都在语言包 `Fonts.arc` 里；
      * 每个 PTF 的内部族名（id1）**等于** Lua 请求的名字（否则 GDI 选不到面 → 掉兜底字体）；
      * 字符集是 CJK（`GB2312_CHARSET`），不得回落到 `SHIFTJIS_CHARSET`。
    """
    print('')
    print('== 语言包字体自洽（Script.arc ↔ Fonts.arc）==')
    pack_fonts = layers.pack_arc('Fonts.arc')
    if not pack_fonts.exists():
        fail('语言包缺 Fonts.arc')
        return
    fonts = {name_of(m): m[1] for m in arcbuild.read_raw(pack_fonts)}
    script = layers.pack_arc('Script.arc')
    if not script.exists():
        fail('语言包缺 Script.arc（字体槽在 LegacyGame_utf8.lua）')
        return
    members = {name_of(m): m[1] for m in arcbuild.read_raw(script)}
    blob = members.get('LegacyGame_utf8.lua')
    if blob is None:
        fail('语言包 Script.arc 缺 LegacyGame_utf8.lua（字体槽在这里）')
        return

    bad = []
    strs = _lua_strings(blob)
    faces = []
    for name, data in sorted(fonts.items()):
        if not name.upper().endswith('.PTF'):
            continue
        try:
            fam = ttfnames.family_key(ptf.unpack_ptf(data)).get(1)
        except Exception as e:
            bad.append('%s 解析失败：%s' % (name, e))
            continue
        if not fam:
            bad.append('%s 没有 id1 族名' % name)
            continue
        faces.append(fam)
        if name not in strs:
            bad.append('Lua 未引用 %s（成员名与 file 字段不配套）' % name)
        if fam not in strs:
            bad.append('%s 的内部族名 %r 没被 Lua 请求（GDI 选不到面 → 兜底字体）' % (name, fam))

    # Lua 里引用的 PTF 必须在 Fonts.arc 里
    for t in strs:
        if t.upper().endswith('.PTF') and t not in fonts:
            bad.append('Lua 引用 %s，但语言包 Fonts.arc 没有该成员' % t)
    if 'GB2312_CHARSET' not in strs:
        bad.append('字体槽未使用 GB2312_CHARSET（中文会按 Shift-JIS 字符集匹配）')
    if 'SHIFTJIS_CHARSET' in strs:
        bad.append('字体槽仍残留 SHIFTJIS_CHARSET')

    for m in bad[:8]:
        fail(m)
    if not bad:
        ok('%d 个 PTF 的族名与 Lua 请求一致、成员名可解析、字符集 GB2312（%s）'
           % (len(faces), ', '.join(faces)))


def check_caption_utf8():
    """**字幕编码闸**：中文包 ws2 副本里所有 `0x8f`/`0x90` 文本必须是**合法 UTF-8**。

    为什么：hook 只按位置判定（正在解析 0x8f/0x90 ⇒ 按 CP_UTF8 解），不再逐字节比对白名单
    ⇒ 译文可随意修改、无需重编 DLL。代价是这里必须保证字幕里不会出现"非 UTF-8 的窄字节"
    （例如 CP932 日文），否则运行时会解出替换字符。
    纯 ASCII 天然是合法 UTF-8（且与 CP932 解完全等价），所以未翻译的英文不会报错。

    另断言：语言包 Rio 里出现的 ws2 副本，其字幕文本确实含非 ASCII 的中文（否则副本是多余的）。
    """
    print('')
    print('== 字幕编码（中文包 8f/90 必须是合法 UTF-8）==')
    pack = {name_of(m).lower(): m[1] for m in layers.read_layer(layers.pack_arc('Rio.arc'))}

    def captions(raw):
        out = []
        for o in ws2disasm.disassemble(raw):
            if o.opcode == 0x8f:
                p = o.offset + 1
                for _ in range(2):
                    p = raw.index(bytes([0]), p) + 1
                p += 1
                out.append(('0x8f', raw[p:raw.index(bytes([0]), p)]))
            elif o.opcode == 0x90:
                p = o.offset + 1
                out.append(('0x90', raw[p:raw.index(bytes([0]), p)]))
        return out

    bad, n_total, n_utf8, wss = [], 0, 0, 0
    for key in sorted(pack):
        if not key.endswith('.ws2'):
            continue
        wss += 1
        raw = ws2.decode(pack[key])
        for op, t in captions(raw):
            n_total += 1
            try:
                t.decode('utf-8')
            except UnicodeDecodeError as e:
                bad.append('%s %s 文本不是合法 UTF-8：%r（%s）' % (key, op, t[:24], e.reason))
                continue
            if any(b >= 0x80 for b in t):
                n_utf8 += 1
    if not wss:
        ok('语言包无 ws2 副本（0x8f 全部保持 Steam 原文）')
        return
    for m in bad[:6]:
        fail(m)
    # 根层（Steam 原档）字幕必须是纯 ASCII：英文模式不加载本 DLL，根层若有 UTF-8 中文会显示为乱码
    root_bad = []
    for nb, blob in layers.read_layer(layers.base_arc('Rio.arc')):
        name = nb.decode('utf-16-le')
        if not name.lower().endswith('.ws2'):
            continue
        raw = ws2.decode(blob)
        for op, t in captions(raw):
            if any(b >= 0x80 for b in t):
                root_bad.append('%s %s 含非 ASCII 字幕' % (name, op))
    for m in root_bad[:4]:
        fail(m)
    if not bad and not root_bad:
        ok('语言包 %d 个 ws2 副本、%d 条 8f/90 文本全部是合法 UTF-8（含中文 %d 条）；根层字幕全为 ASCII'
           % (wss, n_total, n_utf8))


def check_sysgraphic():
    """**UI 汉化（SysGraphic 图层替换）的产物级断言** —— 与 `apply_sysgraphic.py` 同一判据
    的独立第二道（该步自身的回读校验管「写坏了没有」，这里管「写没写、写的是不是资源库里那份」）：

      * `resource/SysGraphic/<pna>/L<下标>.png` 的每一张都必须逐字节等于 `asset/SysGraphic.arc`
        里对应 pna 的对应图层；
      * 对应 pna 必须已与 `backup/` 的原档不同（替换生效），画布与记录数不变；
      * **未列入替换的图层逐字节原样**、坐标/layer_id/u0 字段不变（防顺手改动）；
      * 全部图层的「记录表 w/h == 内嵌 PNG IHDR」不变量成立（PNA 写回的唯一硬不变量）；
      * 资源目录一个替换子目录都没有时，asset 不得与 Steam 原档有差异（多出来的差异来源不明）。
    """
    print('\n== SysGraphic UI layers ==')
    res = Path('resource') / 'SysGraphic'
    arc_path = ASSET / 'SysGraphic.arc'
    if not arc_path.exists():
        arc_path = Path('backup') / 'SysGraphic.arc'   # 根层不带它；汉化 pna 在语言包层
    if not res.is_dir():
        fail('resource/SysGraphic 缺失（UI 汉化素材库；没有替换也应留空目录占位）')
        return
    backup = {name_of(m).lower(): m[1] for m in arcbuild.read_raw(Path('backup') / 'SysGraphic.arc')}
    # 语言包层的 pna 按成员覆盖在 Steam 原档之上 —— 与引擎读法一致
    asset = dict(backup)
    asset.update({name_of(m).lower(): m[1] for m in layers.read_layer(layers.pack_arc('SysGraphic.arc'))})
    subs = sorted(p for p in res.iterdir() if p.is_dir())
    if not subs:
        diff = [k for k in asset if asset[k] != backup.get(k)]
        if diff:
            fail('没有配置替换子目录，但 asset/SysGraphic.arc 仍与 Steam 原档不同：%s' % diff[:8])
        else:
            ok('没有配置替换，SysGraphic.arc 与 Steam 原档逐字节相同')
        return

    n_layers = n_pna = 0
    for sub in subs:
        key = (sub.name + '.pna').lower()
        if key not in asset or key not in backup:
            fail('%s: SysGraphic.arc（asset 或 backup）里没有 %s.pna' % (sub.name, sub.name))
            continue
        if asset[key] == backup[key]:
            fail('%s.pna 与 Steam 原档逐字节相同 —— 替换未生效' % sub.name)
            continue
        pa = pna.parse(asset[key], path=sub.name + '.pna(asset)')
        pb = pna.parse(backup[key], path=sub.name + '.pna(backup)')
        if pa.scanned or pb.scanned:
            fail('%s.pna 是签名扫描件，不支持图层替换（见 doc/engine-mechanics.md）' % sub.name)
            continue
        if (pa.width, pa.height, pa.count) != (pb.width, pb.height, pb.count):
            fail('%s.pna 画布/记录数与 Steam 原档不同（%dx%d/%d != %dx%d/%d）'
                 % (sub.name, pa.width, pa.height, pa.count,
                    pb.width, pb.height, pb.count))
            continue
        want = set()
        bad = False
        for f in sorted(sub.iterdir()):
            m = re.fullmatch(r'L(\d+)\.png', f.name)
            if m is None:
                fail('%s: 不合约定的条目 %r（只允许 L<图层下标>.png）' % (sub.name, f.name))
                bad = True
                continue
            k = int(m.group(1))
            if k >= pa.count or pa.layers[k].data is None:
                fail('%s: %s 的图层下标越界或指向空图层' % (sub.name, f.name))
                bad = True
                continue
            want.add(k)
            if pa.layers[k].data != f.read_bytes():
                fail('%s.pna L%d 与替换图不一致' % (sub.name, k))
                bad = True
        if bad:
            continue
        n_pna += 1
        n_layers += len(want)
        untouched = bad_field = 0
        for k, (la, lb) in enumerate(zip(pa.layers, pb.layers)):
            if k in want:
                continue
            if la.data != lb.data:
                fail('%s.pna L%d 不在替换清单里，图层内容却被改动' % (sub.name, k))
                bad_field += 1
            elif (la.x, la.y, la.u0, la.layer_id, la.opacity, la.width, la.height) != \
                    (lb.x, lb.y, lb.u0, lb.layer_id, lb.opacity, lb.width, lb.height):
                fail('%s.pna L%d 不在替换清单里，记录字段却被改动' % (sub.name, k))
                bad_field += 1
            else:
                untouched += 1
        for l in pa.png_layers:
            if pna.png_dimensions(l.data) != (l.width, l.height):
                fail('%s.pna L%d 记录表 w/h(%dx%d) != IHDR(%dx%d)'
                     % (sub.name, l.index, l.width, l.height, *pna.png_dimensions(l.data)))
                bad_field += 1
        if not bad_field:
            ok('%s.pna：%d 个替换图层全部兑现，其余 %d 个图层逐字节原样'
               % (sub.name, len(want), untouched))
    if n_pna == len(subs) and n_pna:
        ok('SysGraphic UI 汉化：%d 个 pna / %d 张替换图全部兑现（核了 %d 个替换子目录）'
           % (n_pna, n_layers, len(subs)))


def check_idempotency():
    print('\n== Idempotency (rebuild stability) ==')
    for f in ['PChip.arc', 'PGraphic.arc', 'PVoice.arc', 'Rio.arc', 'Script.arc']:
        path = ASSET / f
        if not path.exists():
            fail('%s missing from asset/' % f)
            continue
        tmp = path.with_name(path.name + '.idempotency_tmp')
        free = shutil.disk_usage(path.parent).free
        need = path.stat().st_size * 2
        if free < need:
            print('[SKIP] %s: free space %d B < %d B needed for a safe rewrite'
                  % (f, free, need))
            continue
        try:
            arcbuild.write_arc(arcbuild.read_raw(path), tmp)
            same = _same_file(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        if not same:
            fail('%s differs after re-read/re-write' % f)
        else:
            ok('%s byte-identical after rebuild (%s)'
               % (f, hashlib.sha256(path.read_bytes()).hexdigest()[:12]))


TAIL = re.compile(r'(?:%[A-Za-z])+$')       # 尾部控制符（`%K`/`%P`/`%N` 的任意组合）


def check_tails(rio):
    """**尾部控制符结构**：对话格必须带 `%K`/`%P`/`%N`，选项格必须不带。

    全库**唯一**能独立证伪「尾标记整体丢失」的判据，且不需要任何外部参照 —— 两版语料
    在这条上都**零例外**（Steam 原档 51,452 个对话格全带尾、127 个选项条目全不带；
    源 WSC 41,629 行全带尾）。2026-09-27 事故：每格英文取自派生缓存，缓存路径失效后
    `fix_tail(zh, '')` 静默什么都不补 ⇒ 39,113 个对话格裸尾（引擎不再等待点击、一屏堆满
    对话），而当时流水线**所有闸照过**。本项即为此而立。
    """
    idx = {k.upper(): v for k, v in rio.items()}
    bare = tailed = n_dlg = n_opt = n_seen = 0
    ex = []
    for name in sorted(k for k in rio if k.upper().endswith('.WS2')):
        data = idx.get((name[:-4] + '.lng').upper())
        if data is None:
            continue
        kinds = []
        for i in ws2disasm.disassemble(ws2.decode(rio[name])):
            if i.opcode == 0x14:
                kinds.append('dlg')
            elif i.opcode == 0x0f:
                kinds.extend(['opt'] * len(i.fields['entries']))
        L = lngmod.parse_lng(data)
        if len(L) != len(kinds):
            continue                       # 条数不符由 `check_lng_pairing` 报，这里不重复
        n_seen += 1
        for t, kd in zip(L, kinds):
            m = TAIL.search(t)
            if kd == 'dlg':
                n_dlg += 1
                if not m:
                    bare += 1
                    if len(ex) < 8:
                        ex.append('%s dlg %r' % (name, t[:30]))
            else:
                n_opt += 1
                if m:
                    tailed += 1
                    if len(ex) < 8:
                        ex.append('%s opt %r' % (name, t[:30]))
    if n_seen == 0:
        fail('尾部控制符：一个脚本都没核到 —— 闸不得空转')
        return
    if bare or tailed:
        fail('尾部控制符不成立：对话格缺尾 %d/%d 处；选项格带尾 %d/%d 处。例：%s'
             % (bare, n_dlg, tailed, n_opt, ex))
    else:
        ok('尾部控制符：对话格 %d 处全带尾、选项格 %d 处全不带（核了 %d 个脚本）'
           % (n_dlg, n_opt, n_seen))


def check_insert_counts(rio):
    """表声明的插入行 / 删格，必须逐脚本在产物里兑现 —— 三方对齐里「表 ↔ 脚本」那一环
    （「表 ↔ lng」由 `check_lng_pairing` 管；「lng ↔ 槽位」由它和哨兵 `verify_text_map` 管）。
    此前 42 项里没有任何一项数过「本轮补回了几行 / 删了几格」，1,094 与 272 只活在口头。"""
    tm = json.loads(Path('resource/text_map.json').read_text(encoding='utf-8'))['scripts']
    # 基线槽数取**表里的 `n_steam`**（"插入前"的格数，本就是表的一条不变量）—— 原先读
    # `asset/Rio.arc.before_insert_deleted`：那是旧流程的备份，既随轮次变化、又已不再生成。
    # ⚠️ 2026-09-25 修：归档里的成员名是 `XXX_en.ws2`（小写扩展名），而表的键是 `XXX_EN` ——
    #    查表必须先把两边都规范成大写。此前直接拿 `stem + '.WS2'` 去查 `rio`，**恒为 False**，
    #    于是整道检查对每个脚本都 `continue`、**一条都没验**却照样打印 OK
    #    （当时表与产物已在 8 个脚本上不符，验收仍报 "0 failed"）。
    rio_idx = {k.upper(): v for k, v in rio.items()}
    ti = td = ts = n_seen = n_bad = 0

    def slots(d):
        return sum((1 if i.opcode == 0x14 else len(i.fields['entries']) if i.opcode == 0x0f else 0)
                   for i in ws2disasm.disassemble(ws2.decode(d)))

    for stem, sc in sorted(tm.items()):
        ins = sum(it['n'] for it in sc['items'] if it['op'] == 'insert')
        dr = sum(1 for it in sc['items'] if it['op'] == 'drop')
        sp = sum(len(it['at']) for it in sc['items'] if it['op'] == 'split')   # 一格拆多格：多出的格数
        ti += ins
        td += dr
        ts += sp
        wk = stem + '.WS2'
        if wk not in rio_idx:
            fail('%s 不在产物里' % wk)
            continue
        n_seen += 1
        n1, n0 = slots(rio_idx[wk]), sc['n_steam']
        if n1 != n0 + ins + sp - dr:
            fail('%s 产物槽数 %d != 表 n_steam %d + 插入 %d + split %d - 删格 %d'
                 % (stem, n1, n0, ins, sp, dr))
            n_bad += 1
    # 兜底：一个脚本都没核到 ⇒ 说明查表方式又对不上了，不能算通过
    if n_seen == 0:
        fail('插入/删格逐脚本核对：一个脚本都没核到（成员名大小写对不上？）')
        return
    if not n_bad:
        ok('插入行 %d ／ 删格 %d ／ 拆格 %d 逐脚本兑现（核了 %d 个脚本）' % (ti, td, ts, n_seen))


def check_voice_channels(rio):
    """产物里每条 `2e` 的通道名都必须在 `resource/speaker_map.json` 的映射表里。

    此前验收里唯一沾语音的一项只遍历 12 个宿主、且只看录音文件在不在、**不看通道名** ——
    本轮 358 条通道名写错正是从这个缺口漏过去的（见 doc/localization.md「语音与角色名」）。"""
    from tool import speaker as spk
    reg = set(spk.voice_channel().values())
    bad, n = {}, 0
    for name, data in rio.items():
        # ⚠️ 2026-09-25 修：成员名是小写扩展名 `XXX_en.ws2`，`name.endswith('.WS2')`
        #    一 true 都判不到 ⇒ 一条 `2e` 都没扫、却打印 OK（当时那句"全部 0 条"就是空转的证据）。
        if not name.upper().endswith('.WS2'):
            continue
        for i in ws2disasm.disassemble(ws2.decode(data)):
            if i.opcode == 0x2e:
                n += 1
                if (i.fields.get('chan') or '') not in reg:
                    bad[i.fields.get('chan')] = bad.get(i.fields.get('chan'), 0) + 1
    if n == 0:
        fail('一条 `2e` 都没扫到（成员名过滤条件对不上？）')
    elif bad:
        fail('通道名不在映射表里：%s' % bad)
    else:
        ok('全部 %d 条 `2e` 的通道名都在映射表里（%d 种）' % (n, len(reg)))


def check_row_once(rio):
    """一行只消耗一次：同一行被多格承载时须全是该行的切分且互不重叠。
    切分 ⇒ 次数 = 切分段数；分支 ⇒ 跨脚本各算一次；两者可叠加。"""
    import collections
    tm = json.loads(Path('resource/text_map.json').read_text(encoding='utf-8'))['scripts']
    bad = 0
    for stem, sc in sorted(tm.items()):
        occ, spanof = collections.defaultdict(list), {}
        for it in sc['items']:
            if it['op'] != 'ccs':
                continue
            if 'row' in it and not isinstance(it['k'], list):
                occ[it['row']].append(it['k']); spanof[it['k']] = it.get('span')
            elif 'row0' in it and isinstance(it['k'], list):
                for j, k in enumerate(range(it['k'][0], it['k'][1] + 1)):
                    occ[it['row0'] + j].append(k); spanof[k] = None
        for r, kk in occ.items():
            if len(kk) <= 1:
                continue
            sps = [spanof.get(k) for k in kk]
            if any(x is None for x in sps):
                fail('%s 行 %d 被 %d 格承载且非全为切分 ⇒ 重复消耗' % (stem, r, len(kk))); bad += 1
            else:
                sps = sorted(sps)
                if any(b[0] < a[1] for a, b in zip(sps, sps[1:])):
                    fail('%s 行 %d 切分重叠 %s' % (stem, r, sps)); bad += 1
    if not bad:
        ok('一行只消耗一次（切分＝段数、分支跨脚本各算一次）')


def check_row_consumption():
    """**一行只消耗一次**：同一脚本内，被绑到同一行的每一格都必须是该行的 `span` 片段。

    切分 ⇒ 次数 ＝ 切分段数；分支（同一 CCS 被多个 Steam 脚本使用）⇒ 按各脚本分别计；两者可叠加。
    例外至此为止 —— 一行被两个**非 span** 格承载，就是屏上同一句话出现两遍（见 doc/localization.md「匹配逻辑总览」）。"""
    tm = json.loads(Path('resource/text_map.json').read_text(encoding='utf-8'))['scripts']
    bad = 0
    for stem, sc in sorted(tm.items()):
        rows = {}
        for it in sc['items']:
            if it['op'] != 'ccs':
                continue
            kk = it['k'] if isinstance(it['k'], list) else [it['k'], it['k']]
            for j, k in enumerate(range(kk[0], kk[1] + 1)):
                r = it['row'] if 'row' in it else (it['row0'] + j if 'row0' in it else None)
                if r is not None:
                    rows.setdefault(r, []).append((k, 'span' in it))
        for r, ks in rows.items():
            if len(ks) > 1 and not all(sp for _, sp in ks):
                fail('%s：行 %d 被 %s 格重复消耗（只有 span 切分才能占多格）'
                     % (stem, r, [k for k, _ in ks]))
                bad += 1
    if not bad:
        ok('一行只消耗一次（span 切分／分支除外）')


def check_voice_format_and_sidecar():
    """语音**格式**与**侧车**（独立外挂 `asset/PVoice.arc` 断言）：

      ① `asset/PVoice.arc` 里**所有 OGG 采样率必须 = 48000**（对齐 Steam 语料形态）；
      ② `.soundlevel` 侧车条数**不得低于** `resource/carried_soundlevel.json` 清单条数（967）。
    """
    def load(p):
        return {n.decode('utf-16-le'): d for n, d in arcbuild.read_raw(p)}

    def rate(d):
        p = d.find(b'\x01vorbis')
        return int.from_bytes(d[p + 12:p + 16], 'little') if p >= 0 and p + 16 <= len(d) else None

    a = load(ASSET / 'PVoice.arc')
    ogg = [k for k in a if k.upper().endswith('.OGG')]
    bad = sorted(k for k in ogg if rate(a[k]) != 48000)
    if bad:
        fail('asset/PVoice.arc 有 %d 条 OGG 采样率 != 48000：%s' % (len(bad), bad[:5]))
    else:
        ok('asset/PVoice.arc 的 OGG 采样率集合 = {48000}（%d 条）' % len(ogg))

    carried = Path('resource/carried_soundlevel.json')
    floor = 0
    if carried.exists():
        floor = len([k for k in json.loads(carried.read_text(encoding='utf-8')) if not k.startswith('_')])
    n = sum(1 for k in a if k.lower().endswith('.soundlevel'))
    if n < floor:
        fail('asset/PVoice.arc `.soundlevel` 侧车 %d 条 < 下限 %d（表外清单）' % (n, floor))
    else:
        ok('asset/PVoice.arc `.soundlevel` 侧车 %d 条 ≥ 下限 %d' % (n, floor))


def check_root_script_and_gallery(rio):
    """根层 `asset/Script.arc` 外挂路由 + 第三方步兵槽位 + H-CG 画廊扩展 + Lua 5.3 回归校验。"""
    import subprocess
    print('\n== Root Script.arc routing & H-CG gallery ==')
    idx = {k.upper(): v for k, v in rio.items()}
    if idx.get('CG_ACHIEVEMENT.WS2') != STEAM_IDX.get('CG_ACHIEVEMENT.WS2'):
        fail('CG_ACHIEVEMENT.WS2 与 Steam 原版不一致（严禁改动成就脚本）')
    else:
        ok('CG_ACHIEVEMENT.WS2 与 Steam 原版逐字节一致')

    sc_map = {n.decode('utf-16-le'): d for n, d in arcbuild.read_raw(ASSET / 'Script.arc')}
    for req in ('LegacyGame.inc', 'p_arc_routes.lua', 'p_gallery_hook.lua', 'ArcFileName.lua'):
        if req not in sc_map:
            fail('asset/Script.arc 缺少成员 %s' % req)
    inc_txt = sc_map.get('LegacyGame.inc', b'').decode('utf-8', 'replace')
    if 'include "p_arc_routes"' not in inc_txt or 'include "p_gallery_hook"' not in inc_txt:
        fail('asset/Script.arc::LegacyGame.inc 未同时挂入 p_arc_routes 与 p_gallery_hook')
    else:
        ok('asset/Script.arc 成员完整（含 p_arc_routes.lua + p_gallery_hook.lua）')

    r1 = subprocess.run([sys.executable, 'script/build_root_script_arc.py', '--check'],
                        capture_output=True, text=True, encoding='utf-8', errors='replace')
    if r1.returncode != 0:
        fail('build_root_script_arc.py --check 失败: %s' % (r1.stdout + r1.stderr).strip()[:300])
    else:
        ok('build_root_script_arc.py --check（含 Lua 5.3 18 项路由/步兵槽位 + Page10 画廊回归）通过')

    r2 = subprocess.run([sys.executable, 'script/build_gallery.py', '--check'],
                        capture_output=True, text=True, encoding='utf-8', errors='replace')
    if r2.returncode != 0:
        fail('build_gallery.py --check 失败: %s' % (r2.stdout + r2.stderr).strip()[:300])
    else:
        ok('build_gallery.py --check（SYS_GalleryCgH.pna + CG_PAGE.WS2 + 宿主隔离域解锁）通过')


def check_script_bugfixes(rio):
    """官方 Steam 脚本槽名笔误修补闸 + 全库 `LAYER_ORDER` 合法槽名断言（三处同步）。"""
    print('\n== Script bugfixes & valid layer slots ==')
    n_rules, n_scripts, errs = script_bugfix.verify_rules_on_rio(rio)
    if n_rules == 0 or n_scripts == 0:
        fail('官方脚本修补闸计数为 0（rules=%d, scripts=%d）' % (n_rules, n_scripts))
        return
    if errs:
        for e in errs[:10]:
            fail(e)
        if len(errs) > 10:
            fail('（另有 %d 处异常）' % (len(errs) - 10))
    else:
        ok('官方脚本定点修补 %d/%d 条生效；全库 %d 个脚本 0 处非法槽名' % (n_rules, n_rules, n_scripts))


def check_visual_batch_and_occlusion(rio):
    """视觉批次规范闸（批外 34/39/37 与悬空/相邻 64/65/66）+ 高槽不透明遮挡闸。"""
    print('\n== Visual batch grammar & layer occlusion ==')
    idx = {k.upper(): v for k, v in rio.items()}

    def scan_outside(arc_map):
        out = {'out34': 0, 'out39': 0, 'out37': 0, 'nested64': 0, 'dangling65': 0, 'dangling66': 0, 'adj': 0}
        details = []
        for name in sorted(k for k in arc_map if k.endswith('.WS2')):
            ins = ws2disasm.disassemble(ws2.decode(arc_map[name]))
            in_b = False
            last_end = -2
            for j, x in enumerate(ins):
                op = x.opcode
                if op == 0x64:
                    if in_b:
                        out['nested64'] += 1
                    in_b = True
                elif op in (0x65, 0x66):
                    if not in_b:
                        out['dangling65' if op == 0x65 else 'dangling66'] += 1
                        details.append('%s @0x%x dangling 0x%02x' % (name, x.offset, op))
                    if j == last_end + 1:
                        out['adj'] += 1
                        details.append('%s @0x%x adjacent 65/66' % (name, x.offset))
                    in_b = False
                    last_end = j
                elif not in_b:
                    if op == 0x34 and x.fields.get('tag') == ord('s'):
                        out['out34'] += 1
                        details.append('%s @0x%x out34 %s' % (name, x.offset, x.fields.get('file')))
                    elif op == 0x39:
                        out['out39'] += 1
                    elif op == 0x37:
                        out['out37'] += 1
                        details.append('%s @0x%x out37 %s' % (name, x.offset, x.fields.get('name')))
        return out, details

    b_out, _ = scan_outside(STEAM_IDX)
    a_out, a_det = scan_outside(idx)
    deltas = {k: a_out[k] - b_out[k] for k in a_out if a_out[k] > b_out[k]}
    if deltas:
        fail('视觉批次规范偏离（相对 Steam 基线新增）：%s；例：%s' % (deltas, a_det[:6]))
    else:
        ok('视觉批次规范：相对 Steam 基线新增批外 34/39/37 与异常 64/65/66 均为 0（核了 %d 个脚本）'
           % sum(1 for k in idx if k.endswith('.WS2')))

    # 同批自毁闸：闭合的 64…65/66 批次内，34 <slot> 之后不得再对同一 <slot> 发 37
    # （多 WSC 位号压缩到同一 WS2 槽时，旧位号的隐藏会清掉本批刚绑的新立绘）
    def scan_selfdestruct(arc_map):
        hits = []
        for name in sorted(k for k in arc_map if k.endswith('.WS2')):
            ins = ws2disasm.disassemble(ws2.decode(arc_map[name]))
            in_b = False
            bound = set()
            for x in ins:
                op = x.opcode
                if op == 0x64:
                    in_b, bound = True, set()
                elif op in (0x65, 0x66):
                    in_b, bound = False, set()
                elif in_b and op == 0x34:
                    sl = PM._raw_slot(x)
                    if sl:
                        bound.add(sl)
                elif in_b and op == 0x37:
                    sl = x.fields.get('name')
                    if sl == '*':
                        if bound:
                            hits.append('%s @0x%x: 37 * 清掉本批绑定槽 %s'
                                        % (name, x.offset, sorted(bound)))
                            bound.clear()
                    elif sl in bound:
                        hits.append('%s @0x%x: 34 后同批 37 %s' % (name, x.offset, sl))
                        bound.discard(sl)
        return hits

    b_sd = scan_selfdestruct(STEAM_IDX)
    a_sd = scan_selfdestruct(idx)
    if a_sd or b_sd:
        fail('同批立绘自毁（34 后同批 37 同槽）：基线 %d 处、产物 %d 处；例：%s'
             % (len(b_sd), len(a_sd), a_sd[:5]))
    else:
        ok('同批立绘自毁：产物 0 处（基线 0 处），无 34 后同批 37 同槽')

    # 同句前重复 34 / 覆写 0xc9 守卫：任意两 0x14 之间（无中间 37）同槽再次 34。
    # 按非偏移键 Counter 差集对比 Steam 基线（放行原版 4 处基线）。
    # Steam 基线按 text_map 的 `drop` 口径**同步忽略被删格的 14 边界**：删掉一行对话后
    # 其前后两段原生立绘块会落在同一句区间（如 CCA0026 的 TCMM1031C→TCMM1021C），
    # 那是原生块的合法相邻，不是注入重复；注入引入的重复键仍会被差集抓住。
    _tm34 = json.loads(Path('resource/text_map.json').read_text(encoding='utf-8'))['scripts']

    def scan_repeated34(arc_map, apply_drops=False):
        cnt = collections.Counter()
        c9cnt = collections.Counter()
        for name in sorted(k for k in arc_map if k.endswith('.WS2')):
            drops = set()
            if apply_drops:
                sc = _tm34.get(name[:-4].upper()) or {}
                drops = {it['k'] for it in sc.get('items', [])
                         if it.get('op') == 'drop' and isinstance(it.get('k'), int)}
            last = {}
            c9 = set()
            si = 0
            for x in ws2disasm.disassemble(ws2.decode(arc_map[name])):
                op = x.opcode
                if op == 0x14:
                    if si not in drops:
                        last.clear()
                        c9.clear()
                    si += 1
                elif op == 0x37:
                    nm = (x.fields.get('name') or '')
                    if nm.lower() == '*':
                        last.clear()
                        c9.clear()
                    else:
                        last.pop(nm, None)
                        c9.discard(nm.lower())
                elif op == 0xc9:
                    c9.add((x.fields.get('name') or '').lower())
                elif op == 0x34 and x.fields.get('tag') == ord('s'):
                    sl = PM._raw_slot(x)
                    fn = (x.fields.get('file') or '').upper()
                    if sl:
                        if sl in last:
                            key = (name, sl, last[sl], fn)
                            cnt[key] += 1
                            if sl.lower() in c9:
                                c9cnt[key] += 1
                        last[sl] = fn
                        c9.discard(sl.lower())
                elif op == 0x0f:
                    si += len(x.fields.get('entries') or [])
        return cnt, c9cnt

    b_r34, b_c9 = scan_repeated34(STEAM_IDX, apply_drops=True)
    a_r34, a_c9 = scan_repeated34(idx)
    new_r34 = a_r34 - b_r34
    new_c9 = a_c9 - b_c9
    if new_r34 or new_c9:
        fail('同句前重复 34 / 覆写 0xc9 相对 Steam 基线新增：重复 34 %d 处、覆写 c9 %d 处；例：%s'
             % (sum(new_r34.values()), sum(new_c9.values()),
                list(new_r34.items())[:3] or list(new_c9.items())[:3]))
    else:
        ok('同句前重复 34 / 覆写 0xc9：相对 Steam 基线（重复 34 基线 %d 处、覆写 c9 基线 %d 处）新增 0 处'
           % (sum(b_r34.values()), sum(b_c9.values())))

    # 高槽不透明遮挡闸：检查所有未改透明度的高槽（如 bg01 盖 ev、bg02/st* 盖下层）
    lo = next(i.fields['names'] for i in ws2disasm.disassemble(ws2.decode(idx['LAYER_ORDER.WS2']))
              if i.opcode == 0x3f)
    rank = {s.lower(): n for n, s in enumerate(lo)}

    def scan_unmod_bg_ev(arc_map):
        """追踪无透明度改动的 0x33 高槽（不含刻意双层揭示 CCE0001_EN st01:T1.PNG->bg02:END.PNG）。"""
        hits = []
        for name in sorted(k for k in arc_map if k.endswith('.WS2')):
            slots = {}
            in_b = False
            b_loads = []
            bid = 0
            for j, x in enumerate(ws2disasm.disassemble(ws2.decode(arc_map[name]))):
                op = x.opcode
                if op == 0x64:
                    bid += 1; in_b = True; b_loads = []
                elif op == 0x37:
                    nm = x.fields['name'].lower()
                    slots.clear() if nm == '*' else slots.pop(nm, None)
                elif op == 0x33:
                    s = x.fields['slot'].lower()
                    fn = x.fields['file'].upper()
                    if in_b:
                        b_loads.append((s, fn))
                    slots[s] = {'fn': fn, 'bid': bid, 'alpha_mod': False}
                elif op == 0x46:
                    s = x.fields['name'].lower()
                    if s in slots and tuple(x.fields['cfg']) != (0, 0, 0):
                        slots[s]['alpha_mod'] = True
                elif op in (0x65, 0x66):
                    for hs, st in slots.items():
                        hr = rank.get(hs, -1)
                        if hr <= 0 or st['bid'] == bid or st['alpha_mod']:
                            continue
                        # 只针对明确纯色/全屏图名或 bg01->ev 的全不透明风险
                        low = [(ls, lf) for ls, lf in b_loads if rank.get(ls, 999) < hr]
                        if not low:
                            continue
                        if hs == 'bg01' or st['fn'] in ('BLACK.PNG', 'WHITE.PNG') or st['fn'].startswith(('BGCC', 'EVCC')):
                            hits.append((name, hs, st['fn'], low))
                    in_b = False; b_loads = []
        return hits

    b_occ = set((n, hs, fn) for n, hs, fn, _ in scan_unmod_bg_ev(STEAM_IDX))
    a_occ = [x for x in scan_unmod_bg_ev(idx) if (x[0], x[1], x[2]) not in b_occ]
    if a_occ:
        fail('新增高槽不透明遮挡低槽候选 %d 处：%s' % (len(a_occ), a_occ[:5]))
    else:
        ok('高槽不透明遮挡：相对 Steam 基线新增 0 处（含 bg01->ev 层级守卫）')


def check_portrait_39_frames(rio):
    """产物端 `0x39` 帧号上界守卫：34→39 无孤儿、PNA 层数可查、帧号全部 < 层数。"""
    print('\n== Portrait 39 frame bounds ==')
    pna_layers = archprobe.load_pna_layers()
    bad, orphan, unknown, oob = [], 0, 0, []
    n39 = 0
    for name in sorted(k for k in rio if k.upper().endswith('.WS2')):
        bound = {}
        for x in ws2disasm.disassemble(ws2.decode(rio[name])):
            if x.opcode == 0x34:
                sl = PM._raw_slot(x)
                if sl:
                    bound[sl.lower()] = (x.fields.get('file') or '').upper()
            elif x.opcode == 0x37:
                nm = (x.fields.get('name') or '').lower()
                if nm == '*':
                    bound.clear()
                else:
                    bound.pop(nm, None)
            elif x.opcode == 0x39:
                nm = (x.fields.get('name') or '')
                pna = bound.get(nm.lower())
                if not pna:
                    orphan += 1
                    bad.append('%s @0x%x: 39 %s 无前置 34' % (name, x.offset, nm))
                    continue
                L = pna_layers.get(pna)
                if L is None:
                    unknown += 1
                    bad.append('%s @0x%x: PNA %s 层数未知' % (name, x.offset, pna))
                    continue
                attrs = bytes.fromhex(x.fields.get('params') or '')
                if len(attrs) < 5:
                    bad.append('%s @0x%x: 39 params 过短 %s' % (name, x.offset, attrs.hex()))
                    continue
                c = attrs[2]
                if len(attrs) < 3 + 2 * c:
                    bad.append('%s @0x%x: 39 params 帧数不足 %s' % (name, x.offset, attrs.hex()))
                    continue
                ids = [struct.unpack_from('<H', attrs, 3 + 2 * k)[0] for k in range(c)]
                n39 += 1
                if any(f >= L for f in ids):
                    oob.append('%s @0x%x: PNA %s 层数 %d 却请求帧号 %s'
                               % (name, x.offset, pna, L, ids))
    if bad or orphan or unknown or oob or n39 == 0:
        if n39 == 0:
            fail('产物端 0x39 帧号守卫：一条 39 都未核到')
        if orphan:
            fail('产物端 0x39 孤儿（无前置 34）：%d 处；例：%s' % (orphan, bad[:3]))
        if unknown:
            fail('产物端 0x39 目标 PNA 层数未知：%d 处；例：%s' % (unknown, bad[:3]))
        if oob:
            fail('产物端 0x39 帧号越界：%d 处；例：%s' % (len(oob), oob[:3]))
        if bad and not (orphan or unknown):
            fail('产物端 0x39 结构异常：%s' % bad[:3])
    else:
        ok('产物端 0x39 帧号上界：%d 条全部 < 目标 PNA 层数（孤儿 0、层数未知 0）' % n39)


def check_restored_bg_transitions(graphic):
    """还原 stage 不得再出现一个 stage 内两次完整背景清屏。

    源 WSC 的 `46 BLACK + 48 BGCC` 是同一转场的底幕准备 + 目标背景；转换器把它们合并成
    单背景块后，`original_stage.json` 任一 stage/接缝里都不应再出现 ≥2 个 `37 *` 或
    ≥2 个背景/事件 CG `33` 加载。同时所有 `66` 蒙版必须已在 Graphic.arc 中存在且是真 PNG。
    """
    print('\n== Restored stage transitions ==')
    p = Path('resource/original_stage.json')
    if not p.exists():
        fail('resource/original_stage.json 不存在（先跑 build_original_stage.py）')
        return
    doc = json.loads(p.read_text(encoding='utf-8'))
    bad_bg = []
    bad_mask = []
    n_stage = 0
    for stem in [k for k in doc if not k.startswith('_')]:
        for row, hexs in doc[stem].items():
            n_stage += 1
            ins = ws2disasm.disassemble(bytes.fromhex(hexs))
            loads = [i for i in ins if i.opcode == 0x33
                     and (i.fields.get('slot') or '') in ('bg01', 'ev')]
            clears = [i for i in ins if i.opcode == 0x37
                      and i.fields.get('name') == '*']
            if len(loads) >= 2 or len(clears) >= 2:
                bad_bg.append('%s row%s: bg=%s clears=%d'
                              % (stem, row, [i.fields.get('file') for i in loads], len(clears)))
            for i in ins:
                if i.opcode == 0x66:
                    fn = i.fields.get('name') or ''
                    data = graphic.get(fn)
                    if data is None or not data.startswith(b'\x89PNG\r\n\x1a\n'):
                        bad_mask.append('%s row%s: %s' % (stem, row, fn))
    for stem, rows in doc.get('_seam', {}).items():
        for row, hexs in rows.items():
            n_stage += 1
            ins = ws2disasm.disassemble(bytes.fromhex(hexs))
            loads = [i for i in ins if i.opcode == 0x33
                     and (i.fields.get('slot') or '') in ('bg01', 'ev')]
            clears = [i for i in ins if i.opcode == 0x37 and i.fields.get('name') == '*']
            if len(loads) >= 2 or len(clears) >= 2:
                bad_bg.append('seam %s row%s: bg=%s clears=%d'
                              % (stem, row, [i.fields.get('file') for i in loads], len(clears)))
    if bad_bg:
        fail('还原 stage 双背景清屏 %d 处：%s' % (len(bad_bg), bad_bg[:5]))
    else:
        ok('还原 stage/接缝 %d 处：无同 stage 双背景清屏' % n_stage)
    if bad_mask:
        fail('还原 stage 引用的蒙版不可用 %d 处：%s' % (len(bad_mask), bad_mask[:5]))
    else:
        ok('还原 stage 引用的 66 蒙版均为 Graphic.arc 现存真 PNG')


def main():
    check_arc_integrity()

    rio = load_arc(ASSET / 'Rio.arc')
    graphic = load_arc(ASSET / 'Graphic.arc')
    chip2 = load_arc(ASSET / 'Chip2.arc')
    chip1 = load_arc(Path('backup/Chip1.arc'))
    voice = load_arc(ASSET / 'Voice.arc')

    check_call_chain(rio)
    check_inline_splice(rio)
    check_ccb2017_branch(rio)
    check_lng_pairing(rio)
    check_tails(rio)
    check_resource_classification(graphic, chip2)
    check_restored_bg_transitions(graphic)
    check_resource_pairing(rio, graphic, chip2, chip1, voice)
    check_row_consumption()
    check_insert_counts(rio)
    check_row_once(rio)
    check_voice_channels(rio)
    check_ws2_trailer(rio)
    check_seam_sprite_clear(rio)
    check_script_bugfixes(rio)
    check_visual_batch_and_occlusion(rio)
    check_portrait_39_frames(rio)
    check_voice_format_and_sidecar()
    check_root_script_and_gallery(rio)
    check_caption_utf8()
    check_sysgraphic()
    check_layer_split()
    check_lang_dll_strings()
    check_font_names()
    check_lua_emitter()
    check_idempotency()

    print('\n== Summary ==')
    print('%d checks passed, %d failed' % (passes, len(failures)))
    if failures:
        print('[FAIL] verification failed')
        sys.exit(1)
    print('[OK] all checks passed')


if __name__ == '__main__':
    main()
