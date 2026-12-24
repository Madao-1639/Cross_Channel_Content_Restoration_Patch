# -*- coding: utf-8 -*-
"""原版 WSC 立绘位号 ↔ Steam WS2 具名图层的精确映射层。

原版引擎语义（`CROSSCHANNEL.exe` handler `sub_40BF0D` / `sub_40C818`）：

* `0x48` 把资源装进 **slot u8@0**（0..5），并把该槽 visible 置 1（立即上屏）；
  `x u16@1`、`y u16@3` 字面值；文件名从第 11 字节起。
* `0x49 <slot> <flag>` 只改该槽 visible（`flag != 0` → 1，否则 0）；不改变槽内资源。
* `0xa1` 只更新该槽位置（不改资源/可见性）。
* `0x46`（非 `CG_BACK`）把**全部槽**的 visible 置 0，但**保留槽内资源缓存**；
  后续 `49 b=1` 可以重新显示原槽内容（实证见 `doc/engine-mechanics.md`）。
* 绘制按槽号 0..5 升序逐层叠加（`sub_41BBE0` / `sub_42E010` 的槽循环 `0x150` 步长）。
* 槽内资源被覆盖时旧资源直接消失（含非立绘整屏图 `48`）。

Steam WS2 引擎语义：

* `34 <名> <PNA> 01 01` / `39 <名> ...` / `46 <名> ...` / `37 <名>` 都按**具名层句柄**寻址；
  图层按 `LAYER_ORDER` 的名单序排列绘制（`st01` … `st12` 升序，号大在上）。
* 图层句柄名本身没有角色含义 —— 原版位号→Steam 槽名没有固定对应，必须由**宿主实际在屏图层**
  与本片段的原版语义共同决定。

因此本模块让转换器先发**占位符**（与原版位号一一对应），在插入宿主脚本时按真实图层状态解析：

* `sqNN`（bind placeholder，N=原版 slot 号）：`34`/`39`/`46` 共用的目标层占位符。解析时按
  原版 slot 持久映射到实际 `stNN`；同一槽覆盖复用同一 WS2 槽（保持原版覆盖语义）。
* 隐藏事件 `49 b=0`：按原版槽当前保存的资源族（名前 4 字符，如 `TCYM`）清除宿主当前
  真正挂着该族的槽。两种 token：
  - `sx<bit><FAM>`（如 `sx4TCYM`）——嵌入族名，供逐行 stage 独立解析；
  - `sd<bit:02>`（如 `sd04`）——同长 token，供带内部跳转偏移的切片解析（调用方给
    切片起点前原版每槽的族表，随 34 占位符的族更新）。
* `smNN` / `smN<FAM>`：`0xa1` 位置更新的层名占位符。

解析器 `PortraitResolverState` 用统一的 `layers={槽: LayerInfo}` 状态表维护宿主当前绑定
（族、文件、来源 `native`/`inj`、本格原生标记、口型 c9 标记）以及 `inj_bg`、原版位号映射
`srcmap={bit: stNN}` / `srcfam={bit: 族}` / `owner={stNN: bit}`。所有解析均基于精确状态，
不使用角色槽位/位号启发式。
"""
import re
import struct

from tool import ws2disasm

PORTRAIT_RE = re.compile(r'^T[CB]')


def portrait_bit(ins):
    """`0x48` 原版位号：操作数首字节（`slot u8@0`）。"""
    p = ins.fields.get('params') or ''
    try:
        return int(p[:2], 16)
    except ValueError:
        return None


def portrait_x_raw(ins):
    """`0x48` 的 `x` 字面值（有符号 u16 的原始位型）。"""
    p = bytes.fromhex(ins.fields.get('params') or '')
    return int.from_bytes(p[1:3], 'little') if len(p) >= 3 else 0


