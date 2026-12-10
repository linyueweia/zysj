#!/usr/bin/env python3
"""
fdt-edit.py —— 不依赖 dtc 的 DTB 读写/编辑工具（纯 Python，二进制级）

背景：本机没有 dtc（WSL 被沙箱黑名单），但"改原厂 DTB 后刷回板子"是 ZYSJ2288A
（空板、只能进 loader）唯一能立刻落地的探测手段。故自建 FDT 读写器。

设计要点
  * 解析成树模型 -> 任意改属性 -> 重新序列化，**不保留原始布局**
    （Layout 会变，但 FDT 语义只取决于树内容，内核不关心偏移）
  * 自证：parse -> serialize -> parse，两次树必须逐节点逐属性逐字节相等
  * 提供 CLI：dump / get / set-status / set-str / set-u32 / set-phandles / del

用法
  python tools/fdt-edit.py --selftest <dtb>
  python tools/fdt-edit.py --in a.dtb --out b.dtb --set-status /ethernet@fe1b0000 okay
  python tools/fdt-edit.py --in a.dtb --out b.dtb \
      --set-phandles /ethernet@fe1b0000 pinctrl-0 /pinctrl/gmac0/gmac0-miim /pinctrl/gmac0/gmac0-tx-bus2
  python tools/fdt-edit.py --in a.dtb --dump /ethernet@fe1b0000
  python tools/fdt-edit.py --in a.dtb --find phandle=0x464
"""
import argparse
import struct
import sys

FDT_MAGIC = 0xD00DFEED
FDT_BEGIN_NODE = 0x1
FDT_END_NODE = 0x2
FDT_PROP = 0x3
FDT_NOP = 0x4
FDT_END = 0x9


class Node:
    __slots__ = ("name", "props", "children")

    def __init__(self, name=""):
        self.name = name
        self.props = []      # [(name:str, value:bytes)] 保序
        self.children = []

    # ---- 属性操作 ----
    def get(self, name):
        for n, v in self.props:
            if n == name:
                return v
        return None

    def set(self, name, value):
        for i, (n, _) in enumerate(self.props):
            if n == name:
                self.props[i] = (name, value)
                return
        self.props.append((name, value))

    def delete(self, name):
        self.props = [(n, v) for n, v in self.props if n != name]

    def child(self, name):
        for c in self.children:
            if c.name == name:
                return c
        return None

    def walk(self, base=""):
        yield base or "/", self
        for c in self.children:
            p = (base.rstrip("/") + "/" + c.name) if base else "/" + c.name
            yield from c.walk(p)


def _align4(n):
    return (n + 3) & ~3


# ------------------------------------------------------------------ parse
def parse(data):
    if len(data) < 40:
        raise ValueError("文件太短，不是 FDT")
    magic, totalsize, off_struct, off_strings, off_rsv, version, last_comp, \
        boot_cpuid, size_strings, size_struct = struct.unpack_from(">10I", data, 0)
    if magic != FDT_MAGIC:
        raise ValueError(f"magic 不是 0xd00dfeed，实际 0x{magic:08x}")
    if off_struct + size_struct > len(data):
        raise ValueError("结构块越界（dtb 被截断？）")

    strings = data[off_strings:off_strings + size_strings]
    rsv = []
    p = off_rsv
    while True:
        addr, size = struct.unpack_from(">QQ", data, p)
        if addr == 0 and size == 0:
            break
        rsv.append((addr, size))
        p += 16

    root = None
    stack = []
    p = off_struct
    end = off_struct + size_struct
    while p < end:
        tok = struct.unpack_from(">I", data, p)[0]
        p += 4
        if tok == FDT_BEGIN_NODE:
            e = data.index(b"\x00", p)
            name = data[p:e].decode("utf-8", "replace")
            p = _align4(e + 1)
            node = Node(name)
            if stack:
                stack[-1].children.append(node)
            else:
                root = node
            stack.append(node)
        elif tok == FDT_END_NODE:
            if not stack:
                raise ValueError("END_NODE 时栈已空")
            stack.pop()
        elif tok == FDT_PROP:
            ln, nameoff = struct.unpack_from(">II", data, p)
            p += 8
            val = data[p:p + ln]
            p = _align4(p + ln)
            e = strings.index(b"\x00", nameoff)
            pname = strings[nameoff:e].decode("utf-8", "replace")
            stack[-1].props.append((pname, val))
        elif tok == FDT_NOP:
            continue
        elif tok == FDT_END:
            break
        else:
            raise ValueError(f"未知 token 0x{tok:x} @0x{p - 4:x}")
    if root is None:
        raise ValueError("没有根节点")
    return {"root": root, "rsv": rsv, "version": version,
            "last_comp": last_comp, "boot_cpuid": boot_cpuid}


