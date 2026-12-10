# -*- coding: utf-8 -*-
"""FDT(dtb) -> DTS 反编译器。

输出格式对齐 `dtc -I dtb -O dts`：
  - 缩进用 tab
  - 空属性输出 `prop;`
  - 字符串列表输出 "a", "b"
  - 4 字节对齐输出 <0x00 0x02 ...>
  - 其它输出 [00 11 22]
"""
import struct
import sys

FDT_MAGIC = 0xD00DFEED
FDT_BEGIN_NODE = 1
FDT_END_NODE = 2
FDT_PROP = 3
FDT_NOP = 4
FDT_END = 9


class Node(object):
    __slots__ = ("name", "props", "children")

    def __init__(self, name):
        self.name = name
        self.props = []      # [(name, bytes)]
        self.children = []


def _is_printable(b):
    return 0x20 <= b <= 0x7E


def is_string_list(val):
    """对应 dtc 的 util_is_printable_string()。"""
    if not val:
        return False
    if val[-1] != 0:
        return False
    parts = val.split(b"\x00")
    if parts[-1] != b"":
        return False
    parts = parts[:-1]
    if not parts:
        return False
    for p in parts:
        if len(p) == 0:
            return False
        for b in p:
            if not _is_printable(b):
                return False
    return True


def _esc(s):
    out = []
    for ch in s:
        if ch in ('"', "\\"):
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def fmt_cell(v):
    digits = max(2, (v.bit_length() + 3) // 4)
    return "0x%0*x" % (digits, v)


def fmt_value(val):
    if len(val) == 0:
        return None
    if is_string_list(val):
        parts = val.split(b"\x00")[:-1]
        return ", ".join('"%s"' % _esc(p.decode("ascii")) for p in parts)
    if len(val) % 4 == 0:
        cells = [struct.unpack_from(">I", val, i)[0] for i in range(0, len(val), 4)]
        return "<" + " ".join(fmt_cell(c) for c in cells) + ">"
    return "[" + " ".join("%02x" % b for b in val) + "]"


def parse(data, start=0):
    """返回 (root_node, memreserve_list, info)"""
    if len(data) - start < 40:
        raise ValueError("数据太短")
    (magic, totalsize, off_struct, off_strings, off_rsv,
     version, last_comp, boot_cpuid, size_strings, size_struct) = struct.unpack_from(">10I", data, start)
    if magic != FDT_MAGIC:
        raise ValueError("不是 FDT (magic=0x%08x)" % magic)
    if start + totalsize > len(data):
        raise ValueError("totalsize 超出数据范围")

    base = start
    strings = data[base + off_strings: base + off_strings + size_strings]

    # memory reserve map
    rsv = []
    p = base + off_rsv
    while True:
        addr, size = struct.unpack_from(">QQ", data, p)
        p += 16
        if addr == 0 and size == 0:
            break
        rsv.append((addr, size))

    # structure block
    p = base + off_struct
    end = p + size_struct
    stack = []
    root = None
    cur = None

    def align4(x):
        return (x + 3) & ~3

    while p < end:
        tok = struct.unpack_from(">I", data, p)[0]
        p += 4
        if tok == FDT_BEGIN_NODE:
            e = data.index(b"\x00", p)
            name = data[p:e].decode("utf-8", "replace")
            p = align4(e + 1)
            node = Node(name)
            if cur is None:
                root = node
            else:
                cur.children.append(node)
            stack.append(node)
            cur = node
        elif tok == FDT_END_NODE:
            stack.pop()
            cur = stack[-1] if stack else None
        elif tok == FDT_PROP:
            ln, nameoff = struct.unpack_from(">II", data, p)
            p += 8
            val = data[p:p + ln]
            p = align4(p + ln)
            e = strings.index(b"\x00", nameoff)
            pname = strings[nameoff:e].decode("utf-8", "replace")
            cur.props.append((pname, val))
        elif tok == FDT_NOP:
            continue
        elif tok == FDT_END:
            break
        else:
            raise ValueError("未知 token %d @0x%x" % (tok, p - 4))

    info = dict(totalsize=totalsize, version=version, boot_cpuid=boot_cpuid,
                size_strings=size_strings, size_struct=size_struct)
    return root, rsv, info


def to_dts(root, rsv, header_comment=None):
    out = []
    out.append("/dts-v1/;")
    out.append("")
    if header_comment:
        for line in header_comment.splitlines():
            out.append("/* %s */" % line)
        out.append("")
    for addr, size in rsv:
        out.append("/memreserve/\t0x%016x 0x%016x;" % (addr, size))
    if rsv:
        out.append("")

    def emit(node, depth):
        ind = "\t" * depth
        nm = node.name if node.name else "/"
        out.append("%s%s {" % (ind, nm))
        for pname, val in node.props:
            v = fmt_value(val)
            if v is None:
                out.append("%s\t%s;" % (ind, pname))
            else:
                out.append("%s\t%s = %s;" % (ind, pname, v))
        for ch in node.children:
            emit(ch, depth + 1)
        out.append("%s};" % ind)

    emit(root, 0)
    out.append("")
    return "\n".join(out)


def convert(path, out_path=None, header_comment=None):
    with open(path, "rb") as f:
        data = f.read()
    root, rsv, info = parse(data)
    txt = to_dts(root, rsv, header_comment)
    if out_path:
        with open(out_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(txt)
    return txt, info


if __name__ == "__main__":
    src = sys.argv[1]
    if len(sys.argv) > 2:
        txt, info = convert(src, sys.argv[2])
        print("OK ->", sys.argv[2], info)
    else:
        txt, info = convert(src)
        print(txt)