def step_wsc_state(state, ins):
    """把一条原版 WSC 指令的立绘状态演进应用到 `state`（统一原语）。

    `state`：`{bit: {'name','family','x_raw','visible','por'}}`。
    `0x48` 无论是否立绘都覆写该槽；`0x49` 只改可见性；`0xa1` 更新位置；
    `0x46`（非 `CG_BACK`）只把所有槽的 `visible` 置 False，保留槽内资源缓存。
    """
    if ins.opcode == 0x48:
        nm = ins.fields.get('name', '')
        bit = portrait_bit(ins)
        if bit is None:
            return
        state[bit] = {'name': nm, 'family': nm[:4].upper(),
                      'x_raw': portrait_x_raw(ins), 'visible': True,
                      'por': bool(PORTRAIT_RE.match(nm))}
    elif ins.opcode == 0x49:
        bit = ins.fields.get('a')
        s = state.get(bit)
        if s is not None:
            s['visible'] = bool(ins.fields.get('b'))
    elif ins.opcode == 0xa1:
        bit = ins.fields.get('a')
        s = state.get(bit)
        if s is not None:
            x = ins.fields.get('x')
            if x is not None:
                s['x_raw'] = x
    elif ins.opcode == 0x46:
        nm = (ins.fields.get('name') or '').upper()
        if nm != 'CG_BACK':
            for s in state.values():
                s['visible'] = False


def scan_actions(instrs):
    """按原版引擎语义预扫整脚本，返回 `{offset: action}`。

    action:
      - `('hide', bit, family, name)`：该 `49 b=0` 使 visible 1→0（有效隐藏）；
      - `('show', bit, dict(name,x_raw,family))`：该 `49 b=1` 使原来隐藏的槽重新显示；
      - `('move', bit, x, family, name)`：该 `a1` 改变可见立绘槽位置。
    原生已隐藏再隐藏、显示已显示等无状态变化的事件不产生 action（合法 no-op）。
    `0x46` 只清可见性、不发 hide action（转换器对它发整屏图像块 `37 *`，自身清全部立绘层）。
    """
    state = {}
    actions = {}
    for i in instrs:
        if i.opcode == 0xa1:
            bit = i.fields.get('a')
            x = i.fields.get('x')
            s = state.get(bit)
            if s and s['por'] and s['visible'] and x is not None and x != s['x_raw']:
                actions[i.offset] = ('move', bit, x, s['family'], s['name'])
            step_wsc_state(state, i)
        elif i.opcode == 0x49:
            bit = i.fields.get('a')
            flag = bool(i.fields.get('b'))
            s = state.get(bit)
            if s:
                if flag and s['por'] and not s['visible']:
                    actions[i.offset] = ('show', bit, dict(s))
                elif not flag and s['por'] and s['visible']:
                    actions[i.offset] = ('hide', bit, s['family'], s['name'])
            step_wsc_state(state, i)
        else:
            step_wsc_state(state, i)
    return actions


def visible_slot_frames(instrs, target_offset):
    """原版某对白偏移之前**在屏**的立绘槽：[(bit, name, x_raw)]（含 48/a1 最新 x）。"""
    state = {}
    for i in instrs:
        if i.offset >= target_offset:
            break
        step_wsc_state(state, i)
    return [(b, s['name'], s['x_raw']) for b, s in sorted(state.items())
            if s['visible'] and s['por']]


def dialogue_families(instrs):
    """每句对话（`14`/`41`/`42`）执行前的**可见立绘族**集合 tuple（按原版精确状态机）。"""
    state = {}
    out = []
    for i in instrs:
        step_wsc_state(state, i)
        if i.opcode in (0x41, 0x42):
            out.append(tuple(sorted(s['family'] for s in state.values()
                                    if s['visible'] and s['por'])))
    return out


def slot_families_before(instrs, end_offset):
    """原版某偏移之前各槽最新加载的立绘族（含已隐藏槽；非立绘覆盖即删除）。"""
    state = {}
    for i in instrs:
        if i.offset >= end_offset:
            break
        step_wsc_state(state, i)
    return {bit: s['family'] for bit, s in state.items() if s['por']}


