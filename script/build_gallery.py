# -*- coding: utf-8 -*-
"""构建 H-CG 画廊扩展（Phase 2）：

1. 生成独立画廊扩展 PNA `SYS_GalleryCgH.pna` 写入 `asset/PChip.arc`（~1.2 MB，0 复制原版 8.7 MB 缩略图）：
   - L0..L2  = 从 Steam `SYS_GalleryCg.pna` 的 `PAGE 01`（L28/L17/L6）像素级互换 0/1 合成的 `PAGE 10` 三态按钮
   - L3..L18 = Page 10 的 16 组 H-CG on 缩略图（179×108，精确复刻原版 L53 外框 + 16:9 居中裁切）
   - L19..L34= Page 10 的 16 组 H-CG off 缩略图（177×106，精确复刻原版 L202 白框 + 31% 淡化）

2. 基于 `backup/Rio.arc::CG_PAGE.WS2` 重建扩展 `CG_PAGE.WS2` 写入 `asset/Rio.arc`：
   - 保留 Steam 原有 129 组 / 250 张 CG（组 1..129，B=1260..1509）
   - 在 Steam 组 35 / 37 / 114 末尾并入 3 张缺失差分（EVCC9006B / EVCC9007B / EVCC9004，B'=1684..1686）
   - 在组 129 末尾追加 Page 10 的 16 组 / 34 张 H-CG（组 130..145，B'=1650..1683）
   - 精确重算所有 `0x01.b` 与 `0x06` 文件内绝对偏移并修复尾表

3. 幂等向 `asset/Rio.arc` 中显示 `EVCC9XXX.PNG` 的剧情脚本注入隔离域解锁指令（`0x0b <A'> 01` + `0x0b <B'> 01`）：
   - 绝对不写入 Steam 域（`1120..1248` / `1260..1509`），绝对不调用 `CG_ACHIEVEMENT`
   - 完整重定基全脚本文件内绝对偏移（`01.a/b`、`02`、`06`、`0f` 内 `06`）并修复尾表
   - 幂等：重复运行检测到目标解锁指令已存在则跳过

用法（项目根目录）：
    mamba run -n EDA python script/build_gallery.py            # 预演
    mamba run -n EDA python script/build_gallery.py --write    # 落盘
    mamba run -n EDA python script/build_gallery.py --check    # 只读校验
"""
import argparse
import io
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

from PIL import Image  # noqa: E402
from tool import arcbuild, pna, ws2, ws2disasm  # noqa: E402

SPEC_PATH = ROOT / 'resource' / 'gallery_h_cgs.json'
BACKUP_RIO = ROOT / 'backup' / 'Rio.arc'
BACKUP_SG = ROOT / 'backup' / 'SysGraphic.arc'
ASSET_RIO = ROOT / 'asset' / 'Rio.arc'
ASSET_PCHIP = ROOT / 'asset' / 'PChip.arc'
H_PNA_NAME = 'SYS_GalleryCgH.pna'

PAGE10_POS = (196, 558)
THUMB_INNER_W = 161
THUMB_INNER_H = 90
OFF_WHITE_ALPHA = 0.31


def load_spec():
    return json.loads(SPEC_PATH.read_text(encoding='utf-8'))


def _make_page10_button(page01_png_bytes):
    """基于原版 `PAGE 01`（164×28）像素级互换 `0`(x=96..105) 与 `1`(x=107..112) 合成 `PAGE 10`。"""
    im = Image.open(io.BytesIO(page01_png_bytes)).convert('RGBA')
    assert im.size == (164, 28), f'PAGE 01 尺寸异常: {im.size}'
    # 取文本区内部纯净背景色（x=45, y=14 位于边框内左侧空白处）
    bg = im.getpixel((45, 14))
    glyph_0 = im.crop((96, 3, 106, 25))   # 10x22
    glyph_1 = im.crop((107, 3, 113, 25))  # 6x22

    out = im.copy()
    px = out.load()
    for y in range(3, 25):
        for x in range(95, 116):
            px[x, y] = bg
    # 将 "1" 放在 x=97..102，"0" 放在 x=105..114（保持与原版相同的字距与视觉居中）
    out.paste(glyph_1, (97, 3))
    out.paste(glyph_0, (105, 3))
    buf = io.BytesIO()
    out.save(buf, format='PNG')
    return buf.getvalue()


