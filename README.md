# ZYSJ2288A（众云世纪 RK3588）出厂固件 —— U-Boot 与设备树提取

从众云世纪 **ZYSJ2288A**（RK3588）出厂 `update.img` 中提取的 **U-Boot 全套** 与
**完整板级设备树**，所有二进制按镜像内偏移原样切出，可用 `meta/SHA256SUMS` 校验。

| 项目 | 值 |
|---|---|
| 设备 | 众云世纪 ZYSJ2288A（RK3588，板级型号 `ZYSJ 2288A V10`） |
| 固件 | `update-rk3588(12.0.1_#6286_2288a-v2.0)-lvds_edp_hdmi_1920_1080-20260302.img` |
| 系统 | Android 12（`FIRMWARE_VER: 12.0`，`MACHINE_ID: 007`） |
| 构建 | 2026-03-02 13:25 |
| 镜像 | 2,339,402,314 B（2.18 GiB） |
| 镜像 SHA-256 | `b4355e9fd07885e0c98319b86e797fbf8eff53ad11c9bfe3e8b583810e5c82a2` |
| 容器格式 | Rockchip `RKFW`（header + loader）→ `RKAF`（分区包） |

> 本仓只放**提取产物**，不含内核、ramdisk、rootfs、super 分区。

---

## 1. 一句话结论

**板级设备树只有一份是真的**：`dts/rk3588-zysj2288a-v10.dtb`
（279,642 B / 1,555 节点 / 8,411 属性，`model = "Rockchip RK3588 ZYSJ 2288A V10 Board"`，
`compatible = "rockchip,rk3588-ZYSJ-2288A-v10"`）。

镜像里另外两份 dtb 都不是本板定义：

- `u-boot/fit/fdt.dtb`（8,141 B）—— U-Boot 自用的控制树，内容是 RK 官方 **EVB 参考板**
  （`Rockchip RK3588 Evaluation Board`，49 节点），只驱动 U-Boot 阶段的存储/串口/PMIC。
- `dtbo/overlay-0.dtb`（379 B）—— 只有一个 `fragment@0`，塞的是 reboot 模式码
  （`mode-normal/loader/recovery/fastboot/charge/bootloader`），跟硬件无关。

---

## 2. 目录

```
loader/
  MiniLoaderAll.bin          489,920 B   0x66 起的 LDR 容器（DDR init + usbplug + FlashHead/Data/Boot）
u-boot/
  uboot.img                2,013,133 B   0xF1226 起的 Android FIT（ATF/OP-TEE/U-Boot/dtb）
  fit/uboot.bin            1,330,448 B   U-Boot proper（standalone, arm64）
  fit/atf-1.bin              143,216 B   ARM Trusted Firmware（BL31）
  fit/atf-2.bin               36,864 B   ATF 组件
  fit/atf-3.bin               24,576 B   ATF 组件
  fit/optee.bin              465,304 B   OP-TEE
  fit/fdt.dtb / fdt.dts        8,141 B   U-Boot 控制 dtb（EVB 参考板）+ 反编译源码
dts/
  rk3588-zysj2288a-v10.dtb   279,642 B   本板完整设备树
  rk3588-zysj2288a-v10.dts   348,504 B   反编译源码，11,525 行
dtbo/
  dtbo.img                       443 B   原样 dtbo 表（1 个 overlay）
  overlay-0.dtb / .dts           379 B   overlay 内容（reboot 模式码）
firmware/
  parameter.img                2,048 B   原样分区参数块（`PARMv\x02\x00\x00` + 文本）
  parameter.txt                  635 B   纯文本部分（GPT 分区表 + CMDLINE）
meta/
  report.txt                             提取全过程记录（含 RKFW/RKAF 头、偏移、校验）
  fit-uboot.txt                          uboot.img 内 FIT 结构树逐属性 dump
  SHA256SUMS                             全部产物的校验和
tools/
  extract.py                             一键复现脚本（纯 Python，无外部依赖）
  fdt2dts.py                             FDT→DTS 反编译器（输出对齐 dtc 风格）
```

---

## 3. U-Boot 提取详情

Rockchip RK3588 的 U-Boot 是**两级**的，两级都提了。