def rendered_slots_by_row(instrs, rename, inventory):
    """按转换器真实渲染语义逐句算出在屏立绘快照（每句一个列表）。

    每项是 `{'bit', 'name', 'fam', 'pna', 'x_raw'}`；`x_raw` 交给调用方按目标行动作
    `scene_portrait_x -> position_override -> steam_x` 量化。语义与 `tool/writer.py`
    的解析器一致：
      - `0x48` 立绘且目标在 `inventory` ⇒ 更新该槽渲染；目标缺失 ⇒ 保留旧值；
      - `0x48` 非立绘 或 `0x46`（非 `CG_BACK`）⇒ `rendered.clear()`（图像块 `37 *`）；
      - `0x49 b=0` ⇒ 清除该槽渲染；
      - `0x49 b=1` ⇒ 只要槽缓存里仍是立绘且目标存在、当前未渲染，即重新显示缓存；
      - `0xa1` ⇒ 若该槽在渲染且目标存在，更新其 `x_raw`。
    `inventory` 为 None 时视为全部存在。
    """
    state = {}
    rendered = {}
    out = []

    def target_ok(name):
        if inventory is None:
            return True
        rn = rename.get(name, name)
        return (rn + '.PNA').upper() in inventory

    def snapshot_from_state(bit, s):
        nm = s['name']
        rn = rename.get(nm, nm)
        return {'bit': bit, 'name': nm, 'fam': s['family'],
                'pna': rn + '.PNA', 'x_raw': s['x_raw']}

    for i in instrs:
        op = i.opcode
        if op == 0x48:
            nm = i.fields.get('name', '')
            bit = portrait_bit(i)
            if bit is not None and PORTRAIT_RE.match(nm):
                if target_ok(nm):
                    rn = rename.get(nm, nm)
                    rendered[bit] = {'bit': bit, 'name': nm,
                                     'fam': nm[:4].upper(),
                                     'pna': rn + '.PNA',
                                     'x_raw': portrait_x_raw(i)}
            elif bit is not None:
                rendered.clear()
            step_wsc_state(state, i)
        elif op == 0x46:
            nm = (i.fields.get('name') or '').upper()
            if nm != 'CG_BACK':
                rendered.clear()
            step_wsc_state(state, i)
        elif op == 0x49:
            bit = i.fields.get('a')
            flag = bool(i.fields.get('b'))
            step_wsc_state(state, i)
            if not flag:
                rendered.pop(bit, None)
            else:
                s = state.get(bit)
                if s and s['por'] and bit not in rendered and target_ok(s['name']):
                    rendered[bit] = snapshot_from_state(bit, s)
        elif op == 0xa1:
            bit = i.fields.get('a')
            x = i.fields.get('x')
            step_wsc_state(state, i)
            r = rendered.get(bit)
            if r is not None and x is not None and target_ok(r['name']):
                r['x_raw'] = x
        else:
            step_wsc_state(state, i)
        if op in (0x41, 0x42):
            out.append([dict(rendered[b]) for b in sorted(rendered)])
    return out


def bind_token(bit):
    return 'sq%02d' % bit


def clear_token_family(bit, family):
    return 'sx%d%s' % (bit, family)


def clear_token_bit(bit):
    return 'sd%02d' % bit


def move_token_bit(bit):
    return 'sm%02d' % bit


def move_token_family(bit, family):
    return 'sm%d%s' % (bit, family)


_BIND_RE = re.compile(r'^sq(\d\d)$')
_MOVE_B_RE = re.compile(r'^sm(\d\d)$')
_MOVE_F_RE = re.compile(r'^sm(\d)([A-Z0-9]{4})$')
_CLEAR_F_RE = re.compile(r'^sx(\d)([A-Z0-9]{4})$')
_CLEAR_B_RE = re.compile(r'^sd(\d\d)$')

ST_SLOTS = tuple('st%02d' % n for n in range(1, 13))


def _name_of_raw(raw):
    """opcode 后第一个 NUL 终止串（`34/37/39/46` 的槽名）。"""
    e = raw.find(0, 1)
    if e < 0:
        return '', len(raw)
    try:
        return raw[1:e].decode('ascii'), e
    except UnicodeDecodeError:
        return '', e


def _replace_name(raw, new_name):
    e = raw.find(0, 1)
    if e < 0:
        return raw
    return raw[:1] + new_name.encode('ascii') + raw[e:]


def _st_num(slot):
    try:
        return int(slot[2:])
    except (ValueError, IndexError):
        return 999


class LayerInfo:
    """单个 WS2 具名层的状态。"""

    __slots__ = ('family', 'file', 'origin', 'native_this_cell', 'has_c9')

    def __init__(self, family='', file='', origin='native',
                 native_this_cell=False, has_c9=False):
        self.family = family
        self.file = file
        self.origin = origin
        self.native_this_cell = native_this_cell
        self.has_c9 = has_c9

    def clone(self):
        return LayerInfo(self.family, self.file, self.origin,
                         self.native_this_cell, self.has_c9)


