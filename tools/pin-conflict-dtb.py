#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pin-conflict-dtb.py —— 对编译后的 DTB 做引脚正交检查

两个检查项：
  1) pinctrl 冲突：两个「已启用」节点各自的功能引脚组落到同一个 pad
     → 后 probe 的那个必失败（pinctrl core 返回 -EBUSY 或互相覆盖）
  2) GPIO 属性冲突：某节点以 *-gpio(s) 申请一个 pad，而另一个节点已用
     pinctrl 把它配置成外设功能
     → gpio_request 返回 -EBUSY，外设功能也会被破坏

判定依据是设备树里的真实数据（rockchip,pins = <bank pin func flags>），
不看注释、不看文档，因此可以当 CI 门槛用。

用法: pin-conflict-dtb.py <a.dtb> [b.dtb ...] [--warn-only]
退出码: 有冲突且未加 --warn-only 时为 1
"""

import struct
import sys
import collections

GPIO_BANKS = {0xfd8a0000: 0, 0xfec20000: 1, 0xfec30000: 2,
              0xfec40000: 3, 0xfec50000: 4}
PIN_LABEL = "ABCD"


def align4(n):
    return (n + 3) & ~3


def parse_fdt(data):
    """极简 FDT 解析：返回 (nodes, phandles)。nodes = [(path, props_dict, children_names)]"""
    magic, totalsize, off_struct, off_strings = struct.unpack(">IIII", data[:16])
    if magic != 0xD00DFEED:
        raise SystemExit("不是 FDT 文件（magic 0x%08x）" % magic)

    strings_blob = data[off_strings:]
    strings = {}
    pos = 0
    cur = 0
    while cur < len(strings_blob):
        end = strings_blob.find(b"\x00", cur)
        if end < 0:
            break
        strings[cur] = strings_blob[cur:end].decode("latin-1")
        cur = end + 1

    def sname(off):
        return strings.get(off, "")

    nodes = []
    stack = []
    p = off_struct
    props = {}
    path = ""
    phandles = {}
    while p < off_struct + (totalsize - off_struct):
        tok = struct.unpack(">I", data[p:p + 4])[0]
        p += 4
        if tok == 1:  # FDT_BEGIN_NODE
            end = data.find(b"\x00", p)
            name = data[p:end].decode("latin-1")
            p = align4(end + 1)
            full = path + ("/" + name if name else "")
            stack.append((full, props))
            path = full
            props = {}
        elif tok == 2:  # FDT_END_NODE
            full, _ = stack.pop()
            nodes.append((full, props))
            if "phandle" in props and len(props["phandle"]) == 4:
                phandles[struct.unpack(">I", props["phandle"])[0]] = full
            path = stack[-1][0] if stack else ""
            props = stack[-1][1] if stack else {}
        elif tok == 3:  # FDT_PROP
            ln, nameoff = struct.unpack(">II", data[p:p + 8])
            p += 8
            props[sname(nameoff)] = data[p:p + ln]
            p = align4(p + ln)
        elif tok == 4:
            continue
        elif tok == 9:
            break
    return nodes, phandles


def u32s(b):
    if not b or len(b) % 4:
        return []
    return list(struct.unpack(">%dI" % (len(b) // 4), b))


def pin_name(bank, pin):
    return "GPIO%d_%s%d" % (bank, PIN_LABEL[pin // 8], pin % 8)


def analyze(dtb):
    data = open(dtb, "rb").read()
    nodes, phandles = parse_fdt(data)
    by_path = dict(nodes)

    def enabled(nprops):
        st = nprops.get("status")
        if st is None:
            return True
        return st.rstrip(b"\x00").decode("latin-1") not in ("disabled", "fail", "fail-sss")

    def bank_of(path):
        r = by_path.get(path, {}).get("reg")
        c = u32s(r)
        if len(c) >= 2 and c[0] in GPIO_BANKS:
            return GPIO_BANKS[c[0]]
        return None

    # pinctrl 占用
    pinmux = collections.defaultdict(list)   # (bank,pin) -> [node, group]
    for path, props in nodes:
        if not enabled(props):
            continue
        for k, v in props.items():
            if not k.startswith("pinctrl-") or k in ("pinctrl-names",):
                continue
            for ph in u32s(v):
                gp = phandles.get(ph)
                if not gp:
                    continue
                rp = by_path.get(gp, {}).get("rockchip,pins")
                nums = u32s(rp)
                for i in range(0, len(nums) - 3, 4):
                    bk, pin = nums[i], nums[i + 1]
                    pinmux[(bk, pin)].append((path, gp.rsplit("/", 1)[-1]))

    conflicts = []
    for k, users in sorted(pinmux.items()):
        distinct = sorted(set(u[0] for u in users))
        if len(distinct) > 1:
            conflicts.append(("FUNC", k, users))

    # GPIO 属性 vs 已配置的外设功能
    gpio_conflicts = []
    SKIP = {"phandle", "pinctrl-0", "pinctrl-1", "pinctrl-2", "pinctrl-3"}
    for path, props in nodes:
        if not enabled(props):
            continue
        for k, v in props.items():
            if k in SKIP or k == "rockchip,pins":
                continue
            if not (k.endswith("-gpio") or k.endswith("-gpios") or k == "gpios"
                    or k.endswith("-gpio-0") or k == "gpio"):
                continue
            if "regulator" in k or "supply" in k:
                continue
            cells = u32s(v)
            for i in range(0, len(cells) - 1, 3):
                gp = phandles.get(cells[i])
                if not gp:
                    continue
                bk = bank_of(gp)
                if bk is None:
                    continue
                pin = cells[i + 1]
                if pin > 31:
                    continue
                holders = pinmux.get((bk, pin), [])
                holders = [(n, g) for (n, g) in holders if n != path]
                if holders:
                    gpio_conflicts.append((path, k, (bk, pin), holders))

    return pinmux, conflicts, gpio_conflicts


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    warn_only = "--warn-only" in sys.argv
    if not args:
        raise SystemExit("用法: pin-conflict-dtb.py <dtb> [...] [--warn-only]")

    bad = 0
    for dtb in args:
        pinmux, conflicts, gpio_conflicts = analyze(dtb)
        name = dtb.rsplit("/", 1)[-1]
        print("== %s : 已占用 pad %d 个 ==" % (name, len(pinmux)))
        if not conflicts and not gpio_conflicts:
            print("   PASS  无跨节点引脚冲突")
            continue
        for kind, pin, users in conflicts:
            print("   FAIL  %s 功能冲突：%s" % (pin_name(*pin), pin_name(*pin)))
            for p, g in users:
                print("         %s   [%s]" % (p, g))
            bad = 1
        for path, prop, pin, holders in gpio_conflicts:
            print("   FAIL  %s 被 %s 以 %s 申请，但已被外设占用：" % (pin_name(*pin), path, prop))
            for p, g in holders:
                print("         %s   [%s]" % (p, g))
            bad = 1

    if bad and not warn_only:
        print("!! 存在引脚冲突")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