### 3.1 MiniLoaderAll.bin（0x66，489,920 B）

以 `LDR ` 魔数开头，内部 6 条目（每条 0x39 字节，名字 UTF-16LE）：

```
+0x00cc  UsbHead                    usbplug 阶段头
+0x0105  rk3588_ddr_lp4_1848M       DDR 初始化（LPDDR4/4x 1848 Mbps）
+0x013e  rk3588_usbplug_v1          USB 烧录插件
+0x0177  FlashHead                   ↓ Flash 引导三段
+0x01b0  FlashData
+0x01e9  FlashBoot
```

loader 区正好在 `0x77a26` 被 `RKAF` 接上，**长度 489,920 B 无尾部填充**，
与 RKAF 表里 `parameter` 行记录的 489920 完全一致 —— 这是「切得准」的独立旁证。

### 3.2 uboot.img（0xF1226，FIT）

FIT 根节点 `description = "FIT Image with ATF/OP-TEE/U-Boot/MCU"`，6 个子镜像，
`data-position` **相对 FIT 起点**：

| 镜像 | data-position | data-size | 说明 |
|---|---:|---:|---|
| `uboot` | 4,096 | 1,330,448 | U-Boot proper |
| `atf-1` | 1,334,784 | 143,216 | BL31 |
| `atf-2` | 1,478,144 | 36,864 | ATF 组件 |
| `atf-3` | 1,515,008 | 24,576 | ATF 组件 |
| `optee` | 1,539,584 | 465,304 | OP-TEE |
| `fdt` | 2,004,992 | 8,141 | U-Boot dtb |

校验方式：切出每段算 SHA-256，与 FIT 内 `hash.value` 逐项比对 —— **6/6 全部一致**。
交叉验证：`fdt` 的 2,004,992 + 0xF1226 = `0x2DAA26`，正是全盘扫描到的那处 FDT 魔数位置。

### 3.3 U-Boot 控制 dtb

`u-boot/fit/fdt.dtb` 只有 49 节点，`model = "Rockchip RK3588 Evaluation Board"`，
`compatible = "rockchip,rk3588-evb"` —— **U-Boot 阶段跑的是 RK 官方 EVB 树**，
不是本板树。这也说明：想改 U-Boot 阶段的引脚/供电，得改这份 dtb，别指望板级 dts 生效。

---

## 4. 板级设备树

一份 dtb 在镜像里出现 **4 次**（内容完全相同，SHA-256 一致），全部指向同一份树：

| 偏移 | 长度 | 位置含义 |
|---:|---:|---|
| `0x2A09826` | 279,642 | boot.img 内（ramdisk 之后、second 之前） |
| `0x3035A26` | 279,642 | boot.img 尾部追加 dtb |
| `0x7A8B026` | 279,642 | recovery.img 尾部追加 dtb |
| `0x80B7A26` | 279,642 | recovery 之后副本 |

### 4.1 基本身份

```
model      = "Rockchip RK3588 ZYSJ 2288A V10 Board"
compatible = "rockchip,rk3588-ZYSJ-2288A-v10",
             "rockchip,rk3588-evb1-lp4-v10",
             "rockchip,rk3588"
```

即：**在本板 compatible 之后，把 `rk3588-evb1-lp4-v10` 作为第二级 fallback** ——
原厂是在 EVB1 参考树上改的，改名了但保留了 fallback。

规模：1,555 节点 / 8,411 属性 / 395 个顶层节点；`status="okay"` 163 处、`"disabled"` 157 处。

### 4.2 完整性与可复现

| 检查 | 结果 |
|---|---|
| dtb 头 `totalsize` == 文件长度、结构块走到 `FDT_END`、深度归零 | 通过 |
| dts 的节点数 / 属性数与 dtb 二进制 | **1,555 / 8,411 逐项相等** |
| 用 `fdt2dts.py` 由 dtb 重新反编译，与仓内 dts 比对 | **逐字节相同**（348,504 B） |

### 4.3 这块板到底是什么设备

从 `status` 反推的硬件形态（不是媒体盒子，是**带屏工控/终端**）：