class PortraitResolverState:
    """宿主流式图层状态 + 注入占位符解析器（由 writer / splice 共用）。"""

    def __init__(self, bound=None, inj=None, inj_bg=None,
                 srcmap=None, srcfam=None, owner=None, warnings=None,
                 layers=None):
        self.layers = {}       # {stNN: LayerInfo}
        if layers:
            for slot, li in layers.items():
                self.layers[slot] = li.clone() if isinstance(li, LayerInfo) else LayerInfo(**li)
        if bound:
            for slot, fam in bound.items():
                if slot not in self.layers:
                    self.layers[slot] = LayerInfo(family=fam, origin='native')
        if inj:
            for slot in inj:
                if slot in self.layers:
                    self.layers[slot].origin = 'inj'
        self.inj_bg = set(inj_bg or ())
        self.srcmap = dict(srcmap or {})                  # {原版bit: stNN}
        self.srcfam = dict(srcfam or {})                  # {原版bit: FAMILY}
        self.owner = dict(owner or {})                    # {stNN: bit}
        self.warnings = warnings if warnings is not None else []

    # -- 兼容只读视图 ----------------------------------------------------
    @property
    def bound(self):
        return {slot: li.family for slot, li in self.layers.items()}

    @property
    def inj(self):
        return {slot for slot, li in self.layers.items() if li.origin == 'inj'}

    # -- 统一状态变更原语 ------------------------------------------------
    def bind(self, slot, family, file='', origin='inj', native_this_cell=False):
        self.layers[slot] = LayerInfo(family, file, origin, native_this_cell, False)

    def clear(self, slot):
        if slot == '*':
            self.layers.clear()
            self.inj_bg.clear()
            self.srcmap.clear()
            self.owner.clear()
            return
        self.layers.pop(slot, None)
        self.inj_bg.discard(slot)
        self._drop_slot_links(slot)

    def mark_c9(self, name):
        nm = (name or '').lower()
        li = self.layers.get(name) or self.layers.get(nm)
        if li is not None:
            li.has_c9 = True

    def end_cell(self):
        for li in self.layers.values():
            li.native_this_cell = False

    def clone(self):
        return PortraitResolverState(
            layers={s: li.clone() for s, li in self.layers.items()},
            inj_bg=set(self.inj_bg),
            srcmap=dict(self.srcmap),
            srcfam=dict(self.srcfam),
            owner=dict(self.owner),
            warnings=list(self.warnings))

    # -- 宿主原生指令同步 ------------------------------------------------
    def note_native_bind(self, slot, family, file=''):
        self.bind(slot, family, file, origin='native', native_this_cell=True)
        self._drop_slot_links(slot)

    def note_native_clear(self, name):
        nm = (name or '').lower()
        if nm == '*':
            self.clear('*')
        else:
            self.clear(name if name in self.layers else nm)

    def _drop_slot_links(self, slot):
        if self.owner.get(slot) is not None:
            self.owner.pop(slot, None)
        for b, s in list(self.srcmap.items()):
            if s == slot:
                self.srcmap.pop(b, None)

    # -- 解析辅助 --------------------------------------------------------
    def _choose_target(self, bit, family):
        cur = self.srcmap.get(bit)
        # 1) 该源位号当前仍绑在某个活动槽上（同族或同 owner）→ 就地复用（覆盖语义）
        if cur and cur in self.layers and \
                (self.layers[cur].family == family or self.owner.get(cur) == bit):
            return cur, [s for s, li in sorted(self.layers.items())
                         if li.family == family and s != cur]
        if cur and cur in self.layers and self.owner.get(cur) != bit:
            # 当前槽被宿主别的角色占用：不能覆盖
            self.srcmap.pop(bit, None)
        # 2) 优先沿用宿主**当前正在屏**的同族槽（精确族匹配，不猜）；这比复用一个
        #    已清掉的历史槽更贴合 Steam 骨架原生绑定，避免注入重复图层/重复绑槽。
        adopt = sorted((s for s, li in self.layers.items()
                        if li.family == family and self.owner.get(s) in (None, bit)),
                       key=_st_num)
        if adopt:
            target = adopt[0]
            return target, [s for s in adopt[1:]]
        # 3) 源位号此前映射过、槽当前空闲 → 复用该槽（保持原版槽身份/顺序）
        if cur:
            return cur, []
        # 全新分配：按原版位号顺序保持 WS2 层序（号大在上）
        busy = set(self.layers) | {s for b, s in self.srcmap.items() if b != bit}
        free = [s for s in ST_SLOTS if s not in busy]
        if not free:
            # 12 个 st 被占满：清理非原版归属的槽里最靠上的一个（极端情况）
            self.warnings.append('portrait slots full; reusing st12')
            target = 'st12'
            return target, []
        lo, hi = 0, 99
        for b2, s in self.srcmap.items():
            if b2 < bit:
                lo = max(lo, _st_num(s))
            elif b2 > bit:
                hi = min(hi, _st_num(s))
        cand = [s for s in free if lo < _st_num(s) < hi]
        pool = cand or free
        ideal = 2 * bit + 1
        target = min(pool, key=lambda s: (abs(_st_num(s) - ideal), _st_num(s)))
        return target, []

    # -- 单条占位解析 ----------------------------------------------------
    def resolve_bind(self, bit, family):
        target, extras = self._choose_target(bit, family)
        old = self.srcmap.get(bit)
        if old and old != target and self.owner.get(old) == bit:
            self.owner.pop(old, None)
        self.srcmap[bit] = target
        self.srcfam[bit] = family
        self.owner[target] = bit
        for b2, s in list(self.srcmap.items()):
            if s == target and b2 != bit:
                self.srcmap.pop(b2, None)
        return target, extras

    def resolve_slot_name(self, bit):
        if bit in self.srcmap:
            return self.srcmap[bit]
        return None

    def resolve_existing(self, bit, family=None):
        """给 `46` 位置更新找原版位号当前对应的宿主槽（可见层）；找不到时发一条空槽占位。
        """
        cur = self.srcmap.get(bit)
        if cur and (cur in self.layers or self.owner.get(cur) == bit):
            return cur
        if family:
            matches = sorted((s for s, li in self.layers.items()
                              if li.family == family), key=_st_num)
            if matches:
                target = matches[0]
                self.srcmap[bit] = target
                self.srcfam[bit] = family
                self.owner[target] = bit
                return target
        if cur:
            return cur
        free = next((s for s in ST_SLOTS if s not in self.layers), None)
        if free:
            self.srcmap[bit] = free
            if family:
                self.srcfam[bit] = family
            return free
        return 'st12'

    def resolve_clear_family(self, bit, family):
        own = self.srcmap.get(bit)
        if own and own in self.layers and self.layers[own].family == family:
            slots = [own]
        else:
            slots = sorted((s for s, li in self.layers.items()
                            if li.family == family), key=_st_num)
        for s in slots:
            self.clear(s)
        if slots:
            # 记住原版该位号对应的 WS2 槽，后续 show/rebind 复用它
            self.srcmap[bit] = slots[0]
            self.srcfam[bit] = family
        return slots

    def note_after_bind(self, slot, family, bit):
        self.bind(slot, family, origin='inj')
        self.owner[slot] = bit
        self.srcmap[bit] = slot
        self.srcfam[bit] = family

    def note_after_clear(self, slot):
        self.clear(slot)


