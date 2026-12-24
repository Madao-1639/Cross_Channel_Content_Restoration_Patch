# -*- coding: utf-8 -*-
"""官方 Steam WS2 脚本定点修补原语（读取 `resource/script_bugfixes.json`）。

职责：
  1. 以解码态（plain bytes）唯一锚点匹配并替换指令片段（支持任意字节长度变化）；
  2. 全脚本重定基全部文件内绝对偏移：`0x01` 的 `a`(+8)/`b`(+12)、`0x02` 的 `a`(+1)、
     `0x06` 的 `target`(+1)、`0x0f` 条目内的 `0x06`；
  3. 严格幂等（已修补即判 already，重复或未命中即报错，绝不静默跳过）；
  4. 提供验收闸共用的 `verify_rules_on_rio()`，确保数据表 / 消费端 / 验收端三处同步。
"""
import json
import re
import struct
from pathlib import Path

from tool import portrait_map as PM, writer, ws2, ws2disasm

ROOT = Path(__file__).resolve().parent.parent
RULES_PATH = ROOT / 'resource' / 'script_bugfixes.json'


def load_rules(path=RULES_PATH):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    return data['rules']


def rebase_script(decoded, edits):
    """按非重叠的指令边界编辑列表 `edits=[(start, end, replacement_bytes), ...]`
    重建解码态 WS2 字节流，并重算全脚本全部文件内绝对偏移（`0x01.a/b`、`0x02`、`0x06`、`0x0f` 条目 `0x06`）。

    约束：
      - 每处编辑的 `start`/`end` 必须严格落在指令边界上；
      - 任何跳转目标不得落在被替换区间的**内部**（落在 `start` 上则重映射到新块起点）。
    """
    if not edits:
        return decoded
    ins = ws2disasm.disassemble(decoded)
    if sum(x.size for x in ins) != len(decoded):
        raise ValueError('输入脚本线性反汇编未覆盖全长度')

    starts = {x.offset for x in ins}
    ends = {x.offset + x.size for x in ins}
    edits = sorted(edits, key=lambda e: e[0])
    for i, (s, e, rep) in enumerate(edits):
        if s not in starts or e not in ends or s >= e:
            raise ValueError('编辑区间 [0x%x, 0x%x) 未对齐指令边界' % (s, e))
        if i > 0 and s < edits[i - 1][1]:
            raise ValueError('编辑区间重叠：[0x%x, 0x%x) 与 [0x%x, 0x%x)'
                             % (edits[i - 1][0], edits[i - 1][1], s, e))
        # 验证替换块自身可独立反汇编
        rep_ins = ws2disasm.disassemble(rep)
        if sum(x.size for x in rep_ins) != len(rep):
            raise ValueError('替换字节在区间 [0x%x, 0x%x) 无法完整反汇编' % (s, e))

    # 构造新字节流与 旧偏移 -> 新偏移 映射（按原指令起点）
    out = bytearray()
    remap = {}
    pos = 0
    edit_idx = 0
    for x in ins:
        if edit_idx < len(edits) and x.offset == edits[edit_idx][0]:
            s, e, rep = edits[edit_idx]
            out += decoded[pos:s]
            remap[s] = len(out)
            out += rep
            pos = e
            edit_idx += 1
        elif x.offset < pos:
            # 位于某个被替换块内部的原指令，不入 remap（若有跳转指向它会在下方报错）
            continue
        else:
            out += decoded[pos:x.offset]
            remap[x.offset] = len(out)
            out += decoded[x.offset:x.offset + x.size]
            pos = x.offset + x.size
    out += decoded[pos:]

    # 扫描新字节流并按 remap 重写全部文件内绝对偏移
    new_ins = ws2disasm.disassemble(bytes(out))
    if sum(x.size for x in new_ins) != len(out):
        raise ValueError('替换后脚本无法完整反汇编')
    new_starts = {x.offset for x in new_ins}

    def map_target(tgt, op, at_off):
        nt = remap.get(tgt)
        if nt is None:
            raise ValueError('0x%02x @0x%x 的绝对偏移 0x%x 指向被替换块内部或非指令边界'
                             % (op, at_off, tgt))
        if nt not in new_starts:
            raise ValueError('0x%02x @0x%x 重定基后 0x%x 未落指令首字节'
                             % (op, at_off, nt))
        return nt

    for x in new_ins:
        if x.opcode == 0x06:
            nt = map_target(x.fields['target'], 0x06, x.offset)
            struct.pack_into('<I', out, x.offset + 1, nt)
        elif x.opcode == 0x02:
            nt = map_target(x.fields['a'], 0x02, x.offset)
            struct.pack_into('<I', out, x.offset + 1, nt)
        elif x.opcode == 0x01 and x.fields.get('mode') != 0:
            for field, rel in (('a', 8), ('b', 12)):
                v = x.fields.get(field) or 0
                if v:
                    nt = map_target(v, 0x01, x.offset)
                    struct.pack_into('<I', out, x.offset + rel, nt)
        elif x.opcode == 0x0f:
            body = bytes(out[x.offset:x.offset + x.size])
            for boff, tgt in writer.opt_jump_fixups(body):
                nt = map_target(tgt, 0x0f, x.offset)
                struct.pack_into('<I', out, x.offset + boff, nt)

    # 最终回读断言
    chk = ws2disasm.disassemble(bytes(out))
    if sum(x.size for x in chk) != len(out):
        raise ValueError('重定基后脚本回读不完整')
    return bytes(out)


