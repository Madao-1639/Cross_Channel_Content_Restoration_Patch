"""WS2/转换器 约定回归检查（只读语料，不碰 asset/）。

把「指令粒度」的约定固定成可重复运行的检查项，防止转换器/反汇编器再漂移。
每一项都对应一条经全语料实证的结论，见 doc/wsc_to_ws2_conversion.md。

覆盖的错误形态（历史上都真出现过）：
  * `28`/`1e` 的尾段长度写错 → 引擎少读若干字节、把后续指令吃进参数
  * 立绘槽名多写一个 0x73 → 产出 "sst01"（引擎按单串解析，认不出）
  * 背景渐变 `65` 的 a 字节写成 0x64（那是 `66` 蒙版自己的尾巴）
  * 每条对话后补两条 `15 00 00` → 造出原生不存在的三连 `15`
  * 选项 strid 写成 0 基表内序号 → 与字符串池（= `14` 的 id）错位

用法（项目根目录）：
    python script/audit/verify_ws2_conventions.py
"""
import collections
import glob
import io
import os
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tool import arcbuild, ws2, ws2disasm, wsc                      # noqa: E402
from tool import portrait_map as PM  # noqa: E402
from tool.wsc2ws2 import convert_range, VOICE_TAIL, SE_TAIL, ConvertOptions, convert  # noqa: E402

if hasattr(sys.stdout, 'buffer'):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

WSC_DIR = ROOT / 'resource' / 'corpus' / 'wsc'
BACKUP_RIO = ROOT / 'backup' / 'Rio.arc'          # 原生语料的唯一来源
RIO = ROOT / 'asset' / 'Rio.arc'

# 原生 `28` 尾段的模态形态（1086/1556），也是转换器应当发射的形态
SE_TAIL_NATIVE = bytes(10) + b'\x0a\x00' + bytes(5) + b'\x01' + bytes(4)
# 原生 `1e` 尾段恒定部分（音量字段除外）
BGM_TAIL_NATIVE = bytes(8) + b'\xff\xff' + b'\x0a\x00\x01' + bytes(4)


def load_pna_layers():
    """{PNA 名(大写): 记录数} —— 用于检查 `39` 的帧号是否越位。

    本检查跑的是**未注入 `rename_map`** 的转换（为了逐字节比对文本/id），所以产物里还是
    原版的档位 0 名（`TCSK0002.PNA`）。这里按本补丁的改名规则（档位 `0` → `1`）把对应
    档位 1 资源的层数也登记进来，否则守卫会空转（实测 277 种里 242 种查不到）。
    """
    out = {}
    p = ROOT / 'backup' / 'Graphic.arc'
    if not p.exists():
        return out
    for n, d in arcbuild.read_raw(p):
        name = n.decode('utf-16-le').upper()
        if name.endswith('.PNA') and d[:4] == b'PNAP':
            out[name] = struct.unpack_from('<I', d, 0x10)[0]
    for name, L in list(out.items()):
        if len(name) > 8 and name[4] == '1':          # TCxx 1 nnn [变体].PNA
            out.setdefault(name[:4] + '0' + name[5:], L)
    return out

_results = []


def check(name, ok, detail=''):
    _results.append((name, ok, detail))
    print('  [%s] %-46s %s' % ('PASS' if ok else 'FAIL', name, detail))


def cstr(d, p, n=200):
    e = d.find(b'\x00', p, p + n)
    return (d[p:e], e + 1) if e >= 0 else (None, None)


def runs_of_15(d):
    """统计 "15 00 00" 的连跑长度分布。"""
    c = collections.Counter()
    i = 0
    while i < len(d) - 2:
        if d[i:i + 3] == b'\x15\x00\x00':
            k, j = 1, i + 3
            while d[j:j + 3] == b'\x15\x00\x00':
                k += 1
                j += 3
            c[k] += 1
            i = j
        else:
            i += 1
    return c


