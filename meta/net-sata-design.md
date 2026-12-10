# 双 GMAC 千兆 + SATA 重新设计

> 对象：众云世纪 ZYSJ2288A v1.0（RK3588）
> 依据：`dts/rk3588-zysj2288a-v10.dts`（原厂出厂固件反编译，279,642 B / 1,555 节点 / 8411 属性）
> **历史方案（安卓口径）**：本文件记录的是基于原厂 Android 设备树的引脚分析，
> 其中的引脚矩阵与让位清单仍是硬件事实依据，但交付物已改为
> `dts/zysj-2288a-net-dual.dtsi` / `-net-wifi.dtsi`（Linux 两树），见 README 第 9 节。
> 工具：`tools/pin-conflict.py`（引脚占用分析）、`tools/verify-dtsi.py`（dtsi 落地校验）

---

## 1. 结论先说

| 项目 | 原厂状态 | 本方案 | 备注 |
|---|---|---|---|
| eth0 / GMAC0 | `disabled`，无 phy-mode / pinctrl | **RGMII 千兆** | 让出音频 I2C、风扇 PWM、5 个用户 GPIO |
| eth1 / GMAC1 | `disabled`，同上 | **RGMII 千兆** | 让出 SDIO WiFi / 蓝牙 / uart7 / 双摄像头 |
| SATA0 | `okay`，配置本来就对 | 保持 `okay` | 供电脚 GPIO4_C4 被判给 MDC，见第 5 节 |
| SATA1 / SATA2 | `disabled` | 无法启用 | 与 PCIe2 x1 抢 combphy1/2，互斥 |

**双网口跑满千兆，代价是板载 SDIO WiFi 必须停。** 这不是配置取舍，是焊盘级互斥：RK3588 的 GMAC1 只有唯一一组 RGMII 焊盘，其中 6 个脚就是 SDIO 的唯一一组脚。同一焊盘同一时刻只能是一种 func。

上一版走的是 RMII 100M（避开那 6 个脚、保住 WiFi），但 RMII 物理上限 100M，不满足"跑满千兆"，已废弃。

---

## 2. 为什么 RMII 保不住千兆

| 方案 | 引脚数 | 与 SDIO WiFi 重叠 | 速率 |
|---|---|---|---|
| RGMII | 14（数据 8 + 控制 2 + 时钟 2 + MDIO 2） | **6**（GPIO3_A0~A5） | 1000M |
| RMII | 9（数据 4 + 控制 2 + 参考时钟 1 + MDIO 2） | **0** | 100M |

RMII 用 2 位数据线 × 50MHz 双沿 = 100Mbps，是协议上限，不存在"RMII 千兆"。
千兆只能走 RGMII 的 4 位数据 × 125MHz 双沿（DDR）。所以二者不可兼得。

---

## 3. 原厂为什么两个网口都是 disabled

不是忘了配，是**配不出来**。两个 `ethernet@` 节点只有控制器裸定义：

```
ethernet@fe1b0000 {
    compatible = "rockchip,rk3588-gmac", "snps,dwmac-4.20a";
    ... clocks / resets / power-domains 齐全 ...
    status = "disabled";
    /* 没有 phy-mode、没有 phy-handle、没有 pinctrl-0、没有 clock_in_out */
};
```

但 `wireless-wlan` 里声明了两路参考时钟：

```
clock-names = "refclko25_eth0_out", "refclko25_eth1_out";
```

说明硬件上两路 RGMII PHY 是画上去的，只是引脚全被外设占满，原厂索性关掉。

---

## 4. 引脚分配（让位后）

### 4.1 GMAC0（14 脚）

