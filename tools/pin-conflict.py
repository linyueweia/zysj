#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pin-conflict.py -- RK3588 设备树引脚占用正交分析

用途：在修改网口/SATA 配置前，先确认目标 pinmux 组是否与其他已启用外设冲突。
RK3588 同一个物理引脚只能有一种功能，网口和 SATA 出问题十次有九次是引脚被抢。

用法：
    python tools/pin-conflict.py dts/rk3588-zysj2288a-v10.dts gmac0 gmac1 sata0

分析三件事：
  1. 指定 pin 组被哪些「已启用」节点以 pinctrl 方式占用
  2. 指定 pin 组被哪些节点的 GPIO 引用（gpio = <&gpioX N flag>）占用
  3. 该 pin 组的父节点是否已启用（pinmux 只在父节点 okay 时生效）
"""
import re
import sys

GPIO_BANK = {
    "gpio@fd8a0000": 0, "gpio@fec20000": 1, "gpio@fec30000": 2,
    "gpio@fec40000": 3, "gpio@fec50000": 4,
}
BANK_NAME = {0: "GPIO0", 1: "GPIO1", 2: "GPIO2", 3: "GPIO3", 4: "GPIO4"}
LETTERS = "ABCD"


def pin_name(bank, pin):
    return "%s_%s%d" % (BANK_NAME[bank], LETTERS[pin // 8], pin % 8)


def parse_blocks(text):
    """行式状态机：返回 [(缩进层级, 节点名, 节点体内文本, 起始行号)]。

    不能靠正则匹配「xxx {」——属性值里也可能出现花括号，会把属性行误认成节点，
    进而把 phandle 全部解析错（曾因此得出「所有引脚空闲」的错误结论）。
    """
    out = []
    stack = []          # [indent, name, body_lines, line_no]
    for ln, line in enumerate(text.split('\n')):
        s = line.strip()
        if not s:
            continue
        if s == '};' or s == '}':
            if stack:
                indent, name, body, st = stack.pop()
                out.append((indent, name, '\n'.join(body), st))
            continue
        # 节点声明行：以 { 结尾，且 { 之前没有 =（排除属性赋值）
        head = s.split('{')[0]
        if s.endswith('{') and '=' not in head and head.strip():
            indent = len(line) - len(line.lstrip('\t'))
            stack.append([indent, head.strip(), [], ln])
            continue
        if stack:
            stack[-1][2].append(line)
    return out


def prop(body, name):
    m = re.search(r'(?m)^[ \t]*' + re.escape(name) + r'[ \t]*=[ \t]*(.*?);', body, re.S)
    return m.group(1).strip() if m else None


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    path, targets = sys.argv[1], sys.argv[2:]
    text = open(path, encoding="utf-8", errors="replace").read()
    text_nc = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    blocks = parse_blocks(text_nc)

    # --- phandle -> 节点名 ---
    ph2name = {}
    for lvl, name, body, _ in blocks:
        p = prop(body, "phandle")
        if p:
            try:
                ph2name[int(p.strip("<> "), 16)] = name
            except ValueError:
                pass

    # --- pin 组定义: 组名 -> [(bank,pin,func)] ---
    groups = {}
    for lvl, name, body, _ in blocks:
        rp = prop(body, "rockchip,pins")
        if not rp:
            continue
        nums = [int(x, 16) if x.startswith("0x") else int(x)
                for x in re.findall(r'0x[0-9a-fA-F]+|\b\d+\b', rp)]
        trip = [(nums[i], nums[i + 1], nums[i + 2]) for i in range(0, len(nums) - 2, 4)]
        groups[name] = trip

    # --- pinctrl phandle -> 组名 ---
    ph2group = {}
    for lvl, name, body, _ in blocks:
        if name in groups:
            p = prop(body, "phandle")
            if p:
                try:
                    ph2group[int(p.strip("<> "), 16)] = name
                except ValueError:
                    pass

    # --- 节点状态 ---
    def status_of(name):
        for lvl, n, body, _ in blocks:
            if n == name:
                s = prop(body, "status")
                # 无 status 属性 = 默认启用
                return s.strip('"') if s else "okay(default)"
        return None

    # --- 遍历所有节点: pinctrl 引用 + gpio 引用 ---
    pin_users = {}   # (bank,pin) -> [(组名/来源, 节点名, status)]
    for lvl, name, body, _ in blocks:
        st = prop(body, "status")
        st = st.strip('"') if st else "okay(default)"
        # pinctrl-N = <&ph ...>
        for m in re.finditer(r'(?m)^[ \t]*pinctrl-\d+[ \t]*=[ \t]*<(.*?)>;', body, re.S):
            for tok in re.findall(r'0x[0-9a-fA-F]+', m.group(1)):
                g = ph2group.get(int(tok, 16))
                if not g:
                    continue
                for (b, p, f) in groups[g]:
                    pin_users.setdefault((b, p), []).append((g, name, st, "pinctrl"))
        # GPIO 引用：属性值三元组首元素是 GPIO 控制器 phandle。
        # 用「值」判断而不是属性名 —— 自定义驱动常写成 xxx_pwr / xxx_en 而不带 -gpio 后缀。
        for m in re.finditer(r'(?m)^[ \t]*([A-Za-z0-9_,\-]+)[ \t]*=[ \t]*<(.*?)>;', body, re.S):
            pname = m.group(1)
            if pname in ("phandle", "pinctrl-0", "pinctrl-1", "pinctrl-2", "pinctrl-3",
                         "rockchip,pins", "reg", "clocks", "resets", "interrupts",
                         "assigned-clocks", "phys", "power-domains", "memory-region"):
                continue
            toks = re.findall(r'0x[0-9a-fA-F]+|\b\d+\b', m.group(2))
            for i in range(0, len(toks) - 2, 3):
                ph = int(toks[i], 16) if toks[i].startswith("0x") else int(toks[i])
                nm = ph2name.get(ph, "")
                if nm not in GPIO_BANK:
                    continue
                pin = int(toks[i + 1], 16) if toks[i + 1].startswith("0x") else int(toks[i + 1])
                if not 0 <= pin <= 31:
                    continue
                pin_users.setdefault((GPIO_BANK[nm], pin), []).append(
                    ("%s[%s]" % (pname, name), name, st, "gpio"))

    # --- 目标分析 ---
    print("设备树: %s" % path)
    print("识别 pin 组 %d 个，GPIO 控制器 %d 个\n" % (len(groups), len(GPIO_BANK)))

    for tgt in targets:
        if tgt not in groups:
            print("!! 找不到 pin 组 %r" % tgt)
            continue
        pins = groups[tgt]
        # 父节点状态：gmac0 -> /pinctrl/gmac0
        parent_st = status_of(tgt)
        print("=" * 72)
        print("pin 组 %s —— %d 个引脚，父节点状态 = %s" % (tgt, len(pins), parent_st))
        for (b, p, f) in pins:
            users = pin_users.get((b, p), [])
            act = [u for u in users if u[2].startswith("okay")]
            other = [u for u in users if not u[2].startswith("okay")]
            tag = "空闲" if not users else ("%d 处占用" % len(users))
            print("  %-9s func=%d  %s" % (pin_name(b, p), f, tag))
            for (g, node, st, kind) in users:
                flag = "  <<< 冲突" if (st.startswith("okay") and node != tgt) else ""
                print("      %-34s node=%-22s status=%-14s [%s]%s"
                      % (g, node, st, kind, flag))
        print()

    # --- 冲突汇总 ---
    print("=" * 72)
    print("冲突汇总（目标组 vs 其它已启用使用者）")
    for tgt in targets:
        if tgt not in groups:
            continue
        bad = 0
        for (b, p, f) in groups[tgt]:
            for (g, node, st, kind) in pin_users.get((b, p), []):
                if st.startswith("okay") and node != tgt and g != tgt:
                    print("  %-9s (%s) 被 %s / %s 占用" % (pin_name(b, p), tgt, node, g))
                    bad += 1
        if bad == 0:
            print("  %s: 无冲突" % tgt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