def _crop_16_9_center(im):
    """将 1280×960（4:3）CG 居中裁切为 1280×720（16:9，对齐游戏视口），再缩放到 161×90。"""
    w, h = im.size
    target_ratio = THUMB_INNER_W / THUMB_INNER_H
    if w / h < target_ratio:
        crop_h = int(round(w / target_ratio))
        top = (h - crop_h) // 2
        im = im.crop((0, top, w, top + crop_h))
    else:
        crop_w = int(round(h * target_ratio))
        left = (w - crop_w) // 2
        im = im.crop((left, 0, left + crop_w, h))
    return im.resize((THUMB_INNER_W, THUMB_INNER_H), Image.LANCZOS)


def _make_thumb_pair(cg_png_bytes, tpl_on, tpl_off):
    """用原版 L53/L202 外框模板生成像素风格一致的 on (179×108) 与 off (177×106) 缩略图。"""
    src = Image.open(io.BytesIO(cg_png_bytes)).convert('RGB')
    inner = _crop_16_9_center(src)

    on_im = tpl_on.copy()
    on_im.paste(inner.convert('RGBA'), (9, 9))
    buf_on = io.BytesIO()
    on_im.save(buf_on, format='PNG')

    # off 态：与纯白按 31% 混合（实测匹配原版 L53 vs L202 亮度差）
    white = Image.new('RGB', inner.size, (255, 255, 255))
    faded = Image.blend(inner, white, OFF_WHITE_ALPHA)
    off_im = tpl_off.copy()
    off_im.paste(faded.convert('RGBA'), (8, 8))
    buf_off = io.BytesIO()
    off_im.save(buf_off, format='PNG')

    return buf_on.getvalue(), buf_off.getvalue()


def build_gallery_pna(spec, pchip_map):
    """构建 35 图层 `SYS_GalleryCgH.pna` 并做严格回读验证。"""
    sg = {nb.decode('utf-16-le'): d for nb, d in arcbuild.read_raw(BACKUP_SG)}
    orig_cg = pna.parse(sg['SYS_GalleryCg.pna'], path='SYS_GalleryCg.pna')

    # 3 态 PAGE 10 按钮：L0=def/over(自 L28), L1=act(自 L17), L2=dis(自 L6)
    btn_pngs = [
        _make_page10_button(orig_cg.layers[28].data),
        _make_page10_button(orig_cg.layers[17].data),
        _make_page10_button(orig_cg.layers[6].data),
    ]

    # 从原版提取外框模板与 16 槽位坐标
    tpl_on = Image.open(io.BytesIO(orig_cg.layers[53].data)).convert('RGBA')
    tpl_off = Image.open(io.BytesIO(orig_cg.layers[202].data)).convert('RGBA')
    slot_on_xy = [(orig_cg.layers[53 + s].x, orig_cg.layers[53 + s].y) for s in range(16)]
    slot_off_xy = [(orig_cg.layers[202 + s].x, orig_cg.layers[202 + s].y) for s in range(16)]

    on_pngs, off_pngs = [], []
    groups = sorted(spec['page10_groups'], key=lambda g: g['slot'])
    assert len(groups) == 16 and [g['slot'] for g in groups] == list(range(1, 17))
    for g in groups:
        thumb_key = g['thumb'].upper()
        if thumb_key not in pchip_map:
            raise SystemExit(f'[ERR] PChip.arc 缺少缩略图源 {thumb_key}')
        on_b, off_b = _make_thumb_pair(pchip_map[thumb_key], tpl_on, tpl_off)
        on_pngs.append(on_b)
        off_pngs.append(off_b)

    # 组装 35 个图层：L0..2 按钮，L3..18 on 缩略图，L19..34 off 缩略图
    count = 35
    layers_list = []

    def add_layer(idx, x, y, png_bytes):
        w, h = pna.png_dimensions(png_bytes)
        layers_list.append(pna.Layer(
            index=idx, u0=0, layer_id=count - 1 - idx,
            x=x, y=y, width=w, height=h, reserved=0,
            opacity=1.0, offset=None, size=len(png_bytes), data=png_bytes,
        ))

    for k, b in enumerate(btn_pngs):
        add_layer(k, PAGE10_POS[0], PAGE10_POS[1], b)
    for s in range(16):
        add_layer(3 + s, slot_on_xy[s][0], slot_on_xy[s][1], on_pngs[s])
    for s in range(16):
        add_layer(19 + s, slot_off_xy[s][0], slot_off_xy[s][1], off_pngs[s])

    table_size_field = 44 * count + 12
    p_obj = pna.Pna(
        path=H_PNA_NAME, width=1280, height=720, count=count,
        layers=layers_list, data_start=0x14 + 40 * count,
        scanned=False, table_size_field=table_size_field,
    )
    blob = pna.serialize(p_obj)
    # 严格回读校验
    chk = pna.parse(blob, path=H_PNA_NAME + '(verify)')
    assert not chk.scanned and chk.count == 35 and len(chk.png_layers) == 35
    for l in chk.png_layers:
        assert pna.png_dimensions(l.data) == (l.width, l.height)
    return blob


