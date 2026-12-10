# ZYSJ2288A 板级硬件事实清单（从原厂固件反推）

> 用途：给飞牛 fnOS（unifreq linux-6.18.y）与 iNextOS（armbian rk-6.1-rkr5.1）两棵内核树
> 写板级 DTS 时，唯一可用的静态事实来源。
> 结论先看第 5 节：**这棵树不能当网络接线的真值，必须先实测。**

## 1. 这棵树的身份

| 项 | 值 |
|---|---|
| 文件 | `dts/rk3588-zysj2288a-v10.dtb`（279,642 B） |
| model | `Rockchip RK3588 ZYSJ 2288A V10 Board` |
| compatible | `rockchip,rk3588-ZYSJ-2288A-v10`, `rockchip,rk3588-evb1-lp4-v10`, `rockchip,rk3588` |
| 规模 | 1555 节点 / 8411 属性 / 1199 个 label |
| 固件 | `update-rk3588(12.0.1_#6286_2288a-v2.0)-lvds_edp_hdmi_1920_1080` |
| 厂商自述 | `device_kernel_info = "2288A-v10"` |

**兼容串里的 `evb1-lp4-v10` 是关键**：这棵树是**从 RK3588 EVB1 板级 dtsi 派生**出来的，
大量节点（`gmac0` 的 `mdio/phy@1`、`rtl8111-isolate` 引脚组、`vcc3v3_pcie30`、四路 PCIe、
combphy 配置）都带着 EVB 的血统。凡是"看起来像参考板默认值"的东西，都不能当成实物接线。

## 2. 两个 GMAC：原厂状态

```
ethernet@fe1b0000 (gmac0)  status = "disabled"   无 pinctrl-0，无 phy-mode
ethernet@fe1c0000 (gmac1)  status = "disabled"   无 pinctrl-0，无 phy-mode
uio@fe1b0000 / uio@fe1c0000 (rockchip,uio-gmac)  status = "disabled"
```

**原厂安卓固件根本没有启用有线网**——两个 GMAC 都是关的，连 pinmux 都没配。
这解释了"这块板有问题"：出厂系统在网络上本来就是空的（产品定位是 `lvds_edp_hdmi_1920_1080`
的显示设备，靠 SDIO WiFi 联网）。

## 3. GMAC0 的 14 个焊盘 vs 板上现有占用

pad 号按 `bank:pin`（0-7=A0-A7, 8-15=B0-B7, 16-23=C0-C7）。

| pad | RGMII 信号 | 现占用者（节点） | 那个 net 是什么 | 让位代价 |
|---|---|---|---|---|
| GPIO2_A6 | RXD2 | — | 空闲 | — |
| GPIO2_A7 | RXD3 | — | 空闲 | — |
| GPIO2_B6 | TXD0 | — | 空闲 | — |
| GPIO2_B7 | TXD1 | — | 空闲 | — |
| GPIO2_C1 | RXD0 | — | 空闲 | — |
| GPIO2_C2 | RXD1 | — | 空闲 | — |
| GPIO2_B0 | RXC | `i2c8m1-xfer` → `rt5616-sound` | 音频 codec I2C SCL | 音频失效 |
| GPIO2_B1 | TXD2 | `i2c8m1-xfer` | 音频 codec I2C SDA | 音频失效 |
| GPIO2_B2 | TXD3 | `g4_reset` (rkxx_user-gpio) | 4G 模组复位 | 无（已放弃 4G） |
| GPIO2_B3 | TXC | `cpu_usb_pwr` (rkxx_user-gpio) | USB 供电使能 | **USB 失效风险** |
| GPIO2_C0 | TXEN | `g4_power` (rkxx_user-gpio) | 4G 模组供电 | 无（已放弃 4G） |
| GPIO4_C2 | RXDV | `pwm2m2-pins` (`pwm@fd8b0020`) | 风扇/背光 PWM | 风扇调速失效 |
| GPIO4_C4 | MDC | `pcie_sata_pwr` (rkxx_user-gpio) | **SATA 电源使能（低有效）** | **SATA 断电** |
| GPIO4_C5 | MDIO | `system_led` (rkxx_user-gpio) | 系统指示灯 | LED 失效 |
| GPIO4_C3 | CLKINOUT | `usb_pwr` / `vcc5v0_host` | USB 5V 使能 | RGMII 不需要此脚，可保留 |

## 4. GMAC1 的 14 个焊盘 vs 板上现有占用