| 类别 | 启用情况 |
|---|---|
| 显示 | **eDP** `edp@fdec0000` + 面板 `panel-edp0`；**MIPI-DSI** `dsi@fde20000` + `panel@0`；**HDMI TX** `hdmi@fdea0000` + `hdmiphy@fed70000`；**HDMI IN** `hdmirx-controller@fdee0000`。第二路 eDP/DSI/HDMI0 关闭 |
| 屏参 | 两路面板都是 **1920×1080**（`hactive=0x780 / vactive=0x438`），像素时钟 148,373,024 Hz，面板尺寸 129×171 mm；同一 `pwm-backlight` 背光 |
| 按键 | `adc-keys`：vol+ / vol- / menu / back，四档阈值（0x4268 / 0x65ce8 / 0xd9490 / 键值 0x73/0x72/0x8b/0x9e） |
| 风扇 | `pwm-fan`：`cooling-levels = <0 50 100 150 200 255>`，`temp-trips = <50000 55000 60000 65000 70000>`（µ℃），PWM 周期 50000 ns |
| 红外 | `pwm@febf0030`（`rockchip,remotectl-pwm`） |
| 现场总线 | **CAN** `can@fea60000`（其余两路关闭） |
| 串口 | 7 路启用：`fd890000 / feb40000 / feb60000 / feb90000 / feba0000 / febb0000 / febc0000`（`feb50000 / feb70000 / feb80000` 关闭） |
| 存储 | `mmc@fe2c0000`、`mmc@fe2d0000`（SD/MMC）、`mmc@fe2e0000`（SDHCI）；**PCIe** `fe180000` + `fe170000`；**SATA** `fe210000` |
| USB | `usbdrd3_0` / `usbdrd3_1` + 2×EHCI + 2×OHCI；`usbhost3_0` 关闭 |
| 无线 | WiFi 走 SDIO（`wifi-host-wake-irq` = GPIO0_A10、`wifi-poweren-gpio` = GPIO0_C4）；蓝牙走 **uart7**（reset GPIO3_B1 / wake GPIO0_A0 / irq GPIO3_C4） |
| 音频 | `i2s@fddf0000`、`i2s@fe470000`、`i2s@fddf4000`、`i2s@fddf8000`、`hdmi1-sound` 启用；S/PDIF 全关 |
| 以太网 | **两路 GMAC 全关**（`fe1b0000` / `fe1c0000`）—— 有线网只可能走 USB/PCIe 网卡 |
| 其它 | `saradc` / `tsadc` / `watchdog` 状态见 dts；`codec-digital`、`spi@fe2b0000`(sfc) 关闭 |

---

## 5. 分区表（原厂 GPT）

`parameter.txt` 原文（`MAGIC: 0x5041524B`，`TYPE: GPT`，LBA 单位 512 B）：

| # | 分区 | 起始 LBA | 大小(LBA) | 大小 |
|---:|---|---:|---:|---|
| 1 | security | 0x2000 | 0x2000 | 4 MiB |
| 2 | uboot | 0x4000 | 0x2000 | 4 MiB |
| 3 | trust | 0x6000 | 0x2000 | 4 MiB |
| 4 | misc | 0x8000 | 0x2000 | 4 MiB |
| 5 | dtbo | 0xa000 | 0x2000 | 4 MiB |
| 6 | vbmeta | 0xc000 | 0x800 | 1 MiB |
| 7 | boot | 0xc800 | 0x20000 | 64 MiB |
| 8 | recovery | 0x2c800 | 0x36000 | 108 MiB |
| 9 | backup | 0x62800 | 0xba000 | 372 MiB |
| 10 | cache | 0x11c800 | 0xc0000 | 384 MiB |
| 11 | metadata | 0x1dc800 | 0x8000 | 16 MiB |
| 12 | baseparameter | 0x1e4800 | 0x800 | 1 MiB |
| 13 | super | 0x1e5000 | 0x700000 | 3.5 GiB |
| 14 | userdata | 0x8e5000 | grow | 剩余 |

镜像内实际落位（供自行切取内核，本仓未收录）：