# ------------------------------------------------------------------ serialize
def serialize(model):
    root = model["root"]
    strings = bytearray()
    str_index = {}

    def nameoff(n):
        if n not in str_index:
            str_index[n] = len(strings)
            strings.extend(n.encode("utf-8") + b"\x00")
        return str_index[n]

    struct_block = bytearray()

    def emit(node):
        struct_block.extend(struct.pack(">I", FDT_BEGIN_NODE))
        struct_block.extend(node.name.encode("utf-8") + b"\x00")
        while len(struct_block) % 4:
            struct_block.append(0)
        for pname, val in node.props:
            off = nameoff(pname)
            struct_block.extend(struct.pack(">III", FDT_PROP, len(val), off))
            struct_block.extend(val)
            while len(struct_block) % 4:
                struct_block.append(0)
        for c in node.children:
            emit(c)
        struct_block.extend(struct.pack(">I", FDT_END_NODE))

    emit(root)
    struct_block.extend(struct.pack(">I", FDT_END))

    rsv_block = bytearray()
    for a, s in model["rsv"]:
        rsv_block.extend(struct.pack(">QQ", a, s))
    rsv_block.extend(struct.pack(">QQ", 0, 0))

    off_rsv = 40
    off_struct = _align4(off_rsv + len(rsv_block))
    off_strings = off_struct + len(struct_block)
    total = off_strings + len(strings)

    hdr = struct.pack(
        ">10I", FDT_MAGIC, total, off_struct, off_strings, off_rsv,
        model["version"], model["last_comp"], model["boot_cpuid"],
        len(strings), len(struct_block))
    out = bytearray(hdr)
    out.extend(rsv_block)
    out.extend(b"\x00" * (off_struct - len(out)))
    out.extend(struct_block)
    out.extend(strings)
    return bytes(out)


# ------------------------------------------------------------------ helpers
def tree_equal(a, b):
    """逐节点比较：名字、属性顺序/名/值、子节点顺序。返回 (bool, 说明)"""
    for (pa, na), (pb, nb) in zip(a["root"].walk(), b["root"].walk()):
        if pa != pb:
            return False, f"路径不同: {pa} vs {pb}"
        if [n for n, _ in na.props] != [n for n, _ in nb.props]:
            return False, f"属性名/顺序不同 @{pa}"
        for (n, v), (_, v2) in zip(na.props, nb.props):
            if v != v2:
                return False, f"属性值不同 @{pa}: {n}"
        if len(na.children) != len(nb.children):
            return False, f"子节点数不同 @{pa}"
    la = sum(1 for _ in a["root"].walk())
    lb = sum(1 for _ in b["root"].walk())
    if la != lb:
        return False, f"节点数不同 {la} vs {lb}"
    return True, f"节点 {la} 个，完全一致"


def by_path(model, path):
    """支持 /a/b、/a/b@1 与省略单位的节点名"""
    node = model["root"]
    if path in ("", "/"):
        return node
    for seg in [s for s in path.split("/") if s]:
        nxt = node.child(seg)
        if nxt is None:
            # 容忍省略尾部的 @xxx：找唯一前缀
            cands = [c for c in node.children if c.name.split("@")[0] == seg]
            if len(cands) == 1:
                nxt = cands[0]
            else:
                raise KeyError(f"找不到节点 {seg} 于 {path}（候选 {len(cands)}）")
        node = nxt
    return node


