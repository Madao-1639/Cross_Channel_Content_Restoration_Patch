# -*- coding: utf-8 -*-
"""应用 `resource/script_bugfixes.json` 的官方脚本定点修补（写入根层 `asset/Rio.arc`）。

用法（项目根目录）：
    python script/apply_script_bugfixes.py --check   # 只读检查当前状态
    python script/apply_script_bugfixes.py --write   # 幂等修补 asset/Rio.arc 并回读校验
"""
import argparse
import collections
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

from tool import arcbuild, layers, script_bugfix as SB, ws2  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--rio', default=str(layers.base_arc('Rio.arc')))
    args = ap.parse_args()

    rio_path = Path(args.rio)
    rules = SB.load_rules()
    by_script = collections.defaultdict(list)
    for r in rules:
        by_script[r['script'].upper()].append(r)

    raw_members = list(arcbuild.read_raw(rio_path))
    member_idx = {nb.decode('utf-16-le').upper(): i for i, (nb, _) in enumerate(raw_members)}

    changed = []
    total_applied = total_already = 0
    for sc, sc_rules in sorted(by_script.items()):
        if sc not in member_idx:
            raise SystemExit('[中止] %s 不在 %s 中' % (sc, rio_path))
        i = member_idx[sc]
        nb, data = raw_members[i]
        old_dec = ws2.decode(data)
        new_dec, applied, already = SB.apply_rules_to_decoded(old_dec, sc_rules)
        total_applied += len(applied)
        total_already += len(already)
        if applied:
            new_raw = ws2.fix_trailer(ws2.encode(new_dec), decoded=new_dec)
            raw_members[i] = (nb, new_raw)
            changed.append((sc, applied, len(data), len(new_raw)))
            print('  [修补] %-18s %s（%d -> %d 字节）' % (sc, ', '.join(applied), len(data), len(new_raw)))
        else:
            print('  [跳过] %-18s 均已修补（%s）' % (sc, ', '.join(already)))

    if args.check:
        rio_map = {nb.decode('utf-16-le').upper(): d for nb, d in raw_members}
        n_r, n_s, errs = SB.verify_rules_on_rio(rio_map, rules)
        if errs:
            for e in errs:
                print('  [FAIL] %s' % e)
            return 1
        print('[--check] 通过：%d 条规则 / %d 个脚本校验通过（本次待应用 %d，已应用 %d）'
              % (n_r, n_s, total_applied, total_already))
        return 0

    if not args.write:
        print('（未指定 --write，仅预览：待应用 %d，已应用 %d）' % (total_applied, total_already))
        return 0

    if not changed:
        print('（全部 %d 条官方脚本修补已就位，无需重写 %s）' % (total_already, rio_path))
    else:
        layers.write_layer(rio_path, raw_members, expect_count=len(raw_members))
        print('[写入] 已更新 %s（修补 %d 个脚本、%d 条规则）' % (rio_path, len(changed), total_applied))

    back_map = {nb.decode('utf-16-le').upper(): d for nb, d in arcbuild.read_raw(rio_path)}
    n_r, n_s, errs = SB.verify_rules_on_rio(back_map, rules)
    if errs:
        for e in errs:
            print('  [FAIL] %s' % e)
        raise SystemExit('[失败] 回读校验未通过')
    print('[回读] 全部 %d 条规则与全库 %d 个脚本槽名校验通过' % (n_r, n_s))
    return 0


if __name__ == '__main__':
    sys.exit(main())