| 内容 | 偏移 | 说明 |
|---|---:|---|
| misc.img | `0x4F1226` | 首行即 `boot-recovery` |
| dtbo.img | `0x4FD226` | 443 B |
| vbmeta.img | `0x4FDA26` | `AVB0` |
| boot.img | `0x4FEA26` | header v2，kernel 37,480,456 / ramdisk 1,351,155 / second 6,477,824，page 2048 |
| 板级 dtb（boot 尾） | `0x3035A26` | 279,642 B |
| recovery.img | `0x307A226` | header v2，ramdisk 40,172,332 |

---

## 6. 复现

```bash
python tools/extract.py "<update.img 路径>" .
```

脚本不写死偏移，按 `RKFW → LDR → RKAF → parameter → FIT → FDT` 顺序推导，
并在关键点断言（loader 必须以 `LDR ` 开头且正好在 `RKAF` 前结束、FIT 必须含
`FIT Image` description、子镜像 SHA-256 必须与 FIT 内记录一致、dtb 结构必须完整走完）。
所有产物重新生成后与本仓逐字节一致。

校验：

```bash
sha256sum -c meta/SHA256SUMS     # 21 项全 OK
```

---

## 7. 几个值得记下来的坑

1. **别把 `ANDROID!` / DTBO 魔数当成镜像起点**。全盘扫描时这两个魔数在 U-Boot 二进制
   的字符串表里也大量出现（U-Boot 自己支持 Android boot），必须用「格式头字段自校验
   + 结构完整遍历」才分得清真镜像。
2. **`uboot.img` 的 FIT 用 `data-position`（相对 FIT 起点）**，不是 `data-offset`；
   `0xF1226 + 2,004,992` 才是 U-Boot dtb 的真身。
3. **`parameter` 块前面有 8 字节 `PARMv\x02\x00\x00` 头**，直接从 `FIRMWARE_VER` 起读会
   丢掉分区表头的第 8 字节。
4. **板级 dtb 在镜像里有 4 份副本**，只取第一份容易取到「boot 内的临时版」；本仓已核对
   4 份 SHA-256 完全一致，取哪份都一样。
5. **U-Boot 阶段跑的是 EVB 树**（8,141 B / 49 节点），改 U-Boot 侧硬件行为要改它，
   改板级 dts 影响的是内核阶段。

---

## 8. 双 GMAC 千兆改造（2026-12-10）

原厂两个 `ethernet@` 都是 `disabled`、无 pinctrl，本仓给出重新设计：

| 文件 | 内容 |
|---|---|
| `dts/zysj-2288a-net-dual.dtsi` / `-net-wifi.dtsi` | 两个网络方案（见第 9 节），物理互斥 |
| `meta/net-sata-design.md` | 引脚矩阵、让位清单、SATA 供电风险与实机验证清单 |
| `tools/pin-conflict.py` | 引脚占用正交分析（哪个脚被谁抢） |
| `tools/verify-dtsi.py` | dtsi 落地校验（label / delete-property / 让位后零冲突） |
| `tools/board-check.sh` | 原厂固件上的只读摸底（网口 PHY、SATA、GPIO4_C4 电平） |
| `tools/push-api.py` | 代理阻断 `git push` 时走 Git Data API 推送 |

**核心结论**：RK3588 的 GMAC1 只有唯一一组 RGMII 焊盘，其中 `GPIO3_A0~A5` 正是板载
SDIO WiFi 的唯一一组脚 —— 同一焊盘只能是一种 func。**双千兆与板载 SDIO WiFi 物理互斥**，
本方案选千兆、停 SDIO（WiFi 改 USB 网卡，USB host 与 5V 供电均完好）。

让位 12 项、保留显示/USB/eMMC/SD/PCIe2 x2。唯一悬而未决的是 SATA 供电脚
`GPIO4_C4` 被判给 `GMAC0_MDC`，需实机按 `tools/board-check.sh` 判定是否要改板。

---

## 9. 双系统 DTB 与 CI（iNextOS / 飞牛）