| 引脚 | RGMII 功能 | 原占用者 | 处置 |
|---|---|---|---|
| GPIO2_A6 | RXD2 | 空闲 | — |
| GPIO2_A7 | RXD3 | 空闲 | — |
| GPIO2_B0 | **RXC** | `i2c8m1-xfer`（rt5616 音频） | 停 i2c8 |
| GPIO2_B1 | **TXD2** | `i2c8m1-xfer` | 停 i2c8 |
| GPIO2_B2 | **TXD3** | `g4_reset`（rkxx_user-gpio） | 删属性 |
| GPIO2_B3 | **TXC** | `cpu_usb_pwr` | 删属性 |
| GPIO2_B6 | TXD0 | 空闲 | — |
| GPIO2_B7 | TXD1 | 空闲 | — |
| GPIO2_C0 | **TXEN** | `g4_power` | 删属性 |
| GPIO2_C1 | RXD0 | 空闲 | — |
| GPIO2_C2 | RXD1 | 空闲 | — |
| GPIO4_C2 | **RXDV** | `pwm2m2-pins`（风扇调速） | 停 pwm2 + pwm-fan |
| GPIO4_C4 | **MDC** | `pcie_sata_pwr` | 删属性，见第 5 节 |
| GPIO4_C5 | **MDIO** | `system_led` | 删属性 |

**GPIO4_C3（clkinout）刻意不用** —— 它是板上 `vcc5v0_host` 的使能脚（USB 5V）。RGMII 的 125M 走 `rgmii-clk` 组里的 TXC/RXC，不需要 25M clkinout 输出，所以不引用 `gmac0_clkinout`，USB 供电保持完好。

### 4.2 GMAC1（14 脚）

| 引脚 | RGMII 功能 | 原占用者 | 处置 |
|---|---|---|---|
| GPIO3_A0/A1 | TXD2/TXD3 | `sdiom1-pins`（SDIO WiFi） | **停 SDIO** |
| GPIO3_A2/A3 | RXD2/RXD3 | `sdiom1-pins` | **停 SDIO** |
| GPIO3_A4/A5 | TXC/RXC | `sdiom1-pins` | **停 SDIO** |
| GPIO3_A7 | RXD0 | `mipim1-camera2-clk`（gc2053） | 停摄像头 |
| GPIO3_B0 | RXD1 | `mipim1-camera3-clk`（gc2093） | 停摄像头 |
| GPIO3_B1 | RXDV | `bt-reset-gpio` | 停蓝牙 |
| GPIO3_B3 | TXD0 | 空闲（仅 disabled 的 i2s2） | — |
| GPIO3_B4 | TXD1 | `bt-irq-gpio` | 停蓝牙 |
| GPIO3_B5 | TXEN | 空闲（仅 disabled 的 pwm12） | — |
| GPIO3_C2 | MDC | `uart7m1-rtsn` + `uart7-gpios` + `uart_rts_gpios` | 停 uart7 + 蓝牙 |
| GPIO3_C3 | MDIO | `uart7m1-ctsn` + `vcc3v3_pcie30` | 停 uart7 + 停该 regulator |

`vcc3v3_pcie30` 的使能脚正是 GPIO3_C3。它只给 `pcie@fe150000`(3x4) / `pcie@fe160000`(3x2) 供电，而这两路原厂就是 `disabled`，没有任何 consumer，停掉不影响在用设备。在用的 `fe170000` / `fe180000` 两路 PCIe2 各有独立供电，不受牵连。

同样不含 `gmac1_clkinout`（GPIO3_B6），PHY 自带晶振。

---

## 5. 唯一无法在软件层解决的冲突：GPIO4_C4

```
GPIO4_C4  ──┬── GMAC0_MDC               （打开 GMAC0 就必须占用，125MHz 时钟输出）
            └── pcie_sata_pwr，低有效     （原厂用它做 SATA/PCIe 供电使能）
```

本方案把 C4 判给 MDC，因为千兆是硬需求。后果取决于这块板的 SATA 电源设计：

- **情况 A**：SATA 的 5V 是整板常供（2.5 寸 SSD 的典型接法），`pcie_sata_pwr` 只管 12V。
  插 2.5 寸盘能正常认盘，无需任何处理。
- **情况 B**：5V 也受这个脚控制。则 SATA 没电、认不到盘，软件无解，**必须改板**：
  把 SATA 电源使能网络从 GPIO4_C4 割到一个空闲 GPIO，再用 `regulator-fixed` 绑上。

**判定（实机 10 秒）**：

```sh
dmesg | grep -i -E "ata[0-9]|ahci"   # 有 link up 就是 A
lsblk                               # 能看到 sdX 就是 A
```

SATA 的 PHY 侧（`combphy0_ps` + `@fe210000`，`phys = <&combphy0_ps 1>`）配置本来就是正确的，
所以"SATA 不正常"若发生，几乎一定在供电，不在 DTS。