# ---- CG_PAGE.WS2 结构化重建 ------------------------------------------------

def _pack_01(mode, vid, val, a, b):
    return b'\x01' + struct.pack('<BHfII', mode, vid, float(val), a, b)


def _pack_1c_open_cg(filename):
    return b'\x1copenCgBrowser\x00' + filename.encode('ascii') + b'\x00\x00\x00\x00'


def _pack_06(target):
    return b'\x06' + struct.pack('<I', target)


def _parse_vanilla_cg_page(raw_ws2):
    """解析 Steam 原版 CG_PAGE.WS2 → [(group_no, [(flag_b, filename), ...]), ...]。"""
    ins = ws2disasm.disassemble(ws2.decode(raw_ws2))
    groups = []
    cur_g = None
    cur_vars = []
    pending_b = None
    for x in ins:
        if x.opcode == 0x01 and x.fields.get('mode') == 130 and x.fields.get('id') == 105:
            if cur_g is not None:
                groups.append((cur_g, cur_vars))
            cur_g = int(round(x.fields['value']))
            cur_vars = []
            pending_b = None
        elif x.opcode == 0x01 and x.fields.get('mode') == 2:
            pending_b = x.fields['id']
        elif x.opcode == 0x1c and x.fields.get('name') == 'openCgBrowser':
            assert pending_b is not None and cur_g is not None
            cur_vars.append((pending_b, str(x.fields['name2'])))
            pending_b = None
    if cur_g is not None:
        groups.append((cur_g, cur_vars))
    return groups