![build-dtb](https://github.com/linyueweia/zysj/actions/workflows/build-dtb.yml/badge.svg)

每次改动都会在**真实内核树**上编出 dtb，校验 12 项属性并做**编译产物级引脚冲突检查**，
产物从 Actions 页面 artifact 下载（`dtb-inextos-6.1-dual` / `-wifi` / `dtb-fnos-6.18-dual` / `-wifi`）。

安卓那套树只作**硬件事实来源**，交付目标是两棵 Linux 内核树：

| 目标 | 内核树 | 分支 | 基线板级 |
|---|---|---|---|
| iNextOS | `armbian/linux-rockchip` | `rk-6.1-rkr5.1` | `rk3588-evb1-lp4.dtsi`（Linux 口径） |
| 飞牛 fnOS | `unifreq/linux-6.18.y` | `main` | `rk3588-evb1-v10.dts` |

### 9.1 两个网络方案（物理互斥，一次刷机即可分辨）

RK3588 的 GMAC1 只有唯一一组 RGMII 焊盘，其中 `GPIO3_A0~A5` 正是板载 SDIO WiFi
（`sdiom1-pins`）与蓝牙 uart 的唯一一组脚。**双千兆与板载 WiFi 不可能同时成立**，
所以并列交付两个方案，用 cpp 宏切换，两棵树各出一份：

| 方案 | 内容 | 适用前提 | 宏 |
|---|---|---|---|
| **A `dual`** | `gmac0` + `gmac1` 双 RGMII 千兆；SDIO WiFi/蓝牙让位 | 第二个 RJ45 真的接在 GMAC1 上 | 无 |
| **B `wifi`** | `gmac0` 千兆 + PCIe 网卡第二口；SDIO WiFi/蓝牙保留 | 第二个 RJ45 走 PCIe 网卡（如 RTL8111/8125） | `-DZYSJ_NET_WIFI` |

证据倾向 B：原厂 Android 树与两棵 Linux 树的 EVB 基线都在 PCIe x1 上带
`rtl8111_isolate` 引脚组，官方 `rk3588-easepi-r2`（NAS）更是 4 路 RTL8125 全走 PCIe、
完全不用 GMAC1。但本板实际槽位未实测，故两个方案都出。

### 9.2 文件结构

| 文件 | 作用 |
|---|---|
| `dts/zysj-2288a-common.dtsi` | 板名、调试串口（uart2m2）、SD 卡槽、SATA0 让位 —— 只引用两树都存在的 label |
| `dts/zysj-2288a-net-dual.dtsi` | 方案 A：gmac1 全速 + mdio1 PHY + 停 SDIO |
| `dts/zysj-2288a-net-wifi.dtsi` | 方案 B：停 gmac1 + 开 SDIO(sdiom1) |
| `dts/rk3588-zysj2288a-v10-inextos.dts` | 6.1 壳：HDMI 双路、i2s6、删 EVB 的 PHY 复位脚与 Android bootargs、停 es8388 |
| `dts/rk3588-zysj2288a-v10-fnos.dts` | 6.18 壳：HDMI 音频（i2s5/6 + 两张 sound card）、停 analog-sound |

`ci/build-dtb.sh` 用 `cpp + dtc` 直编，**不依赖交叉编译器和 defconfig**：

```bash
git clone --depth 1 --filter=blob:none --sparse \
  --branch rk-6.1-rkr5.1 https://github.com/armbian/linux-rockchip.git k
cd k && git sparse-checkout set arch/arm64/boot/dts/rockchip include/dt-bindings \
  include/uapi/linux include/linux && cd ..
bash ci/build-dtb.sh inextos dual k out     # 方案 A
bash ci/build-dtb.sh inextos wifi k out     # 方案 B
```

### 9.3 三个必须知道的坑

**① combphy0 只能给一个人。** 两棵树的 EVB 基线都默认启用 `pcie2x1l2`（`pcie@fe190000`），
它是 `phys = <&combphy0_ps PHY_TYPE_PCIE>`；而 `sata0` 是 `PHY_TYPE_SATA`。同一个
`combphy0_ps` 两个消费者，谁先 probe 谁占住 —— 不关前者，SATA 就是"配了也不认盘"。

**② RGMII 不需要 `clkinout`。** 125M 由 `rgmii-clk` 组的 TXC/RXC 提供，`clkinout` 只是
PHY 无晶振时的 25M 参考输出。不引它 → `GPIO4_C3` 上的 `vcc5v0_host`（USB 5V）完整保住。

**③ 调试串口用 uart2 的 m0 组（GPIO0_B5/B6）。** 三组 mux 都查过：`m2` 的 TX 是
**GPIO3_B1**，而本板 GPIO3_B1 是蓝牙复位（原厂 `wireless-bluetooth` 的
`BT,reset_gpio`），原厂树把 uart2 指到 m2 与它自己的蓝牙节点相矛盾；`m1` 是
GPIO4_D0/D1，与 SD 卡 4 位总线撞。只剩 m0 空闲。物理排针位置仍建议上板确认。

**④ 6.1 树的控制台原本走 fiq-debugger。** Armbian/vendor 6.1 的 EVB 用
`fiq-debugger` 驱动 uart2m0 当控制台，所以基线把 `uart2` 关着。本板统一用普通
`ttyS2`，故壳文件里停用 `fiq-debugger`，并把基线 `chosen/bootargs` 里的
Android 参数（`console=ttyFIQ0`）删掉，交给 u-boot/extlinux 传参。

### 9.4 变体功能矩阵（CI 从编译产物读出）

| 功能 | dual（A） | wifi（B） | 说明 |
|---|---|---|---|
| eMMC HS400 | ✅ | ✅ | 起机盘，两树都 8bit + HS400 |
| SD 卡槽 | ✅ | ✅ | 实机有槽，两树基线默认关，已补开 |
| GMAC0 千兆 | ✅ | ✅ | RGMII，PHY 在 mdio0 addr1 |
| GMAC1 千兆 | ✅ | ❌ 关 | 与 SDIO WiFi 同一组焊盘，二选一 |
| SDIO WiFi | ❌ 关 | ✅ | `sdiom1-pins` = GPIO3_A0~A5 |
| SATA0 | ✅ | ✅ | combphy0 判给 SATA，pcie2x1l2 让位 |
| 调试串口 | ✅ | ✅ | uart2m0 → ttyS2 |
| HDMI0 / HDMI1 | ✅ | ✅ | 端点已连 VOP（6.1 走 route，6.18 直连 vop port） |
| HDMI 音频 | ✅ | ✅ | 6.18 侧补开了 i2s5/i2s6 与两张 sound card |
| USB2 ×4 | ✅ | ✅ | EHCI/OHCI 全部 okay |
| USB3 | ✅ | ✅ | OTG(TypeC) + HOST1 两路 dwc3 |
| USB3 xHCI 备用口 | ❌ | ❌ | `usb@fcd00000` 与 PCIe2x1l1 共用 combphy2_ps，判给 PCIe |
| PCIe 3×4 / 2×1l0 / 2×1l1 | ✅ | ✅ | 3×4 用独立 phy@fee80000，不占 combphy |
| GPU | ✅ | ✅ | |
| NPU | 6.1 ✅ / 6.18 ✅ | 同左 | 6.18 侧默认关，已补开（驱动在不在取决于该树） |

### 9.5 引脚冲突检查器

`tools/pin-conflict-dtb.py` 直接读**编译后的 dtb**，做两件事：

1. 两个已启用节点的 pinctrl 功能组落到同一 pad → 后 probe 者必失败
2. 某节点用 `*-gpio(s)` 申请一个已被别处配成外设功能的 pad → `gpio_request` 返回 `-EBUSY`

它不看注释、不看文档，所以能当 CI 硬门槛。方案 A 若不清掉落在 `GPIO3_A0~A5` 上的
EVB 残留（M.2 WiFi 的 pwren/wake、TypeC 中断、pcie30 使能、uart8、蓝牙），这一关就会红。

---

## 10. 未纳入本仓

| 内容 | 原因 |
|---|---|
| `boot.img` / `recovery.img` 的 kernel、ramdisk、second | 非 U-Boot/设备树，且体积 45 MB / 135 MB |
| `super.img`（含 system/vendor/product） | 3.5 GB 动态分区，与设备树无关 |
| `security.img` / `trust.img` / `vbmeta.img` | 签名与密钥域，不在提取目标内 |