def host_bound_from_plain(plain_ws2):
    """从宿主已解码 WS2 流恢复当前图层绑定 `{stNN: 族}`（供切片解析前初始化）。"""
    bound = {}
    for x in ws2disasm.disassemble(plain_ws2):
        if x.opcode == 0x34:
            slot = _raw_slot(x)
            if slot:
                bound[slot] = (x.fields.get('file') or '')[:4].upper()
        elif x.opcode == 0x37:
            nm = (x.fields.get('name') or '').lower()
            if nm == '*':
                bound.clear()
            else:
                bound.pop(x.fields.get('name') or '', None)
                bound.pop(nm, None)
    return bound


def _raw_slot(x):
    """`34` 的完整槽名（反汇编器把首字节拆成 tag）。"""
    t = x.fields.get('tag')
    s = x.fields.get('slot') or ''
    if isinstance(t, int) and s:
        return chr(t) + s
    return s


_BOUNDARY_OPS = {0x14, 0x41, 0x42, 0x4a, 0x82, 0x02, 0x06, 0x07, 0x09, 0xff}


def cancel_immediate_loads(instrs):
    """`48 <slotid>` 后在同一展示边界前就 `49 <同slot> b=0` 的「装上即隐藏」对。

    引擎一次流内按指令修改状态，视觉批次只有在等待/下一句前才呈现；这种 48+49 对
    不产生可见帧。返回 `{load_offset: (hide_offset, prev_family, prev_visible)}`。
    （用于转换器：跳过加载并让随后的隐藏只清原占位内容的旧族/槽，避免 WS2 同批自毁。）
    """
    out = {}
    state = {}
    for k, i in enumerate(instrs):
        if i.opcode == 0x48:
            nm = i.fields.get('name', '')
            if PORTRAIT_RE.match(nm):
                bit = portrait_bit(i)
                if bit is not None:
                    prev = state.get(bit)
                    prev_por = bool(prev and prev.get('por'))
                    prev_fam = prev['family'] if prev_por else None
                    prev_vis = bool(prev_por and prev['visible'])
                    for j in instrs[k + 1:]:
                        if j.opcode in _BOUNDARY_OPS or j.opcode == 0x46:
                            break
                        if j.opcode == 0x48:
                            if not PORTRAIT_RE.match(j.fields.get('name') or ''):
                                break
                            if portrait_bit(j) == bit:
                                break
                            continue
                        if j.opcode == 0x49 and j.fields.get('a') == bit:
                            if not bool(j.fields.get('b')):
                                out[i.offset] = (j.offset, prev_fam, prev_vis)
                            break
            step_wsc_state(state, i)
        else:
            step_wsc_state(state, i)
    return out


