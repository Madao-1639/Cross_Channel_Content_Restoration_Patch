# -*- coding: utf-8 -*-
"""从原版 `Chip.arc` 恢复 Steam 缺失的 `EFMSK_*.PNG` 蒙版，写入根目录层 `asset/Graphic.arc`。

背景：原版 WSC 的 `0x54 <EFMSK_xx>` 是画面转场蒙版；Steam 归档只保留了 41 个同名 PNG，
原版语料引用的 `EFMSK_03/09/11/21` 缺失（随 H 场景等一并删除）。缺少资源时转换器
`emit_mask()` 只能跳过蒙版，转场语义会退化成普通切背景；恢复为合法灰度 PNG 后，
`66 <EFMSK_xx.PNG>` 才可正常发射。

做法：
  1. 扫 `resource/corpus/wsc/*.WSC` 收集所有 `0x54` 蒙版名；
  2. 以 `backup/Graphic.arc`（Steam 原档）为基线，找出缺失且由语料引用的蒙版；
  3. 从原版 `Chip.arc` 的 `<名>.MSK` 用 `tool.wipf.decode_gray()` 解码（WIPF/LZSS，
     800×600 8-bit 灰度），按 LANCZOS 放大到 Steam 画布 `1280×720`，编码为标准 PNG；
  4. 按「Steam 原档成员顺序 + 追加缺失蒙版」写完整根层归档 `asset/Graphic.arc`。
     语言包层 `asset/zh-CN/Graphic.arc` 仍只放 3 张汉化整屏图，不改本步。

幂等：目标内容不变时 `arcbuild.write_arc` 不替换文件。原版归档缺失即中止。
用法：`python script/build_missing_masks.py --write`
"""
import argparse
import io
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if hasattr(sys.stdout, 'buffer'):
    sys.stdout.reconfigure(encoding='utf-8')

from PIL import Image  # noqa: E402

from tool import arcbuild, wipf, wsc  # noqa: E402

BACKUP = ROOT / 'backup' / 'Graphic.arc'
TARGET = ROOT / 'asset' / 'Graphic.arc'
CORPUS = ROOT / 'resource' / 'corpus' / 'wsc'
MASK_SIZE = (1280, 720)


def source_chip():
    env = os.environ.get('CROSS_ORIGINAL_CHIP')
    if env:
        p = Path(env)
        if p.exists():
            return p
        raise SystemExit('[中止] CROSS_ORIGINAL_CHIP=%s 不存在' % env)
    p = ROOT.parent / 'CROSS_CHANNEL_Original' / 'Chip.arc'
    if p.exists():
        return p
    raise SystemExit('[中止] 找不到原版 Chip.arc；设置 CROSS_ORIGINAL_CHIP 或放到 %s' % p)


def referenced_masks():
    names = set()
    for p in sorted(CORPUS.glob('*.WSC')):
        for ins in wsc.disassemble(p.read_bytes()):
            if ins.opcode == 0x54:
                name = (ins.fields.get('name') or '').upper()
                if name:
                    names.add(name)
    return names


def make_mask_png(msk_bytes):
    width, height, gray = wipf.decode_gray(msk_bytes)
    im = Image.frombytes('L', (width, height), gray)
    if im.size != MASK_SIZE:
        im = im.resize(MASK_SIZE, Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, 'PNG', dpi=(300, 300))
    return buf.getvalue()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--write', action='store_true', help='写入 asset/Graphic.arc（缺省只预演）')
    args = ap.parse_args()

    backup_members = arcbuild.read_raw(BACKUP)
    backup_names = {nb.decode('utf-16-le').upper() for nb, _ in backup_members}
    want = referenced_masks()
    missing = sorted(n for n in want if (n + '.PNG') not in backup_names)
    if not missing:
        print('[OK] 语料引用的蒙版在 Steam 原档中全部存在（%d 个）' % len(want))
        return 0

    orig_path = source_chip()
    orig = {nb.decode('ascii'): d for nb, d in arcbuild.read_old_arc(orig_path)}
    added = []
    for name in missing:
        msk = name + '.MSK'
        if msk not in orig:
            raise SystemExit('[中止] 语料引用蒙版 %s，Steam 原档缺失且原版 Chip.arc 无 %s' % (name, msk))
        png = make_mask_png(orig[msk])
        with Image.open(io.BytesIO(png)) as im:
            if im.size != MASK_SIZE or im.mode != 'L':
                raise SystemExit('[中止] %s 生成结果异常: %s %s' % (name, im.size, im.mode))
        added.append((name + '.PNG', png))
        print('  [蒙版] %s <- %s (%d B PNG)' % (name + '.PNG', msk, len(png)))

    if not args.write:
        print('[预演] 待补 %d 个蒙版；加 --write 落盘' % len(added))
        return 0

    members = list(backup_members)
    members.extend((name.encode('utf-16-le'), data) for name, data in added)
    arcbuild.write_arc(members, TARGET)
    arcbuild.verify(TARGET, expect_count=len(members))
    print('[写盘] asset/Graphic.arc: %d 成员（Steam 原档 %d + 恢复蒙版 %d）'
          % (len(members), len(backup_members), len(added)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
