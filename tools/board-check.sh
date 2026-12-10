#!/bin/sh
# board-check.sh -- ZYSJ2288A 原厂固件上的只读摸底
#
# 目的：在刷任何自制固件之前，先用原厂固件确认三件事
#   ① 两路 GMAC 的 PHY 到底存不存在（决定双千兆有没有硬件基础）
#   ② SATA 在原厂固件下是否本来就正常（决定 GPIO4_C4 要不要改板）
#   ③ GPIO4_C4 的上电默认电平（pcie_sata_pwr 是否靠主动拉低来供电）
#
# 全部只读，不改任何东西。把本脚本传到板上（adb push / U 盘 / scp 均可）：
#   sh board-check.sh
# 或直接复制粘贴到串口终端。

say() { printf '\n===== %s =====\n' "$1"; }

say "0. 基础信息"
uname -a 2>/dev/null
[ -f /proc/device-tree/model ] && printf 'model: ' && tr -d '\0' < /proc/device-tree/model && echo
cat /proc/cmdline 2>/dev/null

say "1. 网口设备是否存在"
ls /sys/class/net 2>/dev/null
for n in eth0 eth1; do
    if [ -e "/sys/class/net/$n" ]; then
        echo "--- $n ---"
        cat "/sys/class/net/$n/address" 2>/dev/null
        cat "/sys/class/net/$n/operstate" 2>/dev/null
        ethtool "$n" 2>/dev/null | grep -E "Speed|Duplex|Link detected"
    else
        echo "$n 不存在"
    fi
done

say "2. 设备树里 gmac 节点的真实状态（原厂应为 disabled）"
for p in /proc/device-tree/ethernet@fe1b0000 /proc/device-tree/ethernet@fe1c0000; do
    [ -d "$p" ] || { echo "$p 不存在"; continue; }
    printf '%s status=' "$p"
    [ -f "$p/status" ] && tr -d '\0' < "$p/status" || echo "(无 status 属性＝默认启用)"
    [ -f "$p/phy-mode" ] && printf '  phy-mode=' && tr -d '\0' < "$p/phy-mode" && echo
done

say "3. 内核有没有认出 GMAC / PHY"
dmesg 2>/dev/null | grep -i -E "gmac|stmmac|dwmac|PHY addr|mdio" | tail -30

say "4. SATA —— 最关键的一项"
dmesg 2>/dev/null | grep -i -E "ata[0-9]|ahci|sata|combphy" | tail -30
echo "--- 块设备 ---"
lsblk 2>/dev/null || cat /proc/partitions

say "5. GPIO 现状（找 gpio4 / gpio-148 附近）"
if [ -f /sys/kernel/debug/gpio ]; then
    grep -i -E "gpio-1(4[0-9]|5[0-9])|gpio4|gpiochip4" /sys/kernel/debug/gpio 2>/dev/null | head -40
else
    echo "/sys/kernel/debug/gpio 不可读（需要 root，或 debugfs 未挂）"
fi

say "6. GPIO4_C4 (= gpio 148) 上电默认电平"
# RK3588: gpio4 基址 pin 编号 = bank4 * 32 + C*8 + 4 = 128 + 16 + 4 = 148
if command -v gpioget >/dev/null 2>&1; then
    gpioget gpiochip4 20 2>/dev/null && echo "  (0=低电平 → pcie_sata_pwr 低有效时表示已使能)"
else
    echo "无 gpioget（libgpiod 未装），跳过"
fi
# 备选：直接看 pinmux 归属
for f in /sys/kernel/debug/pinctrl/*/pinmux-pins; do
    [ -f "$f" ] || continue
    grep -E "pin 148|GPIO4-20" "$f" 2>/dev/null
done

say "7. 结论提示"
cat <<'EOF'
判读方法：
  ① 第 1 节若只有 eth0 没有 eth1，且第 3 节完全没有 fe1c0000 的痕迹
     → 第二颗 PHY 可能没贴，双千兆只剩一路，需先确认硬件。
  ② 第 4 节能看到 ata1: SATA link up 且 lsblk 有 sdX
     → 原厂固件下 SATA 正常，说明 pcie_sata_pwr 靠用户态拉低供电。
       此时换到我们的 DTS（删除该属性）后若掉盘，就必须改板。
     若原厂固件下 SATA 就认不到盘
     → 问题不在 DTS，先查盘/线/供电，别急着改板。
  ③ 第 6 节读出 0（低）
     → 上电即已使能，删掉 pcie_sata_pwr 属性大概率无影响。
     读出 1（高）
     → 必须有人主动拉低才供电，删属性 = SATA 断电，改板不可避免。
EOF