**在确认之前，不要拿这台机器长期跑 3.5 寸盘。**

### 5.1 另一个更硬的坑：combphy0_ps 只能给一个人

原厂安卓树里 SATA 是通的，但两棵 Linux 目标树（iNextOS 6.1 / 飞牛 6.18）的 EVB 基线
默认开的是 `pcie2x1l2`（`pcie@fe190000`）：

```
pcie@fe190000:  phys = <&combphy0_ps PHY_TYPE_PCIE>
sata@fe210000:  phys = <&combphy0_ps PHY_TYPE_SATA>
```

同一个 `combphy0_ps` 两个消费者，谁先 probe 谁占住。EVB 默认开前者、不开后者，
所以**照搬基线 = SATA 一定不认盘，跟供电无关**。

处理：板级显式 `&pcie2x1l2 { status = "disabled"; }`，把 combphy0 判给 SATA0。
两棵树同构，已落在 `dts/zysj-2288a-common.dtsi`，CI 每轮校验这一条。

这一条与 5 节的 `GPIO4_C4` 是两个独立问题：5.1 是"PHY 被抢"，5 是"电没给"。
两个都得对，SATA 才真的能用。

---

## 6. 让位清单与保留清单

### 停用（12 项）

| 功能 | 节点 | 被谁占 |
|---|---|---|
| SDIO WiFi | `mmc@fe2d0000` | GMAC1 RGMII 6 脚 |
| WiFi 电源序列 | `sdio-pwrseq` | 随 WiFi（GPIO0_C4，本不冲突） |
| WLAN 平台数据 | `wireless-wlan` | 随 WiFi（GPIO0_A2/C4） |
| 蓝牙 | `wireless-bluetooth` | GMAC1 B1/B4/C2/C3 |
| BT 串口 | `serial@feba0000`（uart7） | GMAC1 MDC/MDIO |
| 前摄 gc2053 | `i2c@fec90000/gc2053@37` | GMAC1 RXD0 |
| 后摄 gc2093 | `i2c@feab0000/gc2093@7e` | GMAC1 RXD1 |
| PCIe30 供电 | `vcc3v3-pcie30` | GMAC1 MDIO（其 consumer 本就 disabled） |
| 音频 codec rt5616 | `i2c@feca0000`（i2c8） | GMAC0 TXC/RXD3 |
| 风扇调速 | `pwm-fan` + `pwm@fd8b0020` | GMAC0 RXDV |
| 用户 GPIO 5 项 | `rkxx_user-gpio` 的 5 个属性 | GMAC0 MDC/MDIO/TXC/TXEN/RXD3 |

音频 I2C 和风扇 PWM 在 SoC 层面都有备选 pinmux 组（i2c8 有 m0/m2/m3/m4，pwm2 有 m0/m1），
但板上 SCL/SDA、PWM 走线是物理连在 B0/B1、C2 的，换 pinmux 组等于换焊盘，无效。

**`rkxx_user-gpio` 只删冲突的 5 个属性、不整体停用**：该驱动逐属性 `gpiod_get`，
任何一个脚被 GMAC 抢先 pinmux 都可能导致 probe 失败，进而连带丢掉 `lcd_bl_en` /
`lvds_display_en` / `mipi_display_en` 这些显示使能。显示是这台机器的主用途，必须保住。

### 保留（不受影响）

- **显示**：LVDS / eDP / HDMI、背光 `lcd_bl_en`(GPIO4_A7)、`lvds_display_en`(GPIO4_C6)、`vcc3v3_lcd_edp0`(GPIO2_C4)
- **USB**：`vcc5v0_host`(GPIO4_C3) 完好，包括 `usb_pwr` 等其余用户 GPIO
- **存储**：eMMC（`mmc@fe2e0000`，HS400）、SD 卡（`mmc@fe2c0000`）、SATA0
- **PCIe**：`fe170000` / `fe180000` 两路 PCIe2 x1（可插 M.2 WiFi / NVMe）
- **放弃 4G/5G**：其控制脚 `g4_power`/`g4_reset` 在 GPIO2_C0/B2，本就与 GMAC0 同脚

---

## 7. WiFi 走 USB（已定）

SDIO 那条路已被千兆占死，板上无线改走 **USB 无线网卡**，不动 DTS。

