#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify-dtsi.py -- 校验手工写的板级 dtsi 是否能在原厂 dtb 上正确落地

为什么需要它：仓库里没有 dtc（Windows 侧被沙箱挡住 WSL），无法用 `make dtbs` 编译
验证。但 dtsi 出错的地方是高度可枚举的，全部可以用机器查：

  1. 引用的每个 &label 是否真实存在（label 拼错一个字母 → 内核编译直接失败）
  2. /delete-property/ 的属性是否真的在原节点里（删不存在的属性 → dtc 报错）
  3. 目标 pinmux 组在「让位之后」是否真的零冲突（这是本项目的核心诉求）
  4. dtsi 里设为 disabled 的节点，能覆盖掉多少原本的冲突

用法：
    python tools/verify-dtsi.py dts/rk3588-zysj2288a-v10.dts dts/zysj-2288a-net-sata.dtsi

退出码 0 = 全部通过；1 = 有问题。
"""
import re
import sys

GPIO_BANK = {
    "gpio@fd8a0000": 0, "gpio@fec20000": 1, "gpio@fec30000": 2,
    "gpio@fec40000": 3, "gpio@fec50000": 4,
}
BANK_NAME = {0: "GPIO0", 1: "GPIO1", 2: "GPIO2", 3: "GPIO3", 4: "GPIO4"}
LETTERS = "ABCD"

# dtsi 里要检查是不是「网络功能组」的 pinctrl 组名
NET_GROUPS = [
    "gmac0-miim", "gmac0-tx-bus2", "gmac0-rx-bus2", "gmac0-rgmii-clk", "gmac0-rgmii-bus",
    "gmac1-miim", "gmac1-tx-bus2", "gmac1-rx-bus2", "gmac1-rgmii-clk", "gmac1-rgmii-bus",
]


def pin_name(bank, pin):
    return "%s_%s%d" % (BANK_NAME[bank], LETTERS[pin // 8], pin % 8)


def strip_comments(text):
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    text = re.sub(r'(?m)^[ \t]*//.*$', '', text)
    return text


def parse_blocks(text):
    """行式状态机解析，返回带绝对路径的节点列表。

    之前踩过的坑：用正则匹配「xxx {」会把含花括号的属性行当成节点，
    一次吞掉 1554 条脏块、phandle 全丢。这里只认「以 { 结尾且 = 不在 { 之前」的行。
    """
    out = []
    stack = []          # [indent, name, body, line, path]
    for ln, line in enumerate(text.split('\n')):
        s = line.strip()
        if not s:
            continue
        if s in ('};', '}'):
            if stack:
                indent, name, body, st, path = stack.pop()
                out.append({"indent": indent, "name": name, "body": '\n'.join(body),
                            "line": st, "path": path})
            continue
        head = s.split('{')[0]
        if s.endswith('{') and '=' not in head and head.strip():
            indent = len(line) - len(line.lstrip('\t'))
            name = head.strip()
            parent = stack[-1][4] if stack else ""
            if parent in ("", "/"):
                path = "/" + name if name != "/" else "/"
            else:
                path = parent + "/" + name
            if parent == "/" and name == "/":
                path = "/"
            stack.append([indent, name, [], ln, path])
            continue
        if stack:
            stack[-1][2].append(line)
    return out


def prop(body, name):
    m = re.search(r'(?m)^[ \t]*' + re.escape(name) + r'[ \t]*=[ \t]*(.*?);', body, re.S)
    return m.group(1).strip() if m else None


def status_of(body):
    s = prop(body, "status")
    return s.strip('"') if s else "okay(default)"


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    base_path, dtsi_path = sys.argv[1], sys.argv[2:]

    base = strip_comments(open(sys.argv[1], encoding="utf-8", errors="replace").read())
    blocks = parse_blocks(base)
    by_path = {b["path"]: b for b in blocks}

    # ---------- phandle -> path ----------
    ph2path, ph2body = {}, {}
    for b in blocks:
        p = prop(b["body"], "phandle")
        if p:
            try:
                ph = int(p.strip("<> "), 16)
                ph2path[ph] = b["path"]
                ph2body[ph] = b
            except ValueError:
                pass

    # ---------- pin 组 -> [(bank,pin,func)] ----------
    groups = {}
    for b in blocks:
        rp = prop(b["body"], "rockchip,pins")
        if not rp:
            continue
        nums = [int(x, 16) if x.lower().startswith("0x") else int(x)
                for x in re.findall(r'0x[0-9a-fA-F]+|\b\d+\b', rp)]
        groups[b["path"]] = [(nums[i], nums[i + 1], nums[i + 2])
                             for i in range(0, len(nums) - 2, 4)]

    path2group = {p: p.rsplit("/", 1)[-1] for p in groups}

    # ---------- __symbols__ : label -> path ----------
    symbols = {}
    sym_block = by_path.get("/__symbols__")
    if sym_block:
        for m in re.finditer(r'(?m)^[ \t]*([A-Za-z0-9_,\-]+)[ \t]*=[ \t]*"(.*?)";',
                             sym_block["body"]):
            symbols[m.group(1)] = m.group(2)

    # ---------- 引脚占用表 ----------
    pin_users = {}   # (bank,pin) -> [(group_or_prop, node_path, status, kind)]
    for b in blocks:
        st = status_of(b["body"])
        for m in re.finditer(r'(?m)^[ \t]*pinctrl-\d+[ \t]*=[ \t]*<(.*?)>;', b["body"], re.S):
            for tok in re.findall(r'0x[0-9a-fA-F]+', m.group(1)):
                gp = ph2path.get(int(tok, 16))
                if gp not in groups:
                    continue
                for (bk, pn, f) in groups[gp]:
                    pin_users.setdefault((bk, pn), []).append(
                        (path2group[gp], b["path"], st, "pinctrl"))
        for m in re.finditer(r'(?m)^[ \t]*([A-Za-z0-9_,\-]+)[ \t]*=[ \t]*<(.*?)>;',
                             b["body"], re.S):
            pname = m.group(1)
            if pname in ("phandle", "rockchip,pins", "reg", "clocks", "resets",
                         "interrupts", "assigned-clocks", "phys", "power-domains",
                         "memory-region", "gpios") or pname.startswith("pinctrl-"):
                continue
            toks = re.findall(r'0x[0-9a-fA-F]+|\b\d+\b', m.group(2))
            for i in range(0, len(toks) - 2, 3):
                ph = int(toks[i], 16) if toks[i].lower().startswith("0x") else int(toks[i])
                nm = ph2path.get(ph, "")
                if nm.rsplit("/", 1)[-1] not in GPIO_BANK:
                    continue
                pn = int(toks[i + 1], 16) if toks[i + 1].lower().startswith("0x") else int(toks[i + 1])
                if not 0 <= pn <= 31:
                    continue
                pin_users.setdefault((GPIO_BANK[nm.rsplit("/", 1)[-1]], pn), []).append(
                    (pname, b["path"], st, "gpio"))

    # =============== 解析 dtsi ===============
    print("基准设备树 : %s" % sys.argv[1])
    print("待校验 dtsi: %s" % sys.argv[2])
    print("基准节点 %d 个，pin 组 %d 个，__symbols__ 标签 %d 条\n"
          % (len(blocks), len(groups), len(symbols)))

    errors, warns = [], []

    for dtsi in dtsi_path:
        raw = strip_comments(open(dtsi, encoding="utf-8", errors="replace").read())

        # ---- 1. 所有 &label 是否存在 ----
        refs = set()
        for m in re.finditer(r'&([A-Za-z0-9_]+)', raw):
            refs.add(m.group(1))
        print("=" * 74)
        print("[1] label 引用检查：dtsi 共引用 %d 个 label" % len(refs))
        missing = sorted(r for r in refs if r not in symbols)
        if missing:
            for r in missing:
                errors.append("label 不存在: &%s" % r)
                print("  !!  &%-34s 基准树里没有这个 label" % r)
        else:
            print("  OK  全部存在")

        # ---- 2. /delete-property/ 检查 ----
        del_props = {}    # path -> set(prop)
        print("=" * 74)
        print("[2] /delete-property/ 检查")
        cur = None
        ndel = 0
        for line in raw.split('\n'):
            m = re.match(r'\s*&([A-Za-z0-9_]+)\s*\{', line)
            if m:
                cur = symbols.get(m.group(1))
                continue
            m = re.match(r'\s*/delete-property/\s+([A-Za-z0-9_,\-]+)\s*;', line)
            if m and cur:
                ndel += 1
                name = m.group(1)
                del_props.setdefault(cur, set()).add(name)
                body = by_path[cur]["body"] if cur in by_path else ""
                if prop(body, name) is None:
                    errors.append("删除不存在的属性: %s / %s" % (cur, name))
                    print("  !!  %-46s %s 不存在" % (name, cur))
        if ndel == 0:
            print("  （无删除操作）")
        elif not any("删除不存在" in e for e in errors):
            print("  OK  %d 条删除属性在原节点中都存在" % ndel)

        # ---- 3. 让位集合：dtsi 里写 status="disabled" 的节点 ----
        disabled = set()
        for m in re.finditer(r'&([A-Za-z0-9_]+)\s*\{(.*?)\n\s*\};', raw, re.S):
            lbl, body = m.group(1), m.group(2)
            if 'status' in body and '"disabled"' in body:
                if lbl in symbols:
                    disabled.add(symbols[lbl])
        print("=" * 74)
        print("[3] 让位（status=disabled）节点 %d 个" % len(disabled))
        for d in sorted(disabled):
            print("  - %s" % d)

        # ---- 4. 网络 pinmux 组在让位后的残余冲突 ----
        print("=" * 74)
        print("[4] 网络 pinmux 残余冲突（已排除让位节点与被删属性）")
        net_total_conflict = 0
        for gp, pins in sorted(groups.items()):
            if path2group[gp] not in NET_GROUPS:
                continue
            hit = []
            for (bk, pn, f) in pins:
                for (src, node, st, kind) in pin_users.get((bk, pn), []):
                    if node in disabled:
                        continue
                    if kind == "gpio" and src in del_props.get(node, set()):
                        continue
                    if node == gp.rsplit("/", 2)[0]:
                        continue          # 自己
                    if not st.startswith("okay"):
                        continue
                    hit.append((pin_name(bk, pn), src, node, kind, st))
            if hit:
                net_total_conflict += len(hit)
                print("  %-16s %d 处残余冲突" % (path2group[gp], len(hit)))
                for (pn, src, node, kind, st) in hit:
                    print("      %-9s %-30s node=%-40s [%s]" % (pn, src, node, kind))
        if net_total_conflict == 0:
            print("  OK  两个 GMAC 的全部网口 pinmux 组零冲突")
        else:
            errors.append("网络 pinmux 仍有 %d 处冲突" % net_total_conflict)

        # ---- 5. 目标节点自身状态 ----
        print("=" * 74)
        print("[5] dtsi 中显式 enable 的节点")
        for m in re.finditer(r'&([A-Za-z0-9_]+)\s*\{(.*?)\n\s*\};', raw, re.S):
            lbl, body = m.group(1), m.group(2)
            if '"okay"' in body and lbl in symbols:
                print("  + %s" % symbols[lbl])

    # =============== 结论 ===============
    print("=" * 74)
    if errors:
        print("结论：FAIL（%d 项）" % len(errors))
        for e in errors:
            print("  - %s" % e)
        return 1
    print("结论：PASS —— 引用齐全、删除合法、双 GMAC 全 pinmux 组零冲突")
    return 0


if __name__ == "__main__":
    sys.exit(main())