def find_phandle_node(model, ph):
    for path, node in model["root"].walk():
        v = node.get("phandle") or node.get("linux,phandle")
        if v and len(v) == 4 and struct.unpack(">I", v)[0] == ph:
            return path, node
    return None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp")
    ap.add_argument("--out", dest="out")
    ap.add_argument("--selftest", metavar="DTB")
    ap.add_argument("--dump", metavar="PATH")
    ap.add_argument("--find", metavar="phandle=0xNNN")
    ap.add_argument("--set-status", nargs="+",
                    metavar="PATH VALUE [PATH VALUE ...]")
    ap.add_argument("--set-str", nargs="+",
                    metavar="PATH PROP VALUE [PATH PROP VALUE ...]")
    ap.add_argument("--set-u32", nargs=3, metavar=("PATH", "PROP", "HEX"))
    ap.add_argument("--set-phandles", nargs="+",
                    metavar="PATH PROP TARGET_PATH [TARGET_PATH ...]")
    ap.add_argument("--del", dest="del", nargs=2, metavar=("PATH", "PROP"))
    a = ap.parse_args()

    if a.selftest:
        raw = open(a.selftest, "rb").read()
        m1 = parse(raw)
        out = serialize(m1)
        m2 = parse(out)
        ok, msg = tree_equal(m1, m2)
        print(f"[selftest] parse->serialize->parse : {'PASS' if ok else 'FAIL'}  {msg}")
        if not ok:
            return 1
        m3 = parse(out)
        ok2, msg2 = tree_equal(m1, m3)
        print(f"[selftest] 幂等再序列化           : {'PASS' if ok2 else 'FAIL'}  {msg2}")
        print(f"[selftest] 体积 {len(raw):,} -> {len(out):,} B")
        return 0 if ok2 else 1

    if not a.inp:
        ap.error("需要 --in 或 --selftest")
    model = parse(open(a.inp, "rb").read())

    if a.dump:
        node = by_path(model, a.dump)
        print(f"节点 {a.dump}")
        for n, v in node.props:
            if len(v) == 4:
                print(f"  {n:<28} = <0x{struct.unpack('>I', v)[0]:x}>")
            elif v and all(32 <= b < 127 or b == 0 for b in v):
                print(f"  {n:<28} = {v.rstrip(chr(0).encode()).decode('utf-8', 'replace')!r}")
            else:
                print(f"  {n:<28} = [{len(v)} B] {v[:24].hex()}")
        print(f"  子节点: {[c.name for c in node.children]}")

    if a.find:
        ph = int(a.find.split("=")[1], 0)
        path, _ = find_phandle_node(model, ph)
        print(f"phandle 0x{ph:x} -> {path}")

    changed = False
    if a.set_status:
        if len(a.set_status) % 2:
            sys.exit("--set-status 需要成对的 PATH VALUE")
        for i in range(0, len(a.set_status), 2):
            p, v = a.set_status[i], a.set_status[i + 1]
            by_path(model, p).set("status", v.encode() + b"\x00")
            print(f"set {p} status = {v}")
        changed = True
    if a.set_str:
        if len(a.set_str) % 3:
            sys.exit("--set-str 需要三件一组：PATH PROP VALUE")
        for i in range(0, len(a.set_str), 3):
            p, n, v = a.set_str[i], a.set_str[i + 1], a.set_str[i + 2]
            by_path(model, p).set(n, v.encode() + b"\x00")
            print(f"set {p} {n} = {v}")
        changed = True
    if a.set_u32:
        p, n, h = a.set_u32
        by_path(model, p).set(n, struct.pack(">I", int(h, 0)))
        changed = True
        print(f"set {p} {n} = <0x{int(h,0):x}>")
    if a.set_phandles:
        p, n = a.set_phandles[0], a.set_phandles[1]
        targets = a.set_phandles[2:]
        vals = b""
        for t in targets:
            tn = by_path(model, t)
            ph = tn.get("phandle") or tn.get("linux,phandle")
            if not ph:
                sys.exit(f"{t} 没有 phandle")
            vals += ph
            print(f"  {n}: {t} -> phandle 0x{struct.unpack('>I', ph)[0]:x}")
        by_path(model, p).set(n, vals)
        changed = True
    del_args = getattr(a, "del")
    if del_args:
        p, n = del_args
        by_path(model, p).delete(n)
        changed = True
        print(f"del {p}/{n}")

    if changed:
        if not a.out:
            ap.error("改了内容就要给 --out")
        blob = serialize(model)
        m = parse(blob)                      # 写盘前先自证可回读
        ok, msg = tree_equal(model, m)
        if not ok:
            sys.exit(f"序列化自证失败：{msg}")
        open(a.out, "wb").write(blob)
        print(f"写出 {a.out}（{len(blob):,} B，自证 {msg}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
