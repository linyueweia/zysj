# 四份 DTB 的功能矩阵（CI 编译产物实测）

本文记录 `ci/build-dtb.sh` 在真实内核树上编出的四份 DTB，逐个节点读出来的启用状态。
数据来源是编译产物本身（`tools/fdt-edit.py --dump`），不是源码意图。

| 产物 | 内核树 | 用途 |
|---|---|---|
| `rk3588-zysj2288a-v10-inextos-dual.dtb` | armbian `rk-6.1-rkr5.1` | iNextOS，双 GMAC 千兆 |
| `rk3588-zysj2288a-v10-inextos-wifi.dtb` | 同上 | iNextOS，PCIe 第二口 + SDIO WiFi |
| `rk3588-zysj2288a-v10-fnos-dual.dtb` | unifreq `linux-6.18.y` | 飞牛，双 GMAC 千兆 |
| `rk3588-zysj2288a-v10-fnos-wifi.dtb` | 同上 | 飞牛，PCIe 第二口 + SDIO WiFi |

## 1. 逐项状态

| 功能 | 节点 | inextos-dual | inextos-wifi | fnos-dual | fnos-wifi |
|---|---|---|---|---|---|
| eMMC（起机盘） | `mmc@fe2e0000` | okay / 8bit HS400 | 同 | 同 | 同 |
| SD 卡槽 | `mmc@fe2c0000` | okay / 4bit | 同 | 同 | 同 |
| SDIO WiFi | `mmc@fe2d0000` | disabled | **okay** | disabled | **okay** |
| 网口1 千兆 | `ethernet@fe1b0000` | okay / rgmii | 同 | 同 | 同 |
| 网口2 千兆 | `ethernet@fe1c0000` | **okay / rgmii** | disabled | **okay** | disabled |
| 调试串口 | `serial@feb50000` | okay / uart2m0 | 同 | 同 | 同 |
| SATA0 | `sata@fe210000` | okay | 同 | 同（phys 在 sata-port@0） | 同 |
| combphy0_ps | `phy@fee00000` | okay | 同 | 同 | 同 |
| pcie2x1l2 | `pcie@fe190000` | disabled（让给 SATA） | 同 | 同 | 同 |
| HDMI0 / HDMI1 | `hdmi@fde8/defa0000` | okay | 同 | 同 | 同 |
| HDMI 音频 | `hdmi0-sound` / `hdmi1-sound` | okay + i2s6 | 同 | okay + i2s5/i2s6 | 同 |
| USB2 ×4 | `fc800000/840000/880000/8c0000` | okay | 同 | 同 | 同 |
| USB3 OTG（TypeC） | `usb@fc000000` | okay | 同 | 同 | 同 |
| USB3 HOST1 | `usb@fc400000` | okay | 同 | 同 | 同 |
| USB3 xHCI 备用 | `usb@fcd00000` | disabled | disabled | disabled | disabled |
| PCIe 3×4 | `pcie@fe150000` | okay（独立 phy@fee80000） | 同 | 同 | 同 |
| PCIe 2×1l0（M.2） | `pcie@fe170000` | okay | 同 | 同 | 同 |
| PCIe 2×1l1 | `pcie@fe180000` | okay | 同 | 同 | 同 |
| GPU | `gpu@fb000000` | okay | 同 | 同 | 同 |
| NPU | `npu@fdab/ac/ad0000` | okay | 同 | **okay（本仓补开）** | 同 |

## 2. 为什么有两套

RK3588 的 GMAC1 只有唯一一组 RGMII 焊盘，其 `GPIO3_A0~A5` 正是板载 SDIO WiFi
（`sdiom1-pins`）与蓝牙 uart 的唯一一组脚 —— **双千兆与板载 WiFi 是焊盘级互斥**。
所以按"第二个 RJ45 到底接哪里"分成两套，一次刷机即可分辨：

- 第二个 RJ45 接 GMAC1 → 用 `dual`
- 第二个 RJ45 接 PCIe 网卡（如 RTL8111/8125）→ 用 `wifi`，两路千兆照跑，
  且 WiFi 保留

## 3. 仍然被牺牲 / 未启用的项

| 项 | 原因 |
|---|---|
| 蓝牙 | 本板走 uart7(C2/C3) + reset/irq(B1/B4)，EVB 的 `uart8` 蓝牙配置引脚不对且与 SDIO 打架；`dual` 下 B1/B4 又归 GMAC1。需单独移植 rk-bt + 固件 |
| 板载模拟音频（rt5616） | 挂 i2c8，`GPIO2_B0/B1` 与 GMAC0 的 RXC/TXD2 同脚 —— 与千兆互斥；HDMI 音频不受影响 |
| 风扇调速 | 本板风扇在原厂树里是 pwm2 = `GPIO4_C2`，即 GMAC0 的 RXDV；四线风扇全速转 |
| USB3 xHCI 备用口 | 与 PCIe2x1l1 共用 combphy2_ps，判给 PCIe |
| SATA 供电 | `GPIO4_C4` 同时是 GMAC0_MDC 与原厂 `pcie_sata_pwr`，需插盘实测（见 `tools/board-check.sh`） |

## 4. 校验链

1. 两棵真实内核树上 `cpp + dtc` 编出 dtb（不依赖交叉编译器）
2. `ci/build-dtb.sh` 按变体校验 8~11 项属性
3. `tools/pin-conflict-dtb.py` 对编译产物做两项正交判定：
   ① 两节点 pinctrl 落同一 pad ② `*-gpio(s)` 申请已被外设占用的 pad
4. 四份产物当前均 **PASS（无跨节点引脚冲突）**

这套检查器在本轮实际拦下了 4 类"编得过、上板不工作"的问题：
GMAC1 与 EVB 残留抢焊盘（9+4 处）、调试串口选错 mux（uart2m2 撞蓝牙复位）、
SD 总线撞 TypeC 5V 使能与 EVB 风扇 pwm9、以及 6.1 的 fiq-debugger 抢同一组串口脚。