| pad | RGMII 信号 | 现占用者 | 说明 |
|---|---|---|---|
| GPIO3_A0 | TXD2 | `sdiom1-pins` (`mmc@fe2d0000`, okay, non-removable) | SDIO WiFi |
| GPIO3_A1 | TXD3 | 同上 | SDIO WiFi |
| GPIO3_A2 | RXD2 | 同上 | SDIO WiFi |
| GPIO3_A3 | RXD3 | 同上 | SDIO WiFi |
| GPIO3_A4 | TXC | 同上 | SDIO WiFi |
| GPIO3_A5 | RXC | 同上 | SDIO WiFi |
| GPIO3_A7 | RXD0 | `mipim1-camera2-clk` (`gc2053@37`) | MIPI 摄像头 |
| GPIO3_B0 | RXD1 | `mipim1-camera3-clk` (`gc2093@7e`) | MIPI 摄像头 |
| GPIO3_B1 | RXDV | `bt-reset-gpio` (`wireless-bluetooth`) | 蓝牙复位 |
| GPIO3_B3 | TXD0 | — | 空闲 |
| GPIO3_B4 | TXD1 | `bt-irq-gpio` | 蓝牙中断 |
| GPIO3_B5 | TXEN | — | 空闲 |
| GPIO3_C2 | MDC | `uart7m1-rtsn` / `uart7-gpios` | 蓝牙 HCI uart7 |
| GPIO3_C3 | MDIO | `uart7m1-ctsn` / `vcc3v3-pcie30` gpio | 蓝牙 + PCIe3 供电 |
| GPIO3_B6 | CLKINOUT | — | 空闲 |

**14 个里 12 个被占**，其中 6 个是 SDIO WiFi 的唯一一组焊盘 → 板载 SDIO WiFi 与 GMAC1 千兆
在焊盘层面互斥（同一 pad 不可能同时是 func1 和 func2）。

## 5. 结论：这棵树不是接线真值（必须实测）

把第 3、4 节并起来看会发现一件事：**GMAC 的 28 个焊盘，几乎每一个都已经挂在别的功能上**
——SATA 电源、系统 LED、风扇 PWM、USB 供电、音频 I2C、SDIO WiFi、双摄像头、蓝牙、uart7、PCIe3 供电。

这只有三种解释，必须靠实物分辨：

| 可能 | 含义 | 对"双千兆 + 全部外设正常" |
|---|---|---|
| **A. 板子就是这棵树描述的显示款** | 没有 RJ45，只有 WiFi | 双千兆无从谈起（硬件不存在） |
| **B. 板子是 NAS 款，这棵树是共用/旧款树** | 有 1~2 个 RJ45，走线与树里写的完全不同 | 树里所有 pad 分配作废，必须实测重新推 |
| **C. 混合款** | 1 个 RJ45 走 GMAC0，第二个口是 PCIe 网卡 | 树里 `pcie@fe180000` + `rtl8111-isolate` 是线索，可全部功能并存 |

**判据**：不要相信任何 DTS（包括这棵树）对 GMAC 的描述，用实机探测定案（第 6 节）。

## 6. 实机探测定案方案

三个 DTS 变体，逐个刷、看 `ip link` / `dmesg`，谁 link up 谁就是真接线：

| 变体 | gmac0 | gmac1 | SDIO WiFi | 目的 |
|---|---|---|---|---|
| P0 | RGMII 千兆 | off | on | 若 eth0 有 carrier → 第一个口在 GMAC0；若 WiFi 出卡 → SDIO 也在 |
| P1 | off | RGMII 千兆 | off | 若 eth1 有 carrier → 第二个口在 GMAC1（则 WiFi 必须让位） |
| P2 | RGMII 千兆 | RMII 100M | on | 若两个口都 link 且 WiFi 出卡 → 这是唯一能全都要的配置 |

判据命令（每刷一次跑一遍）：

```bash
ip -br link                      # 期望出现 eth0/eth1
for i in /sys/class/net/eth*; do echo "${i##*/} $(cat $i/carrier 2>/dev/null) $(cat $i/speed 2>/dev/null)"; done
dmesg | grep -iE 'stmmac|dwmac|PHY|link up|Cannot attach'
ls /sys/bus/sdio/devices/        # SDIO WiFi 是否枚举
lspci -nn                        # 是否有 PCIe 网卡（RTL8111/8125 = 10ec:8168/8125）
ls /sys/class/ata_port/ /sys/class/block  # SATA 是否认盘
```

`dmesg` 里 `MDIO device at address N is missing` / `Cannot attach to PHY` = 该组 pad 上没 PHY，
即这个口不在那组焊盘上——这本身就是有效结论。

## 7. 对两棵目标内核树的影响

- **两棵树都要用同一份板级硬件事实**（本文档），但 DTS 写法不同：
  - fnOS：`unifreq/linux-6.18.y`，板级 dts 放内核树 `arch/arm64/boot/dts/rockchip/`，`build-dtb.sh` 编
  - iNextOS：`armbian/linux-rockchip @ rk-6.1-rkr5.1`，放 `patch/kernel/rk35xx-vendor-6.1/dt/`
- **两棵树都不能照抄这棵安卓树**（它是 5.10/6.1 android-common 形态，属性名与节点组织与 Linux 基线不同）：
  只取"这块板用了哪些 GPIO / 哪些外设 / PHY 地址"这类**事实**，写法一律按目标树基线。
- 安卓树**不再作为交付目标**，只作事实来源与回归对照。