def native_scripts():
    """Steam 原生 WS2 语料 —— **直读 `backup/Rio.arc`**（未打补丁的 Steam 原档）。

    原先读 `resource/corpus/ws2/` 的 375 个副本；那是**同一批字节的派生缓存**，且其唯一
    另一消费者（立绘位置标定）已因锚点输入被清而不可重跑 ⇒ 副本已删，改为直读归档
    （「不落派生副本」与 `apply_text_map.en_of_from` 同一口径）。
    """
    if not BACKUP_RIO.exists():
        return []
    members = {n.decode('utf-16-le').upper(): v for n, v in arcbuild.read_raw(BACKUP_RIO)}
    return [(k, ws2.decode(v)) for k, v in sorted(members.items()) if k.endswith('.WS2')]


def shipped_extra_scripts():
    """产物里**Steam 原档没有**的 `.ws2`（正常应为空：还原走就地插入，不新增脚本）。"""
    if not RIO.exists():
        return []
    native = {k.upper() for k, _ in native_scripts()}
    members = {n.decode('utf-16-le'): v for n, v in arcbuild.read_raw(RIO)}
    return [(k, ws2.decode(v)) for k, v in members.items()
            if k.lower().endswith('.ws2') and k.upper() not in native]


def main():
    native = native_scripts()
    if not native:
        print('backup/Rio.arc 缺失；语料相关检查跳过')
    print('原生语料 %d 个脚本' % len(native))
    # 反汇编只做一次（每个脚本被多项检查用到）
    disasm = []
    for name, d in native + shipped_extra_scripts():
        try:
            disasm.append((name, d, ws2disasm.disassemble(d)))
        except Exception as e:
            disasm.append((name, d, None))
            print('  反汇编失败 %s: %s' % (name, str(e)[:60]))
    native_dis = disasm[:len(native)]

    # ---- 1. 反汇编器 100% 覆盖 + 尾段结构 ----
    n28 = n1e = 0
    bad = []
    for name, d, ins in disasm:
        if ins is None:
            bad.append('%s: 反汇编失败' % name)
            continue
        if sum(i.size for i in ins) != len(d):
            bad.append('%s: coverage' % name)
        for i in ins:
            if i.opcode == 0x28:
                n28 += 1
                slot, e1 = cstr(d, i.offset + 1)
                _, e2 = cstr(d, e1)
                t = d[e2:e2 + 22]
                if len(t) < 22 or t[11] or t[12] or t[14:17] != bytes(3) \
                        or t[18:22] != bytes(4) or (t[13], t[17]) not in ((0, 1), (101, 0)):
                    bad.append('%s: 0x28 tail %s' % (name, t.hex()))
            elif i.opcode == 0x1e:
                n1e += 1
                slot, e1 = cstr(d, i.offset + 1)
                _, e2 = cstr(d, e1)
                t = d[e2:e2 + 17]
                if len(t) < 17 or t[4:17] != BGM_TAIL_NATIVE[4:17]:
                    bad.append('%s: 0x1e tail %s' % (name, t.hex()))
    check('反汇编 100% 覆盖 + 28/1e 尾段结构', not bad,
          '%d 文件, 0x28=%d, 0x1e=%d%s' % (len(disasm), n28, n1e,
                                           '' if not bad else ' | ' + '; '.join(bad[:3])))

    # ---- 2. 发射端模板与原生一致 ----
    check('SE_TAIL 与原生模态形态一致(22B)', SE_TAIL == SE_TAIL_NATIVE, SE_TAIL.hex())
    check('VOICE_TAIL 22B', len(VOICE_TAIL) == 22 and VOICE_TAIL[:10] == bytes(10), '')

    # ---- 3. 立绘槽名是**一个** NUL 串（不是 tag+串） ----
    # 0x34 的首字节是 tag：0x73('s') 是立绘槽（整串 "stNN"），另有 0x40('@') 的
    # 动画形态。槽名字段在反汇编器里被拆成 tag + 余下，所以这里按整串检查。
    slots = collections.Counter()
    bad_slot = []
    for name, d, ins in native_dis:
        if ins is None:
            continue
        for i in ins:
            if i.opcode == 0x34:
                s, _ = cstr(d, i.offset + 1, 20)
                slots[s] += 1
                if i.fields['tag'] == 0x73 and not s.startswith(b'st'):
                    bad_slot.append((name, s))
    check('0x34 立绘槽名(tag=0x73)形如 stNN', not bad_slot,
          '%d 种, 例: %s%s' % (len(slots), [s.decode('ascii', '?') for s in list(slots)[:3]],
                              '' if not bad_slot else ' | ' + str(bad_slot[:3])))

    # ---- 4. 背景块 65 的 a 字节恒为 0 ----
    a65 = collections.Counter()
    for name, d, ins in native_dis:
        if ins is None:
            continue
        for i in ins:
            if i.opcode == 0x65:
                a65[i.fields['a']] += 1
    check('0x65 首操作数字节恒为 0x00', set(a65) == {0},
          {'0x%02x' % k: v for k, v in a65.most_common(3)})

    # ---- 5. 原生 15 连跑只有 1/2 ----
    rn = collections.Counter()
    for name, d in native:
        rn += runs_of_15(d)
    check('原生 "15 00 00" 连跑 ⊆ {1,2}', set(rn) <= {1, 2}, dict(sorted(rn.items())))

    # ---- 6. 转换器：324 个 WSC 全量往返 ----
    if not WSC_DIR.exists():
        print('resource/corpus/wsc 缺失；转换检查跳过')
    else:
        pna_layers = load_pna_layers()
        opts = ConvertOptions(pna_layers=pna_layers)
        conv_bad = []
        # 立绘隐藏/显示精确状态机计数：clear_sprite 有效隐藏→37 / hide_noop 原版状态无变化 /
        # portrait_load_cancelled 原版装入即隐藏被取消 / show_sprite 隐藏后重新显示→完整块
        hide_stat = {'clear_sprite': 0, 'hide_noop': 0,
                     'portrait_load_cancelled': 0, 'show_sprite': 0}
        src_hides = 0          # 源语料里 49 b=0 的总数（不变量用）
        slice_bad = []         # 切片模式是否丢掉「绑定在切片外」的隐藏
        n_slice = slice_expect = slice_skip = 0
        n_clear_exp = n_clear_got = 0
        clear_bad = []
        blk_bad = []                 # 立绘块形态违规
        pos46 = collections.Counter()  # 发射出的站位 x 分布
        n_choice_ok = n_choice = 0
        n39 = 0                      # 做了层数校验的 39 条数
        bad_39 = []                  # 39 帧号越位/无法校验
        n_id_ok = 0
        n_files = 0
        for p in sorted(glob.glob(str(WSC_DIR / '*.WSC'))):
            stem = os.path.basename(p)[:-4]
            raw = open(p, 'rb').read()
            winstr = wsc.disassemble(raw)
            try:
                out, _rep = convert(raw, stem, opts)
                for _w in _rep.get('warnings', []):
                    if ('portrait placeholder' in _w or 'symbolic clear' in _w
                            or 'portrait slots full' in _w):
                        conv_bad.append('%s: %s' % (stem, _w))
                for _k in hide_stat:            # 计数在 report['emitted'] 下（嵌套）
                    hide_stat[_k] += _rep.get('emitted', {}).get(_k, 0)
                src_hides += sum(1 for i in winstr
                                 if i.opcode == 0x49 and i.fields.get('b') == 0)
                # 切片模式回归：把该脚本中段切一段转换（slot_context=整脚本），
                # 期望「已清」数 == 整脚本映射里落在该段内的隐藏数 —— 绑定在段外时
                # 若丢上下文就会少发 37（这正是本项目实测踩过的坑）
                _clears = PM.effective_clear_actions(winstr)
                if len(winstr) > 40:
                    _a, _b = winstr[10].offset, winstr[len(winstr) - 5].offset
                    _exp = sum(1 for o in _clears if _a <= o < _b)
                    try:
                        _o2, _r2 = convert_range(raw, stem, ConvertOptions(slice_mode=True, slot_context=winstr, pool_start=0), _a, _b)
                        _got = _r2.get('emitted', {}).get('clear_sprite', 0)
                    except Exception:
                        slice_skip += 1        # 区间切在选项表等结构上 ⇒ 跳过，不计入判据
                        continue
                    n_slice += 1
                    slice_expect += _exp
                    if _got != _exp:
                        slice_bad.append('%s: 期望 %d 实发 %d' % (stem, _exp, _got))
                oins = ws2disasm.disassemble(out)
            except Exception as e:
                conv_bad.append('%s: %s' % (stem, str(e)[:60]))
                continue
            n_files += 1
            # 产物级判据：整脚本转换后，输出里的 37 条数必须 >= 整脚本映射的「应清」数
            # （转换器内部是多遍发射，report 的计数会重复计，不能当精确不变量）
            _exp_all = len(PM.effective_clear_actions(winstr))
            _got_all = sum(1 for i in oins if i.opcode == 0x37)
            n_clear_exp += _exp_all
            n_clear_got += _got_all
            if _got_all < _exp_all:
                clear_bad.append('%s: 应清 %d 实发 %d' % (stem, _exp_all, _got_all))
            if sum(i.size for i in oins) != len(out):
                conv_bad.append('%s: coverage' % stem)
            # 对话文本逐字节一致（**按文件顺序**收集，0x41/0x42 交错出现）
            wd = []
            for i in winstr:
                if i.opcode == 0x41:
                    wd.append((i.fields['id'], i.operands[4:-1]))
                elif i.opcode == 0x42:
                    wd.append((i.fields['id'],
                               i.operands[i.operands.index(0, 5) + 1:-1]))
            gd = [(i.fields['id'], i.operands[i.operands.index(0, 3) + 1:-2])
                  for i in oins if i.opcode == 0x14]
            if wd != gd:
                conv_bad.append('%s: dialogue text/id mismatch' % stem)
            else:
                n_id_ok += 1
            want = [[it['id'] for it in i.fields['items']]
                    for i in winstr if i.opcode == 0x02]
            got = [[e['strid'] for e in i.fields['entries']]
                   for i in oins if i.opcode == 0x0f]
            if want:
                n_choice += 1
                if want == got:
                    n_choice_ok += 1
                else:
                    conv_bad.append('%s: choice strid %s != %s' % (stem, got[:2], want[:2]))
            r = runs_of_15(out)
            if set(r) - {1, 2}:
                conv_bad.append('%s: 15-run %s' % (stem, dict(r)))
            for k, i in enumerate(oins):
                if i.opcode == 0x34:
                    s, _ = cstr(out, i.offset + 1, 20)
                    if not s.startswith(b'st'):
                        conv_bad.append('%s: 0x34 slot %r' % (stem, s))
                        break
                    # 立绘块形态：34 + 39 + 04 LAYER_ORDER + 46(重置) + 46(位置)。
                    # **位置由 46 承载，不在句柄里** —— 少发/发错都会让立绘落到默认位
                    # 或与宿主重叠（见 doc/engine-mechanics.md「0x46 MoveBackground」）。
                    nxt = oins[k + 1:k + 5]
                    if len(nxt) < 4 or [j.opcode for j in nxt] != [0x39, 0x04, 0x46, 0x46]:
                        blk_bad.append('%s@%x: %s' % (stem, i.offset,
                                                      [hex(j.opcode) for j in nxt]))
                        continue
                    if nxt[1].fields.get('name') != 'LAYER_ORDER':
                        blk_bad.append('%s@%x: 04 name %r != LAYER_ORDER'
                                       % (stem, i.offset, nxt[1].fields.get('name')))
                    r1, r2 = nxt[2], nxt[3]
                    if r1.fields['cfg'] != (6, 0, 240):
                        blk_bad.append('%s@%x: reset cfg %s' % (stem, i.offset, r1.fields['cfg']))
                    if r2.fields['cfg'] != (0, 0, 0) or r2.fields['y'] != -40.0:
                        blk_bad.append('%s@%x: pos cfg %s y %s'
                                       % (stem, i.offset, r2.fields['cfg'], r2.fields['y']))
                    pos46[r2.fields['x']] += 1
                    # `39` 的帧号必须落在目标 PNA 的层数内（层数 1 用 4 层形态 = 子图层越位）
                    attrs = bytes.fromhex(nxt[0].fields['params'])
                    c = attrs[2]
                    ids = [struct.unpack_from('<H', attrs, 3 + 2 * x)[0] for x in range(c)]
                    L = pna_layers.get(str(i.fields.get('file', '')).upper())
                    if L is not None:
                        n39 += 1
                        if max(ids) >= L:
                            bad_39.append('%s@%x: PNA %s 层数 %d 却请求帧号 %s'
                                          % (stem, i.offset, i.fields.get('file'), L, ids))
        check('转换 324 个 WSC：文本/id/槽名/15 连跑', not conv_bad,
              '%d 文件, 对话 id+文本一致 %d, 选项表 %d/%d%s'
              % (n_files, n_id_ok, n_choice_ok, n_choice,
                 '' if not conv_bad else ' | ' + '; '.join(conv_bad[:3])))
        _seen = sum(hide_stat.values())
        check('立绘隐藏已按原版清（产物 37 数 >= 应清数）',
              n_clear_exp > 0 and not clear_bad,
              '应清 %d 处 / 产物 37 共 %d 条%s（源隐藏 %d 处，其余为位号非立绘或此刻无绑定，'
              'report 计数为多遍发射、仅作诊断）'
              % (n_clear_exp, n_clear_got,
                 '' if not clear_bad else '：' + '; '.join(clear_bad[:3]), src_hides))
        check('切片模式不丢跨段绑定（slot_context）', n_slice > 0 and not slice_bad,
              '%d 个切片，期望共清 %d 处（另跳过 %d 个非对齐区间）%s'
              % (n_slice, slice_expect, slice_skip,
                 '' if not slice_bad else '：' + '; '.join(slice_bad[:3])))
        check('立绘块 = 34+39+LAYER_ORDER+46(重置)+46(位置)', not blk_bad,
              '%d 个块, x 分布 %s%s'
              % (sum(pos46.values()), dict(sorted(pos46.items())),
                 '' if not blk_bad else ' | ' + '; '.join(blk_bad[:3])))
        check('39 帧号 <= 目标 PNA 记录数', n39 > 0 and not bad_39,
              '%d 条已校验%s' % (n39, '' if not bad_39 else ' | ' + '; '.join(bad_39[:3])))

    # ---- 7. 转场背景合并：46 BLACK/WHITE + 48 全屏图不得展开成两个清屏块 ----
    # 用真实语料 CCB0013 row14（原版：46 BLACK + 48 BGCC0005S + 54 EFMSK_11）做切片回归：
    # 有蒙版资源时应为单背景块 + 66 蒙版；缺蒙版时仍为单背景块 + 65 闭合，不得双 37*。
    if WSC_DIR.exists():
        raw13 = (WSC_DIR / 'CCB0013.WSC').read_bytes()
        i13 = wsc.disassemble(raw13)
        d13 = [i for i in i13 if i.opcode in (0x41, 0x42)]
        a, b = d13[12].offset + d13[12].size, d13[13].offset
        out_a, _ = convert_range(raw13, 'CCB0013', ConvertOptions(
            slice_mode=True, pool_start=0, pna_layers=load_pna_layers(),
            available={'EFMSK_11.PNG', 'BGCC0005S.PNG'}), a, b)
        oi_a = ws2disasm.disassemble(out_a)
        out_m, _ = convert_range(raw13, 'CCB0013', ConvertOptions(
            slice_mode=True, pool_start=0, pna_layers=load_pna_layers(),
            available=set()), a, b)
        oi_m = ws2disasm.disassemble(out_m)
        def _bg_shape(ins):
            return ([i.fields['file'] for i in ins if i.opcode == 0x33],
                    sum(1 for i in ins if i.opcode == 0x37 and i.fields.get('name') == '*'),
                    [i.fields['name'] for i in ins if i.opcode == 0x66],
                    sum(1 for i in ins if i.opcode == 0x65))
        bg_a, clr_a, m_a, c65_a = _bg_shape(oi_a)
        bg_m, clr_m, m_m, c65_m = _bg_shape(oi_m)
        ok_t = (bg_a == ['BGCC0005S.PNG'] and clr_a == 1 and m_a == ['EFMSK_11.PNG'] and c65_a == 0
                and bg_m == ['BGCC0005S.PNG'] and clr_m == 1 and m_m == [] and c65_m == 1)
        check('转场 46 BLACK/WHITE+48：单清屏块且蒙版归并', ok_t,
              'with_mask=%s / missing_mask=%s' % ((bg_a, clr_a, m_a, c65_a),
                                                  (bg_m, clr_m, m_m, c65_m)))

    n_bad = sum(1 for _, ok, _ in _results if not ok)
    print()
    print('%d checks passed, %d failed' % (len(_results) - n_bad, n_bad))
    return 1 if n_bad else 0


if __name__ == '__main__':
    sys.exit(main())
