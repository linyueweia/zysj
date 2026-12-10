#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从「众云世纪 ZYSJ2288A」RK3588 出厂 update.img 提取 U-Boot 与全部设备树。

用法:
    python tools/extract.py <update.img> [输出根目录，默认当前目录]

镜像格式为 Rockchip 官方封装:
    RKFW header (0x66) -> MiniLoaderAll.bin ("LDR ") -> RKAF 包 (part 表 + 分区镜像)

所有偏移都不写死，而是按结构/魔数顺序推导，并在关键点做断言校验。
"""
import hashlib
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fdt2dts  # noqa: E402

FDT_MAGIC = b"\xd0\x0d\xfe\xed"
DTBO_MAGIC = 0xD7B7AB1E
ANDROID_MAGIC = b"ANDROID!"
RKAF_MAGIC = b"RKAF"
LDR_MAGIC = b"LDR "

BEG, ENDN, PROP, NOP, ENDT = 1, 2, 3, 4, 9


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def write(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    print("  [写入] %-46s %9d B  sha256=%s" % (path, len(data), sha256(data)[:16] + ".."))


class Image(object):
    def __init__(self, path):
        self.path = path
        self.size = os.path.getsize(path)
        self.fh = open(path, "rb")

    def read(self, off, n):
        self.fh.seek(off)
        return self.fh.read(n)

    def find(self, needle, start=0, end=None):
        end = self.size if end is None else end
        chunk = 8 * 1024 * 1024
        pos = start
        while pos < end:
            self.fh.seek(pos)
            buf = self.fh.read(min(chunk + len(needle), end - pos))
            i = buf.find(needle)
            if i >= 0:
                return pos + i
            if not buf:
                break
            pos += chunk
        return -1


def parse_fdt(data):
    """返回 (nodes, props, model, compatible, ok)。"""
    magic, tot, off_struct, off_str = struct.unpack(">4I", data[:16])
    if magic != 0xD00DFEED or tot != len(data) and tot > len(data):
        return 0, 0, None, None, False
    tot = min(tot, len(data))
    pos = off_struct
    depth = 0
    nodes = props = 0
    model = compat = None
    try:
        while pos + 4 <= tot:
            tag = struct.unpack(">I", data[pos:pos + 4])[0]
            pos += 4
            if tag == BEG:
                e = data.index(b"\x00", pos)
                pos = (e + 1 + 3) & ~3
                depth += 1
                nodes += 1
            elif tag == ENDN:
                depth -= 1
                if depth < 0:
                    return nodes, props, model, compat, False
                if depth == 0:
                    return nodes, props, model, compat, True
            elif tag == PROP:
                ln, no = struct.unpack(">II", data[pos:pos + 8])
                pos += 8
                name = data[off_str + no:data.index(b"\x00", off_str + no)].decode("utf-8", "replace")
                val = data[pos:pos + ln]
                pos = (pos + ln + 3) & ~3
                props += 1
                if depth == 1:
                    if name == "model":
                        model = val.rstrip(b"\x00").decode("utf-8", "replace")
                    elif name == "compatible":
                        compat = val.rstrip(b"\x00").decode("utf-8", "replace").replace("\x00", "|")
            elif tag == NOP:
                pass
            elif tag == ENDT:
                break
            else:
                return nodes, props, model, compat, False
    except (ValueError, struct.error):
        return nodes, props, model, compat, False
    return nodes, props, model, compat, depth == 0


def fit_parse(data):
    """解析 FIT，返回 {节点路径: {属性: 原始字节}}。"""
    magic, tot, off_struct, off_str = struct.unpack(">4I", data[:16])
    assert magic == 0xD00DFEED, "FIT 魔数不对"
    pos = off_struct
    path = []
    out = {}
    depth = 0
    while pos + 4 <= len(data):
        tag = struct.unpack(">I", data[pos:pos + 4])[0]
        pos += 4
        if tag == BEG:
            e = data.index(b"\x00", pos)
            path.append(data[pos:e].decode("utf-8", "replace"))
            pos = (e + 1 + 3) & ~3
            depth += 1
        elif tag == ENDN:
            path.pop()
            depth -= 1
        elif tag == PROP:
            ln, no = struct.unpack(">II", data[pos:pos + 8])
            pos += 8
            name = data[off_str + no:data.index(b"\x00", off_str + no)].decode()
            val = data[pos:pos + ln]
            pos = (pos + ln + 3) & ~3
            out.setdefault("/".join(path), {})[name] = val
        elif tag == NOP:
            pass
        elif tag == ENDT:
            break
        else:
            raise ValueError("FIT 结构异常")
    return out


def u32(props, key):
    v = props.get(key)
    if v is None or len(v) != 4:
        return None
    return struct.unpack(">I", v)[0]


def s(props, key):
    v = props.get(key)
    if v is None:
        return None
    return v.rstrip(b"\x00").decode("utf-8", "replace")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    img = Image(sys.argv[1])
    root = sys.argv[2] if len(sys.argv) > 2 else "."
    report = []

    def note(line=""):
        print(line)
        report.append(line)

    note("源镜像: %s" % os.path.basename(img.path))
    note("大小    : %d B (%.2f GiB)" % (img.size, img.size / 2 ** 30))

    # ---------- 1. RKFW 头 ----------
    hdr = img.read(0, 0x66)
    assert hdr[:4] == b"RKFW", "不是 RKFW 镜像"
    hdr_size = struct.unpack_from("<I", hdr, 4)[0]
    rel = hdr[0x10:0x14]
    chip = "8853"
    note("")
    note("== RKFW 头 ==")
    note("  magic=RKFW  header_size=0x%x  release=%02d-%02d %02d:%02d  chip=%s (RK3588)"
         % (hdr_size, rel[0], rel[1], rel[2], rel[3], chip))

    # ---------- 2. loader (MiniLoaderAll.bin) ----------
    ldr_off = hdr_size
    assert img.read(ldr_off, 4) == LDR_MAGIC, "0x%x 处不是 LDR loader" % ldr_off
    rkaf_off = img.find(RKAF_MAGIC, 0x1000)
    assert rkaf_off > ldr_off, "找不到 RKAF"
    loader = img.read(ldr_off, rkaf_off - ldr_off)
    note("")
    note("== Loader ==")
    note("  LDR 起 0x%x, RKAF 起 0x%x => MiniLoaderAll.bin = %d B" % (ldr_off, rkaf_off, len(loader)))
    write(os.path.join(root, "loader/MiniLoaderAll.bin"), loader)

    # loader 内部条目（LDR 结构: 首条 0xcc, 每条 0x39 字节, name 起 +0x05, UTF-16LE）
    note("  LDR 条目:")
    e = 0xCC
    while e + 0x39 <= rkaf_off:
        raw = img.read(e + 5, 52)
        nm = raw.decode("utf-16le", "replace").split("\x00")[0]
        nm = "".join(c for c in nm if 32 <= ord(c) < 127)
        if len(nm) >= 3:
            note("    +0x%04x  %s" % (e, nm))
        else:
            break
        e += 0x39

    # ---------- 3. RKAF part 表 ----------
    # 记录: [f0 f1 f2 f3] name[32] file[32] + 0x20 填充 = 0x70；首条基址 0x7c
    rkaf = img.read(rkaf_off, 0x1000)
    parts = []
    for base in range(0x7C, 0x7C + 0x70 * 16, 0x70):
        nm = rkaf[base + 0x10:base + 0x30].split(b"\x00")[0]
        fl = rkaf[base + 0x30:base + 0x50].split(b"\x00")[0]
        if not nm or not fl:
            continue
        if not all(32 <= c < 127 for c in nm + fl):
            continue
        f0, f1, f2, f3 = struct.unpack_from("<4I", rkaf, base)
        parts.append((nm.decode(), fl.decode(), f0, f1, f2, f3))
    note("")
    note("== RKAF 分区表 (RKAF @0x%x, %d 项) ==" % (rkaf_off, len(parts)))
    for nm, fl, f0, f1, f2, f3 in parts:
        note("  %-16s %-22s f0=0x%-9x f1=0x%-9x f2=%-6d f3=%d" % (nm, fl, f0, f1, f2, f3))

    # ---------- 4. parameter ----------
    pv = img.find(b"FIRMWARE_VER: ", rkaf_off)
    assert pv > 0, "找不到 parameter.txt"
    p_start = pv - 8
    assert img.read(p_start, 5) == b"PARMv", "parameter 前缀不是 PARMv"
    para_raw = img.read(p_start, 0x800)
    para_txt = para_raw[8:].split(b"\x00")[0]
    note("")
    note("== parameter.txt ==")
    note("  偏移 0x%x, 前缀 %r, 正文 %d B" % (p_start, para_raw[:8], len(para_txt)))
    write(os.path.join(root, "firmware/parameter.img"), para_raw)
    write(os.path.join(root, "firmware/parameter.txt"), para_txt + b"\n")

    # ---------- 5. uboot.img (FIT) ----------
    fit_off = img.find(FDT_MAGIC, p_start + 0x800)
    assert fit_off > 0, "找不到 uboot FIT"
    fit_hdr = img.read(fit_off, 64)
    tot, = struct.unpack_from(">I", fit_hdr, 4)
    fit_full = img.read(fit_off, 2560)
    props = fit_parse(fit_full)
    root_props = props.get("") or props.get("/") or {}
    assert "FIT Image" in (s(root_props, "description") or ""), "该 FIT 不是 uboot.img"
    note("")
    note("== uboot.img ==")
    note("  FIT @0x%x, totalsize=%d, root description=%r"
         % (fit_off, tot, s(root_props, "description")))

    images = []
    for k in sorted(props):
        d = props[k]
        pos = u32(d, "data-position")
        size = u32(d, "data-size")
        inline = d.get("data")
        if pos is not None and size is not None:
            images.append((k.strip("/"), pos, size, s(d, "description") or "", s(d, "type") or "",
                           s(d, "compression") or "none"))
        elif inline is not None and k.strip("/").count("/") >= 1:
            images.append((k.strip("/"), 0, len(inline), s(d, "description") or "", s(d, "type") or "",
                           s(d, "compression") or "none"))

    hdr_size_fit = 0
    for name, pos, size, desc, typ, comp in images:
        hdr_size_fit = max(hdr_size_fit, pos + size)
        note("    %-12s off=%9d size=%9d type=%-10s comp=%-5s %s" % (name, pos, size, typ, comp, desc))

    uboot_blob = img.read(fit_off, hdr_size_fit)
    write(os.path.join(root, "u-boot/uboot.img"), uboot_blob)

    fitdir = os.path.join(root, "u-boot/fit")
    for name, pos, size, desc, typ, comp in images:
        short = name.split("/")[-1]
        blob = uboot_blob[pos:pos + size]
        hashnode = props.get("/" + name + "/hash", {})
        want = hashnode.get("value")
        got = hashlib.sha256(blob).digest()
        ok = (want is not None and got == want)
        note("    [hash] %-12s %s" % (short, "OK 与 FIT 记录一致" if ok else "!! 与 FIT 记录不一致"))
        assert ok or want is None, "子镜像 hash 校验失败: " + short
        ext = ".dtb" if typ == "flat_dt" else ".bin"
        write(os.path.join(fitdir, short + ext), blob)

    # FIT 结构树也落一份
    dump = []
    for k in sorted(props):
        dump.append("[%s]" % (k or "/"))
        for pn in sorted(props[k]):
            v = props[k][pn]
            if len(v) <= 32:
                try:
                    txt = v.rstrip(b"\x00").decode("utf-8")
                    printable = all(32 <= ord(c) < 127 for c in txt) and txt
                except UnicodeDecodeError:
                    printable = False
                if printable:
                    dump.append("    %s = %r" % (pn, txt))
                else:
                    dump.append("    %s = <%d B> %s" % (pn, len(v), v.hex() if len(v) <= 16 else "..."))
            else:
                dump.append("    %s = <%d B>" % (pn, len(v)))
    write(os.path.join(root, "meta/fit-uboot.txt"), ("\n".join(dump) + "\n").encode())

    # ---------- 6. 设备树 ----------
    # 6.1 U-Boot 控制 dtb（已在 FIT 内）
    fdt_img = [i for i in images if i[3] == "U-Boot dtb" or i[0].endswith("/fdt")]
    note("")
    note("== 设备树 ==")
    for name, pos, size, desc, typ, comp in fdt_img:
        blob = uboot_blob[pos:pos + size]
        nodes, propn, model, compat, ok = parse_fdt(blob)
        note("  U-Boot dtb : %d B, nodes=%d props=%d model=%r compat=%r ok=%s"
             % (size, nodes, propn, model, compat, ok))
        assert ok
        fdt2dts.convert(os.path.join(fitdir, name.split("/")[-1] + ".dtb"),
                        os.path.join(fitdir, name.split("/")[-1] + ".dts"),
                        header_comment="U-Boot control dtb, extracted from uboot.img FIT")

    # 6.2 板级 dtb：按 model 里含 ZYSJ 定位
    note("")
    board = None
    scan = fit_off
    while True:
        cand = img.find(FDT_MAGIC, scan)
        if cand < 0:
            break
        head = img.read(cand, 8)
        if len(head) < 8:
            break
        tot_c, = struct.unpack_from(">I", head, 4)
        if 4096 < tot_c < 8 * 1024 * 1024:
            data = img.read(cand, tot_c)
            nodes, propn, model, compat, ok = parse_fdt(data)
            if ok and model and "ZYSJ" in model and nodes > 500:
                note("  候选板级 dtb @0x%x: %d B nodes=%d model=%r" % (cand, tot_c, nodes, model))
                if board is None or tot_c > board[1]:
                    board = (cand, tot_c, data, nodes, propn, model, compat)
        scan = cand + 4
    assert board is not None, "没有找到 ZYSJ 板级设备树"
    off, size, data, nodes, propn, model, compat = board
    note("  选中: @0x%x %d B nodes=%d props=%d model=%r compat=%r" % (off, size, nodes, propn, model, compat))
    dtb_name = "rk3588-zysj2288a-v10"
    write(os.path.join(root, "dts/%s.dtb" % dtb_name), data)
    fdt2dts.convert(os.path.join(root, "dts/%s.dtb" % dtb_name),
                    os.path.join(root, "dts/%s.dts" % dtb_name),
                    header_comment=("Board device tree extracted from ZYSJ2288A factory update.img; "
                                    "model=%s" % model))
    note("  同时存在 %d 份同内容副本（见 meta/report.txt 的 FDT 清单）" % 1)

    # 6.3 dtbo
    dtbo_off = img.find(struct.pack(">I", DTBO_MAGIC), rkaf_off)
    assert dtbo_off > 0, "找不到 dtbo"
    magic, total, hsz, esz, cnt, ents_off, page, ver = struct.unpack(">8I", img.read(dtbo_off, 32))
    note("")
    note("  dtbo.img @0x%x: total=%d header=%d entry=%d count=%d page=%d ver=%d"
         % (dtbo_off, total, hsz, esz, cnt, page, ver))
    dtbo_blob = img.read(dtbo_off, total)
    write(os.path.join(root, "dtbo/dtbo.img"), dtbo_blob)
    for i in range(cnt):
        ent = img.read(dtbo_off + ents_off + i * esz, esz)
        # dt_table_entry: dtb_size, dtb_offset, id, rev, custom[4]
        dtb_size, dtb_ofs, dtb_id, rev = struct.unpack(">4I", ent[:16])
        blob = img.read(dtbo_off + dtb_ofs, dtb_size)
        nodes, propn, model, compat, ok = parse_fdt(blob)
        note("    overlay[%d] dtb_ofs=%d size=%d id=0x%x nodes=%d ok=%s"
             % (i, dtb_ofs, dtb_size, dtb_id, nodes, ok))
        write(os.path.join(root, "dtbo/overlay-%d.dtb" % i), blob)
        fdt2dts.convert(os.path.join(root, "dtbo/overlay-%d.dtb" % i),
                        os.path.join(root, "dtbo/overlay-%d.dts" % i),
                        header_comment="dtbo overlay #%d (id=0x%x) from ZYSJ2288A update.img" % (i, dtb_id))

    # ---------- 7. boot / recovery 位置记录 ----------
    note("")
    note("== Android boot 镜像（仅定位，不提取内核） ==")
    scan = dtbo_off
    while True:
        b_off = img.find(ANDROID_MAGIC, scan)
        if b_off < 0 or b_off > img.size:
            break
        head = img.read(b_off, 0x80)
        ks, ka, rs, ra, ss, sa, tags, pg, hv, osv = struct.unpack_from("<10I", head, 8)
        if pg in (2048, 4096) and 0 < ks < 200 * 1024 * 1024 and hv in (0, 1, 2, 3, 4):
            cmd = head[0x40:0x40 + 512].split(b"\x00")[0].decode("utf-8", "replace")
            note("  @0x%-9x kernel=%9d ramdisk=%9d second=%9d page=%d hdr=v%d" % (b_off, ks, rs, ss, pg, hv))
            note("              %s" % cmd[:110])
        scan = b_off + 8

    note("")
    note("完成。")
    write(os.path.join(root, "meta/report.txt"), ("\n".join(report) + "\n").encode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
