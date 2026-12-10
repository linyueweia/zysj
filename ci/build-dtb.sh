#!/usr/bin/env bash
# 编译 ZYSJ 2288A 板级 DTB（无交叉编译器依赖：只用 cpp + dtc）
#
# 用法: ci/build-dtb.sh <inextos|fnos> <dual|wifi> <内核树路径> [输出目录]
#
#   dual : 方案 A —— gmac0 + gmac1 双 RGMII 千兆，SDIO WiFi/蓝牙让位
#   wifi : 方案 B —— gmac0 千兆 + PCIe 网卡第二口，SDIO WiFi/蓝牙保留
#
# 该脚本在 CI 里跑，也可在本地任意 Linux 上跑（需 cpp + dtc + python3）。

set -euo pipefail

TARGET="${1:?用法: build-dtb.sh <inextos|fnos> <dual|wifi> <kdir> [outdir]}"
VARIANT="${2:?缺少方案（dual|wifi）}"
KDIR="${3:?缺少内核树路径}"
OUTDIR="${4:-out}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RD="$KDIR/arch/arm64/boot/dts/rockchip"

case "$TARGET" in
	inextos) BASE_DTS="rk3588-zysj2288a-v10-inextos.dts" ;;
	fnos)    BASE_DTS="rk3588-zysj2288a-v10-fnos.dts" ;;
	*) echo "未知 target: $TARGET（只支持 inextos / fnos）" >&2; exit 2 ;;
esac

case "$VARIANT" in
	dual) DEFS=() ; SUFFIX="net-dual" ; VARIANT_DTSI="zysj-2288a-net-dual.dtsi" ;;
	wifi) DEFS=(-DZYSJ_NET_WIFI) ; SUFFIX="net-wifi" ; VARIANT_DTSI="zysj-2288a-net-wifi.dtsi" ;;
	*) echo "未知方案: $VARIANT（只支持 dual / wifi）" >&2; exit 2 ;;
esac

DTS="${BASE_DTS%.dts}-${VARIANT}.dts"

[ -d "$RD" ] || { echo "内核树里没有 $RD" >&2; exit 2; }
mkdir -p "$OUTDIR"

echo "== 1. 装配板级文件到内核树（$TARGET / $VARIANT）=="
cp -f "$ROOT/dts/zysj-2288a-common.dtsi"   "$RD/"
cp -f "$ROOT/dts/$VARIANT_DTSI"            "$RD/"
cp -f "$ROOT/dts/$BASE_DTS"                "$RD/$DTS"
echo "   $DTS  <- $VARIANT_DTSI"

if [ "$TARGET" = "fnos" ]; then
	# 6.18 上游 EVB 板级是整份 .dts（自带 /dts-v1/），剥掉该行后作为 dtsi 被 include
	base="$RD/rk3588-evb1-v10.dts"
	[ -f "$base" ] || { echo "6.18 树里找不到 rk3588-evb1-v10.dts" >&2; exit 2; }
	grep -v '^/dts-v1/;' "$base" > "$RD/zysj-evb1-v10-base.dtsi"
	echo "   生成 zysj-evb1-v10-base.dtsi（$(wc -l < "$RD/zysj-evb1-v10-base.dtsi") 行）"
fi

echo "== 2. cpp 预处理 =="
TMP="$(mktemp -d)"
INCS=(-I "$KDIR/include" -I "$KDIR/arch/arm64/boot/dts")
[ -d "$KDIR/arch/arm64/boot/dts/include" ] && INCS+=(-I "$KDIR/arch/arm64/boot/dts/include")

cpp -nostdinc "${INCS[@]}" "${DEFS[@]}" \
	-undef -D__DTS__ -x assembler-with-cpp \
	-o "$TMP/pre.dts" "$RD/$DTS"

echo "== 3. dtc 编译 =="
DTB="$OUTDIR/${DTS%.dts}.dtb"
dtc -I dts -O dtb -@ \
	-Wno-unit_address_vs_reg -Wno-simple_bus_reg -Wno-graph_child_address \
	-Wno-unique_unit_address -Wno-alias_paths \
	-o "$DTB" "$TMP/pre.dts"
echo "   产物 $DTB ($(stat -c%s "$DTB") B)"

echo "== 4. 校验关键属性（$VARIANT）=="
fail=0
chk() { # path  grep-pattern  说明
	local out
	out="$(python3 "$ROOT/tools/fdt-edit.py" --in "$DTB" --dump "$1" 2>&1 || true)"
	if printf '%s' "$out" | grep -q "$2"; then
		printf '   PASS  %s\n' "$3"
	else
		printf '   FAIL  %s\n' "$3"
		printf '%s\n' "$out" | sed 's/^/         /'
		fail=1
	fi
}
chk_not() { # path  grep-pattern  说明（不得出现）
	local out
	out="$(python3 "$ROOT/tools/fdt-edit.py" --in "$DTB" --dump "$1" 2>&1 || true)"
	if printf '%s' "$out" | grep -q "$2"; then
		printf '   FAIL  %s（不该出现 %s）\n' "$3" "$2"
		fail=1
	else
		printf '   PASS  %s\n' "$3"
	fi
}

# —— 公共项 ——
chk /sata@fe210000    "'okay'"      "SATA0 status = okay"
chk /phy@fee00000     "'okay'"      "combphy0_ps status = okay"
chk /pcie@fe190000    "'disabled'"  "pcie2x1l2 已让出 combphy0"
chk /mmc@fe2c0000     "'okay'"      "SD 卡槽 status = okay"
chk /serial@feb50000  "'okay'"      "调试串口 uart2 status = okay"
chk /hdmi@fde80000    "'okay'"      "HDMI0 status = okay"
chk /ethernet@fe1b0000 "rgmii-rxid" "GMAC0 = RGMII 千兆"

# —— 方案专属项 ——
case "$VARIANT" in
dual)
	chk /ethernet@fe1c0000 "'okay'"      "GMAC1 status = okay（双千兆）"
	chk /ethernet@fe1c0000 "rgmii-rxid"  "GMAC1 = RGMII 千兆"
	chk /ethernet@fe1c0000 "phy-handle"  "GMAC1 已绑定 PHY"
	chk /mmc@fe2d0000      "'disabled'"  "SDIO 已让出 GPIO3_A0~A5"
	;;
wifi)
	chk /ethernet@fe1c0000 "'disabled'"  "GMAC1 已关闭（不占 WiFi 焊盘）"
	chk /mmc@fe2d0000      "'okay'"      "SDIO WiFi status = okay"
	;;
esac

# —— 引脚冲突硬门槛 ——
echo "== 5. 引脚冲突检查（编译产物级）=="
if ! python3 "$ROOT/tools/pin-conflict-dtb.py" "$DTB"; then
	fail=1
fi

if [ "$fail" -ne 0 ]; then
	echo "!! 校验未通过" >&2
	exit 1
fi
echo "== 全部通过（$TARGET / $VARIANT）=="
