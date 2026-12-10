#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pin-conflict-dtb.py —— 对编译后的 DTB 做引脚正交检查

解析器复用 tools/fdt-edit.py（已通过 1555 节点逐字节往返自证），
避免自己再写一份 FDT 解析器带来的属性归属风险。

两个检查项：
  1) pinctrl 功能冲突：两个「已启用」节点的 pinctrl 组落到同一个 pad
     → 后 probe 的那个必失败（pinctrl core 返回 -EBUSY 或互相覆盖）
  2) GPIO 属性冲突：某节点以 *-gpio(s) 申请一个 pad，而另一个节点已用
     pinctrl 把它配置成外设功能
     → gpio_request 返回 -EBUSY，外设功能也被破坏

判定依据是设备树里的 rockchip,pins = <bank pin func flags>，
不看注释、不看文档，可以当 CI 门槛。

用法: pin-conflict-dtb.py <a.dtb> [b.dtb ...] [--warn-only]
退出码: 有冲突且未加 --warn-only 时为 1
"""

import collections
import importlib.util
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PIN_LABEL = "ABCD"

# GPIO 控制器 reg 基址 -> bank 号（RK3588）
GPIO_BANKS = {0xFD8A0000: 0, 0xFEC20000: 1, 0xFEC30000: 2,
              0xFEC40000: 3, 0xFEC50000: 4}


def _load_fdtedit():
    spec = importlib.util.spec_from_file_location(
        "fdt_edit", os.path.join(HERE, "fdt-edit.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fdt_edit = _load_fdtedit()


def u32s(b):
    if not b or len(b) % 4:
        return []
    return list(struct.unpack(">%dI" % (len(b) // 4), b))


def pin_name(bank, pin):
    return "GPIO%d_%s%d" % (bank, PIN_LABEL[pin // 8], pin % 8)


def analyze(dtb):
    model = fdt_edit.parse(open(dtb, "rb").read())
    walk = list(model["root"].walk())          # [(path, Node)]
    by_path = dict(walk)

    ph2path = {}
    for path, node in walk:
        v = node.get("phandle")
        if v and len(v) == 4:
            ph2path[struct.unpack(">I", v)[0]] = path

    def enabled(node):
        st = node.get("status")
        if st is None:
            return True
        return st.rstrip(b"\x00").decode("latin-1") not in (
            "disabled", "fail", "fail-sss")

    def bank_of(path):
        node = by_path.get(path)
        if node is None:
            return None
        reg = u32s(node.get("reg"))
        if len(reg) >= 2 and reg[0] in GPIO_BANKS:
            return GPIO_BANKS[reg[0]]
        return None

    # ---- 1. pinctrl 占用 ----
    pinmux = collections.defaultdict(list)      # (bank,pin) -> [(path, group)]
    for path, node in walk:
        if not enabled(node):
            continue
        for name, val in node.props:
            if not name.startswith("pinctrl-") or name == "pinctrl-names":
                continue
            for ph in u32s(val):
                gp = ph2path.get(ph)
                if not gp:
                    continue
                grp = by_path.get(gp)
                if grp is None:
                    continue
                nums = u32s(grp.get("rockchip,pins"))
                for i in range(0, len(nums) - 3, 4):
                    pinmux[(nums[i], nums[i + 1])].append(
                        (path, gp.rsplit("/", 1)[-1]))

    func_conflicts = []
    for pin, users in sorted(pinmux.items()):
        if len(set(u[0] for u in users)) > 1:
            func_conflicts.append((pin, users))

    # ---- 2. GPIO 属性 vs 外设功能 ----
    gpio_conflicts = []
    for path, node in walk:
        if not enabled(node):
            continue
        for name, val in node.props:
            if name.startswith("pinctrl-"):
                continue
            if not (name.endswith("-gpio") or name.endswith("-gpios")
                    or name in ("gpios", "gpio")):
                continue
            cells = u32s(val)
            for i in range(0, len(cells) - 1, 3):
                gp = ph2path.get(cells[i])
                if not gp:
                    continue
                bank = bank_of(gp)
                if bank is None:
                    continue
                pin = cells[i + 1]
                if pin > 31:
                    continue
                holders = [(n, g) for (n, g) in pinmux.get((bank, pin), [])
                           if n != path]
                if holders:
                    gpio_conflicts.append(((bank, pin), path, name, holders))

    return pinmux, func_conflicts, gpio_conflicts


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    warn_only = "--warn-only" in sys.argv
    if not args:
        raise SystemExit("用法: pin-conflict-dtb.py <dtb> [...] [--warn-only]")

    bad = 0
    for dtb in args:
        pinmux, func_conflicts, gpio_conflicts = analyze(dtb)
        print("== %s : 已占用 pad %d 个 ==" % (dtb.rsplit("/", 1)[-1], len(pinmux)))
        if not func_conflicts and not gpio_conflicts:
            print("   PASS  无跨节点引脚冲突")
            continue
        for pin, users in func_conflicts:
            print("   FAIL  %s 被多个外设功能占用" % pin_name(*pin))
            for p, g in users:
                print("         %s   [%s]" % (p, g))
            bad = 1
        for pin, path, prop, holders in gpio_conflicts:
            print("   FAIL  %s : %s 以 %s 申请，但已被外设功能占用"
                  % (pin_name(*pin), path, prop))
            for p, g in holders:
                print("         %s   [%s]" % (p, g))
            bad = 1

    if bad and not warn_only:
        print("!! 存在引脚冲突")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