def build_cg_page_ws2(spec, vanilla_cg_page_raw):
    """基于 Steam 原版 CG_PAGE.WS2 重建含 3 处并入差分 + 16 组 H-CG 的 CG_PAGE.WS2。"""
    groups = _parse_vanilla_cg_page(vanilla_cg_page_raw)
    assert len(groups) == 129, f'原版 CG_PAGE 应为 129 组，实测 {len(groups)}'

    merged_by_g = {}
    for mv in spec['merged_variants']:
        merged_by_g.setdefault(mv['steam_group_no'], []).append((mv['flag_b'], mv['file']))

    all_groups = []
    for gno, vlist in groups:
        new_vlist = list(vlist)
        if gno in merged_by_g:
            new_vlist.extend(merged_by_g[gno])
        all_groups.append((gno, new_vlist))

    for g in sorted(spec['page10_groups'], key=lambda x: x['group_no']):
        all_groups.append((g['group_no'], [(v['flag_b'], v['file']) for v in g['variants']]))

    # 两遍汇编计算精确偏移：每条变体块 = 01(B) + 1c(openCgBrowser) + 01(var99=-1) + 06(end)
    # 末尾终止符 = 05 ff 00 00 00 00 00 00 00 00（10 字节，与原版完全一致）
    tail_end_inst = b'\x05\xff' + b'\x00' * 8

    def assemble(end_off):
        out = bytearray()
        for gno, vlist in all_groups:
            # 预计算每条变体字节长度
            v_lens = [16 + len(_pack_1c_open_cg(fn)) + 16 + 5 for _, fn in vlist]
            group_hdr_off = len(out)
            next_group_off = group_hdr_off + 16 + sum(v_lens)
            out += _pack_01(130, 105, float(gno), 0, next_group_off)
            for (fb, fn), vlen in zip(vlist, v_lens):
                v_end = len(out) + vlen
                out += _pack_01(2, fb, 1.0, 0, v_end)
                out += _pack_1c_open_cg(fn)
                out += _pack_01(130, 99, -1.0, 0, v_end)
                out += _pack_06(end_off)
        return bytes(out)

    body_probe = assemble(0)
    end_off = len(body_probe)
    plain = assemble(end_off) + tail_end_inst
    # 保持与原版相同的 8 字节明文尾表（CG_PAGE 无 0x14 与 0x0f → (0, 0)）
    encoded = ws2.fix_trailer(ws2.encode(plain + b'\x00' * 8), plain + b'\x00' * 8)

    # 回读自检：解析完整且全部 01.b / 06 落在指令首字节
    dec = ws2.decode(encoded)
    ins = ws2disasm.disassemble(dec)
    assert sum(i.size for i in ins) == len(dec), 'CG_PAGE 重建指令长度不自洽'
    starts = {i.offset for i in ins}
    for i in ins:
        if i.opcode == 0x01 and i.fields.get('b'):
            assert i.fields['b'] in starts, f'CG_PAGE 01.b={i.fields["b"]} 未落指令首字节'
        elif i.opcode == 0x06:
            assert i.fields['target'] in starts, f'CG_PAGE 06 target={i.fields["target"]} 未落指令首字节'
    n_open = sum(1 for i in ins if i.opcode == 0x1c and i.fields.get('name') == 'openCgBrowser')
    assert n_open == 250 + 37, f'CG_PAGE openCgBrowser 应为 287，实测 {n_open}'
    return encoded, len(all_groups), n_open


# ---- 宿主脚本 EVCC9XXX 隔离域解锁注入 --------------------------------------

def _build_unlock_lookup(spec):
    """返回 {EVCC9XXX.PNG(大写): [待置位 flag_id 列表（升序且去重）]}。"""
    tbl = {}
    for g in spec['page10_groups']:
        fa = g['flag_a']
        for v in g['variants']:
            fids = [fa, v['flag_b']] + list(v.get('extra_flags') or [])
            # 保序去重
            uniq = []
            for f in fids:
                if f not in uniq:
                    uniq.append(f)
            tbl[v['file'].upper()] = uniq
    for mv in spec['merged_variants']:
        # 并入 Steam 现有组：只写隔离域 B'，严禁写 Steam A/B
        tbl[mv['file'].upper()] = [mv['flag_b']]
    return tbl