def apply_rules_to_decoded(decoded, rules):
    """对单条解码态脚本应用归属它的全部修补规则。

    返回 `(new_decoded, applied_ids, already_ids)`。
    """
    edits = []
    applied, already = [], []
    for r in rules:
        rid = r['id']
        bef = bytes.fromhex(r['before_hex'])
        aft = bytes.fromhex(r['after_hex'])
        cb = decoded.count(bef)
        ca = decoded.count(aft)
        if cb == 0 and ca == 1:
            already.append(rid)
            continue
        if cb == 1 and ca == 0:
            pos = decoded.index(bef)
            edits.append((pos, pos + len(bef), aft))
            applied.append(rid)
            continue
        raise ValueError('规则 %s 锚点状态异常：before 命中 %d 次、after 命中 %d 次（应为 1/0 或 0/1）'
                         % (rid, cb, ca))
    new_decoded = rebase_script(decoded, edits) if edits else decoded
    # 写后逐条确认：before=0 且 after=1
    for r in rules:
        bef = bytes.fromhex(r['before_hex'])
        aft = bytes.fromhex(r['after_hex'])
        if new_decoded.count(bef) != 0 or new_decoded.count(aft) != 1:
            raise ValueError('规则 %s 应用后回读失败（before=%d, after=%d）'
                             % (r['id'], new_decoded.count(bef), new_decoded.count(aft)))
    return new_decoded, applied, already


def verify_rules_on_rio(rio_map, rules=None):
    """验收闸共用核查：
      1. 表内每条规则在目标脚本中 `before == 0` 且 `after == 1`；
      2. 全库所有 `.WS2` 的 `0x33`/`0x34`(tag='s')/`0x35`/`0x37`/`0x39`/`0x46`
         槽名全部落在 `LAYER_ORDER`（或 `*`）；
      3. 上述 opcode 的槽名/图层名不得残留 `sqNN`/`sdNN`/`sxN<族>`/`smNN`/`smN<族>` 占位符。

    返回 `(checked_rules, checked_scripts, errors)`。
    """
    if rules is None:
        rules = load_rules()
    idx = {k.upper(): v for k, v in rio_map.items()}
    errors = []

    for r in rules:
        sc = r['script'].upper()
        if sc not in idx:
            errors.append('%s: 目标脚本 %s 不在 Rio.arc 中' % (r['id'], sc))
            continue
        dec = ws2.decode(idx[sc])
        bef = bytes.fromhex(r['before_hex'])
        aft = bytes.fromhex(r['after_hex'])
        cb, ca = dec.count(bef), dec.count(aft)
        if cb != 0 or ca != 1:
            errors.append('%s (%s): before=%d after=%d（期望 0/1）' % (r['id'], sc, cb, ca))

    lo_raw = idx.get('LAYER_ORDER.WS2')
    if lo_raw is None:
        errors.append('缺少 LAYER_ORDER.WS2，无法校验槽名合法性')
        return len(rules), 0, errors
    valid_slots = set(next(
        i.fields['names'] for i in ws2disasm.disassemble(ws2.decode(lo_raw))
        if i.opcode == 0x3f))
    ph_re = re.compile(r'^(?:sq\d\d|sd\d\d|sx\d[A-Z0-9]{4}|sm\d\d|sm\d[A-Z0-9]{4})$')
    n_scripts = 0
    for name in sorted(k for k in idx if k.endswith('.WS2')):
        n_scripts += 1
        for i in ws2disasm.disassemble(ws2.decode(idx[name])):
            token = None
            slot = None
            if i.opcode == 0x33:
                token = slot = i.fields['slot']
            elif i.opcode == 0x34:
                token = PM._raw_slot(i)
                if i.fields['tag'] == ord('s'):
                    slot = token
            elif i.opcode == 0x35:
                token = slot = i.fields['name']
            elif i.opcode == 0x37:
                token = slot = i.fields['name']
            elif i.opcode == 0x39:
                token = slot = i.fields['name']
            elif i.opcode == 0x46:
                token = slot = i.fields['name']
            if token and ph_re.match(token):
                errors.append('%s @0x%x: 0x%02x 残留占位符 %r'
                              % (name, i.offset, i.opcode, token))
            elif slot and slot != '*' and slot not in valid_slots:
                errors.append('%s @0x%x: 0x%02x 使用了 LAYER_ORDER 之外的非法槽名 %r'
                              % (name, i.offset, i.opcode, slot))
    return len(rules), n_scripts, errors