def effective_clear_actions(instrs):
    """按原版精确语义列出会输出 `37` 的 `49 b=0`：`{offset: ('hide', bit, family, name)}`。

    被 `cancel_immediate_loads` 取消的「装上即隐藏」：若加载前槽本来不可见 ⇒ 无可见变化
    直接跳过；若加载前可见旧族 ⇒ 隐藏需清旧族（替换被取消加载的新族）。
    """
    acts = scan_actions(instrs)
    canc = cancel_immediate_loads(instrs)
    by_hide = {ho: (pf, pv) for (_lo, (ho, pf, pv)) in canc.items()}
    out = {}
    for off, act in acts.items():
        if act[0] != 'hide':
            continue
        if off in by_hide:
            pf, pv = by_hide[off]
            if pv and pf:
                out[off] = ('hide', act[1], pf, act[3])
            continue
        out[off] = act
    return out


def seam_clear_slots(plain_ws2, families):
    """某 WS2 流在**最后一句对话**时仍在屏、且族名在 `families` 内的槽名列表。"""
    on = {}           # slot -> family (当前活跃层)
    snap = {}
    last_idx = None
    for idx, x in enumerate(ws2disasm.disassemble(plain_ws2)):
        if x.opcode == 0x34:
            slot = _raw_slot(x)
            if slot:
                on[slot] = (x.fields.get('file') or '')[:4].upper()
        elif x.opcode == 0x39:
            nm = x.fields.get('name') or ''
            if nm and nm not in on:
                on[nm] = ''
        elif x.opcode == 0x37:
            nm = (x.fields.get('name') or '').lower()
            if nm == '*':
                on.clear()
            else:
                on.pop(x.fields.get('name') or '', None)
                on.pop(nm, None)
        elif x.opcode == 0x14:
            last_idx, snap = idx, dict(on)
    if last_idx is None:
        return []
    fams = {(f or '').upper() for f in families}
    return sorted(s for s, f in snap.items() if f in fams)