def _rebase_script(plain, insertions):
    """在解码态 ws2（不含末尾 8 字节尾表，或含尾表均可，插入点均在指令边界）按
    `insertions = [(offset, bytes_to_insert), ...]` 插入字节并重定基全部绝对偏移。"""
    if not insertions:
        return plain
    ins_list = ws2disasm.disassemble(plain)
    ins_map = {}
    for off, blob in insertions:
        ins_map[off] = ins_map.get(off, b'') + blob

    # 建立旧指令起点 → 新指令起点映射
    old_to_new = {}
    delta = 0
    for i in ins_list:
        if i.offset in ins_map:
            delta += len(ins_map[i.offset])
        old_to_new[i.offset] = i.offset + delta
    # 末尾（若存在跳转指向尾指令）
    old_to_new[len(plain)] = len(plain) + delta

    out = bytearray()
    for i in ins_list:
        if i.offset in ins_map:
            out += ins_map[i.offset]
        chunk = bytearray(plain[i.offset:i.offset + i.size])
        if i.opcode == 0x06:
            tgt = i.fields['target']
            assert tgt in old_to_new, f'0x06 目标 0x{tgt:x} 非指令边界'
            chunk[1:5] = struct.pack('<I', old_to_new[tgt])
        elif i.opcode == 0x02:
            tgt = i.fields['a']
            if tgt:
                assert tgt in old_to_new, f'0x02 目标 0x{tgt:x} 非指令边界'
                chunk[1:5] = struct.pack('<I', old_to_new[tgt])
        elif i.opcode == 0x01 and i.fields.get('mode') != 0:
            for field, pos in (('a', 8), ('b', 12)):
                v = i.fields.get(field) or 0
                if v:
                    assert v in old_to_new, f'0x01.{field} 目标 0x{v:x} 非指令边界'
                    chunk[pos:pos + 4] = struct.pack('<I', old_to_new[v])
        elif i.opcode == 0x0f:
            # 逐条目重定基 jump_op == 6 的目标偏移
            for ent in i.fields.get('entries') or []:
                if ent.get('jump_op') == 6:
                    tgt = ent['target']
                    assert tgt in old_to_new, f'0x0f 条目 0x06 目标 0x{tgt:x} 非指令边界'
                    joff = ent['jump_offset'] - i.offset
                    assert chunk[joff] == 0x06
                    chunk[joff + 1:joff + 5] = struct.pack('<I', old_to_new[tgt])
        out += chunk
    return bytes(out)