已核实可行：

| 项目 | 状态 | 证据 |
|---|---|---|
| USB2 host ×2 组 | 全 `okay` | `usb@fc800000`(EHCI) / `fc840000`(OHCI) / `fc880000`(EHCI) / `fc8c0000`(OHCI) |
| USB 5V 供电 | 完好 | `vcc5v0_host` 的使能脚 = `GPIO4_C3`，且 `regulator-always-on` |
| GPIO4_C3 归属 | 归 USB | 本方案刻意不用 `gmac0_clkinout`，该脚未被 GMAC 占用 |

备选（若改板）：M.2 / mini-PCIe 无线模块走 PCIe2 x1（`fe170000`/`fe180000` 在用），
需要在 DTS 里补 pcie 供电绑定。两条路都不需要 GPIO3_A0~A5。

---

## 8. 实机验证清单

按顺序跑，每步都有明确判据：

```sh
# ① 引脚是否真的抢到了
cat /sys/kernel/debug/pinctrl/*/pinmux-pins | grep -E "gpio3|gpio2"
#   看 gmac0/gmac1 是否显示 claimed，A0~A5 上不应再有 dw_mmc

# ② 两路 GMAC 是否 probe
dmesg | grep -i -E "gmac|stmmac|eth[01]"
#   期望 rk_gmac-dwmac fe1b0000.ethernet / fe1c0000.ethernet 各一条

# ③ PHY 地址（gmac1 的 mdio1 原厂是空节点，靠自动扫描）
dmesg | grep -i "PHY addr"
#   eth0 期望 addr 1；eth1 若扫不到或扫错，按 dtsi 注释写死 phy-handle

# ④ 速率（关键判据）
ethtool eth0 | grep -E "Speed|Duplex|Link detected"
ethtool eth1 | grep -E "Speed|Duplex|Link detected"
#   期望均为 1000Mb/s full / yes

# ⑤ 双向吞吐
iperf3 -c <对端> -t 20        # 期望 ≥ 900 Mbps
iperf3 -c <对端> -t 20 -R     # 反向同量级（排除单方向问题）

# ⑥ SATA 认盘（第 5 节判定）
dmesg | grep -i -E "ata[0-9]|ahci"; lsblk

# ⑦ SATA 稳定性（掉盘会立刻暴露）
fio --name=r --rw=randread --bs=4k --iodepth=32 --size=1G --runtime=600 \
    --filename=/dev/sdX --direct=1
```

**RGMII 眼图调参**：若 link 上但丢包/CRC 错，把 `phy-mode` 从 `rgmii-rxid` 改成 `rgmii`，
再二分 `tx_delay`（0x00~0x7F，起点 0x4f）。

---

## 9. 还缺的硬件参数

必须看原理图或实测，无法从固件推断：

1. **GMAC1 的 PHY 地址**：原厂 `mdio1` 是空节点。dtsi 里靠 stmmac 自动扫描（0~31 取第一个）。
2. **两路 PHY 的复位脚**：原厂没有任何 `snps,reset-gpio`。若 PHY 无内部上电复位，
   冷启动会概率性不 link，需要补 GPIO + `reset-delays-us`。
3. **SATA 电源是否依赖 GPIO4_C4**：见第 5 节，这条决定 SATA 要不要改板。

---

## 10. 复现校验

```sh
# 引脚冲突（让位前，用于确认问题范围）
python tools/pin-conflict.py dts/rk3588-zysj2288a-v10.dts \
    gmac0-miim gmac0-rgmii-clk gmac0-rgmii-bus gmac0-tx-bus2 gmac0-rx-bus2 \
    gmac1-miim gmac1-rgmii-clk gmac1-rgmii-bus gmac1-tx-bus2 gmac1-rx-bus2

# dtsi 落地校验（让位后，要求零冲突）
python tools/pin-conflict-dtb.py dist/rk3588-zysj2288a-v10-inextos-net-dual.dtb
```

`verify-dtsi.py` 查四件事：所有 `&label` 是否存在（拼错一个字母内核编译就失败）、
`/delete-property/` 的属性是否真的在原节点里、让位后网络 pinmux 是否零冲突、
以及让位节点集合是否如预期。反例测试（去掉让位段落）能正确报出 24 处冲突，说明它不是空转。