def resolve_slice_tokens(blob, st):
    """切片占位符解析：严格 1:1 等长替换（供带内部绝对偏移的切片）。

    不发射 `emit_clear_slots` 包装；出现 `extras` 非空、非等长占位符
    （`smN族`/`sxN族`）、`sdNN` 匹配多个槽或无空闲槽发 no-op 时直接抛错。
    """
    ins = ws2disasm.disassemble(blob)
    if not ins:
        return blob
    out = bytearray()
    for x in ins:
        raw = blob[x.offset:x.offset + x.size]
        op = x.opcode
        if op == 0x34:
            nm, _ = _name_of_raw(raw)
            m = _BIND_RE.match(nm)
            fname = x.fields.get('file', '')
            family = fname[:4].upper()
            if m:
                bit = int(m.group(1))
                target, extras = st.resolve_bind(bit, family)
                if extras:
                    raise ValueError('切片 34 %s 同族多余槽 %s（无法等长清槽）' % (nm, extras))
                raw = _replace_name(raw, target)
                out += raw
                st.note_after_bind(target, family, bit)
            else:
                # 非占位符 34（防御性追踪；正常切片产物不会出现）
                st.bind(nm, family, file=fname, origin='inj')
                st._drop_slot_links(nm)
                out += raw
            continue
        if op in (0x39, 0x46):
            nm, _ = _name_of_raw(raw)
            m = _BIND_RE.match(nm)
            if m:
                bit = int(m.group(1))
                target = st.resolve_slot_name(bit)
                if target:
                    raw = _replace_name(raw, target)
                else:
                    st.warnings.append('portrait placeholder %s before bind' % nm)
                out += raw
            elif op == 0x46:
                mf = _MOVE_F_RE.match(nm)
                mb = _MOVE_B_RE.match(nm)
                if mf or mb:
                    if mf:
                        raise ValueError('切片 46 非等长占位符 %s' % nm)
                    bit = int(mb.group(1))
                    family = st.srcfam.get(bit)
                    target = st.resolve_existing(bit, family)
                    raw = _replace_name(raw, target)
                out += raw
            else:
                out += raw
            continue
        if op == 0x37:
            nm, _ = _name_of_raw(raw)
            mf = _CLEAR_F_RE.match(nm)
            mb = _CLEAR_B_RE.match(nm) if not mf else None
            if mf or mb:
                if mf:
                    raise ValueError('切片 37 非等长占位符 %s' % nm)
                bit = int(mb.group(1))
                family = st.srcfam.get(bit)
                if not family:
                    st.warnings.append('symbolic clear %s has no family' % nm)
                    out += raw
                    continue
                slots = st.resolve_clear_family(bit, family)
                if len(slots) > 1:
                    raise ValueError('切片 37 %s 匹配多个槽 %s（无法等长清槽）' % (nm, slots))
                if slots:
                    raw = _replace_name(raw, slots[0])
                else:
                    free = next((s for s in ST_SLOTS if s not in st.layers), None)
                    if free is None:
                        raise ValueError('切片 37 %s 无空闲槽可发 no-op' % nm)
                    raw = _replace_name(raw, free)
                out += raw
            else:
                out += raw
                if nm == '*':
                    st.clear('*')
                else:
                    st.clear(nm if nm in st.layers else nm.lower())
            continue
        if op == 0x33:
            s33 = (x.fields.get('slot') or '').lower()
            if s33 in ('bg01', 'bg02'):
                st.inj_bg.add(s33)
            out += raw
            continue
        out += raw
    if len(out) != len(blob):
        raise ValueError('切片占位符解析改变长度 %d -> %d' % (len(blob), len(out)))
    return bytes(out)