def inject_h_cg_flags(script_name, raw_ws2, unlock_tbl):
    """幂等注入 `0x0b <fid> 01` 到每个 `0x33 <slot> EVCC9XXX.PNG` 之后。返回 (新 raw_ws2, 注入处数)。"""
    plain = ws2.decode(raw_ws2)
    ins_list = ws2disasm.disassemble(plain)
    insertions = []
    injected = 0

    for idx, x in enumerate(ins_list):
        if x.opcode != 0x33:
            continue
        fn = (x.fields.get('file') or '').upper()
        want_flags = unlock_tbl.get(fn)
        if not want_flags:
            continue
        # 检查紧随其后的连续 0x0b 是否已经包含全部目标旗标（幂等判定）
        existing = set()
        k = idx + 1
        while k < len(ins_list) and ins_list[k].opcode == 0x0b:
            existing.add(ins_list[k].fields['id'])
            k += 1
        need = [f for f in want_flags if f not in existing]
        if not need:
            continue
        blob = b''.join(b'\x0b' + struct.pack('<H', f) + b'\x01' for f in need)
        insert_pos = x.offset + x.size
        insertions.append((insert_pos, blob))
        injected += len(need)

    if not insertions:
        return raw_ws2, 0

    new_plain = _rebase_script(plain, insertions)
    # 校验反汇编完整性与偏移合法性
    chk = ws2disasm.disassemble(new_plain)
    assert sum(i.size for i in chk) == len(new_plain), f'{script_name} 注入后反汇编长度不符'
    starts = {i.offset for i in chk}
    for i in chk:
        if i.opcode == 0x06:
            assert i.fields['target'] in starts
        elif i.opcode == 0x01 and i.fields.get('mode') != 0:
            for field in ('a', 'b'):
                v = i.fields.get(field) or 0
                if v:
                    assert v in starts, f'{script_name} 01.{field}={v} 越界'

    new_raw = ws2.fix_trailer(ws2.encode(new_plain), new_plain)
    return new_raw, injected


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--write', action='store_true', help='写入 asset/PChip.arc 与 asset/Rio.arc')
    ap.add_argument('--check', action='store_true', help='只读校验画廊产物')
    args = ap.parse_args()

    spec = load_spec()
    unlock_tbl = _build_unlock_lookup(spec)
    assert ASSET_PCHIP.exists(), f'缺少 {ASSET_PCHIP}，请先运行 build_restored_cgs.py'
    assert ASSET_RIO.exists(), f'缺少 {ASSET_RIO}'

    pchip_members = list(arcbuild.read_raw(ASSET_PCHIP))
    pchip_map = {n.decode('utf-16-le').upper(): d for n, d in pchip_members}

    h_pna_bytes = build_gallery_pna(spec, pchip_map)
    print(f'[画廊 PNA] {H_PNA_NAME}: 35 图层（PAGE 10 三态 + 16 组 on/off 缩略图），{len(h_pna_bytes):,} B')

    backup_rio = {n.decode('utf-16-le').upper(): d for n, d in arcbuild.read_raw(BACKUP_RIO)}
    new_cg_page, n_groups, n_open = build_cg_page_ws2(spec, backup_rio['CG_PAGE.WS2'])
    print(f'[CG_PAGE] {n_groups} 组 / {n_open} 条目（Steam 129 组 250 条 + H-CG 16 组 34 条 + 并入差分 3 条），{len(new_cg_page):,} B')

    rio_members = list(arcbuild.read_raw(ASSET_RIO))
    new_rio_members = []
    rio_dirty = False
    total_inj_flags = 0
    touched_scripts = []

    for nb, data in rio_members:
        nm = nb.decode('utf-16-le')
        up = nm.upper()
        if up == 'CG_PAGE.WS2':
            if data != new_cg_page:
                rio_dirty = True
            new_rio_members.append((nb, new_cg_page))
        elif up.endswith('.WS2'):
            updated, cnt = inject_h_cg_flags(nm, data, unlock_tbl)
            if cnt > 0:
                rio_dirty = True
                total_inj_flags += cnt
                touched_scripts.append((nm, cnt))
            new_rio_members.append((nb, updated))
        else:
            new_rio_members.append((nb, data))

    print(f'[宿主解锁注入] 待注入 {len(touched_scripts)} 个脚本共 {total_inj_flags} 条隔离域 0x0b 旗标')
    for nm, cnt in touched_scripts:
        print(f'  + {nm}: +{cnt} 条 0x0b')

    pchip_dirty = (pchip_map.get(H_PNA_NAME.upper()) != h_pna_bytes)

    if args.check:
        ok = True
        if pchip_dirty:
            print(f'[FAIL] asset/PChip.arc 缺少或过期的 {H_PNA_NAME}')
            ok = False
        if rio_dirty:
            print(f'[FAIL] asset/Rio.arc 中 CG_PAGE.WS2 或宿主解锁旗标未更新（待注入 {total_inj_flags} 条）')
            ok = False
        if ok:
            print('[OK] 画廊 PNA、CG_PAGE.WS2 与宿主隔离域解锁旗标全部就绪且幂等一致')
        return 0 if ok else 1

    if not args.write:
        print('[预演] 未写盘；加 --write 落盘')
        return 0

    if pchip_dirty:
        out_pchip = [(nb, d) for nb, d in pchip_members if nb.decode('utf-16-le').upper() != H_PNA_NAME.upper()]
        out_pchip.append((H_PNA_NAME.encode('utf-16-le'), h_pna_bytes))
        arcbuild.write_arc(out_pchip, ASSET_PCHIP)
        arcbuild.verify(ASSET_PCHIP, expect_count=len(out_pchip))
        print(f'[写盘] asset/PChip.arc: {len(out_pchip)} 成员（{ASSET_PCHIP.stat().st_size / 1024 / 1024:.2f} MB）')
    else:
        print('[跳过] asset/PChip.arc 中的 SYS_GalleryCgH.pna 已是最新')

    if rio_dirty:
        arcbuild.write_arc(new_rio_members, ASSET_RIO)
        arcbuild.verify(ASSET_RIO, expect_count=len(new_rio_members))
        print(f'[写盘] asset/Rio.arc: {len(new_rio_members)} 成员（{ASSET_RIO.stat().st_size / 1024 / 1024:.2f} MB）')
    else:
        print('[跳过] asset/Rio.arc 中的 CG_PAGE.WS2 与宿主解锁旗标已是最新')

    return 0


if __name__ == '__main__':
    sys.exit(main())