def resolve_stage_stream(blob, st, frozen_fams=()):
    """写盘期占位符解析（逐行 stage / 接缝），支持按族整实体跳过与空批剔除。

    `frozen_fams`：宿主本句刚原生绑定的族集合。命中时跳过该族的
    `34/39/46 sqNN`、`46 smN<FAM>`、`37 sxN<FAM>`（整实体），并在每个
    `64...65/66` 闭合时丢弃不含任何有效 `33/34/37/46/66` 动作的空壳批。
    """
    ins = ws2disasm.disassemble(blob)
    if not ins:
        return blob
    frozen = {str(f).upper() for f in (frozen_fams or ())}
    frozen_bits = set()
    out = bytearray()
    in_batch = False
    buf = bytearray()
    buf_action = False

    def put(raw_bytes, action=False):
        nonlocal buf_action
        if in_batch:
            buf.extend(raw_bytes)
            if action:
                buf_action = True
        else:
            out.extend(raw_bytes)

    def emit_clear_slots(slots):
        if not slots:
            return
        raw = b''.join(b'\x37' + s.encode('ascii') + b'\x00' for s in slots)
        if in_batch:
            put(raw, action=True)
        else:
            put(b'\x64\x00' + raw + b'\x65\x00\x00\x00'
                + struct.pack('<f', 0.5) + bytes(6), action=True)
        for s in slots:
            st.note_after_clear(s)

    for x in ins:
        raw = blob[x.offset:x.offset + x.size]
        op = x.opcode
        if op == 0x64:
            if in_batch:
                if buf_action:
                    out.extend(buf)
                buf = bytearray()
                buf_action = False
            in_batch = True
            buf = bytearray(raw)
            buf_action = False
            continue
        if op in (0x65, 0x66):
            if in_batch:
                buf.extend(raw)
                if op == 0x66:
                    buf_action = True
                if buf_action:
                    out.extend(buf)
                buf = bytearray()
                buf_action = False
                in_batch = False
            else:
                out.extend(raw)
            continue
        if op == 0x34:
            nm, _ = _name_of_raw(raw)
            m = _BIND_RE.match(nm)
            fname = x.fields.get('file', '')
            family = fname[:4].upper()
            if m:
                bit = int(m.group(1))
                if family in frozen:
                    frozen_bits.add(bit)
                    continue
                frozen_bits.discard(bit)
                target, extras = st.resolve_bind(bit, family)
                inj_extras = [s for s in extras
                              if s in st.layers and st.layers[s].origin == 'inj']
                emit_clear_slots(inj_extras)
                raw = _replace_name(raw, target)
                put(raw, action=True)
                st.note_after_bind(target, family, bit)
            else:
                if family in frozen:
                    continue
                extras = [s for s, li in sorted(st.layers.items())
                          if li.family == family and s != nm and li.origin == 'inj']
                emit_clear_slots(extras)
                put(raw, action=True)
                st.bind(nm, family, file=fname, origin='inj')
                st._drop_slot_links(nm)
            continue
        if op == 0x39:
            nm, _ = _name_of_raw(raw)
            m = _BIND_RE.match(nm)
            if m:
                bit = int(m.group(1))
                if bit in frozen_bits:
                    continue
                target = st.resolve_slot_name(bit)
                if target:
                    raw = _replace_name(raw, target)
                else:
                    st.warnings.append('portrait placeholder %s before bind' % nm)
            put(raw, action=False)
            continue
        if op == 0x46:
            nm, _ = _name_of_raw(raw)
            m = _BIND_RE.match(nm)
            if m:
                bit = int(m.group(1))
                if bit in frozen_bits:
                    continue
                target = st.resolve_slot_name(bit)
                if target:
                    raw = _replace_name(raw, target)
                else:
                    st.warnings.append('portrait placeholder %s before bind' % nm)
                put(raw, action=True)
                continue
            mf = _MOVE_F_RE.match(nm)
            mb = _MOVE_B_RE.match(nm)
            if mf or mb:
                if mf:
                    bit = int(mf.group(1))
                    family = mf.group(2).upper()
                else:
                    bit = int(mb.group(1))
                    family = (st.srcfam.get(bit) or '').upper()
                if family in frozen or (mb and bit in frozen_bits):
                    continue
                target = st.resolve_existing(bit, family)
                put(_replace_name(raw, target), action=True)
            else:
                put(raw, action=True)
            continue
        if op == 0x37:
            nm, _ = _name_of_raw(raw)
            mf = _CLEAR_F_RE.match(nm)
            mb = _CLEAR_B_RE.match(nm) if not mf else None
            if mf or mb:
                if mf:
                    bit = int(mf.group(1))
                    family = mf.group(2).upper()
                else:
                    bit = int(mb.group(1))
                    family = (st.srcfam.get(bit) or '').upper()
                if family in frozen or (mb and bit in frozen_bits):
                    continue
                if not family:
                    st.warnings.append('symbolic clear %s has no family' % nm)
                    continue
                slots = st.resolve_clear_family(bit, family)
                if slots:
                    put(b''.join(b'\x37' + s.encode('ascii') + b'\x00'
                                 for s in slots), action=True)
            else:
                put(raw, action=True)
                if nm == '*':
                    st.clear('*')
                    frozen_bits.clear()
                else:
                    st.clear(nm if nm in st.layers else nm.lower())
            continue
        if op == 0x33:
            s33 = (x.fields.get('slot') or '').lower()
            if s33 in ('bg01', 'bg02'):
                st.inj_bg.add(s33)
            put(raw, action=True)
            continue
        put(raw, action=False)
    if in_batch and buf_action:
        out.extend(buf)
    return bytes(out)


def resolve_injected(blob, st):
    """`resolve_stage_stream` 的兼容薄包装（旧调用名）。"""
    return resolve_stage_stream(blob, st)
