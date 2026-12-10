# 交付路线：ZYSJ2288A → 飞牛 fnOS + iNextOS

> 口径变更（2026-12-10）：**安卓不再作为交付目标**，只作硬件事实来源与回归对照。
> 交付物 = 两套板级支持层（iNextOS vendor 6.1 / 飞牛 unifreq 6.18），要求
> **SATA、WiFi、HDMI、USB 全部正常，双网口跑满千兆**。

## 0. 现在的真实起点

板子是空的，只能进 loader（MASKROM/rockusb）。所以顺序不能倒：

```
能起机  →  探测真实接线  →  定稿板级 DTS  →  两套系统成品镜像  →  逐项验收
```

原厂安卓固件（`update-rk3588(12.0.1_#6286_2288a-v2.0)…img`）是**唯一现成的板级描述**，
它的 DTB 已经把这块板的 PMIC、稳压器、eMMC、显示、USB、SATA 全部 bring-up 过——
这是最可靠的起机基线，也是 Phase 1 的起点。

## 1. 可行性判定（必须先说清楚）

用户要的四件事：**双千兆 + 板载 WiFi + SATA + USB**。

焊盘级事实（见 `hw-facts.md`）：

| 需求 | 占用的焊盘 | 与谁冲突 |
|---|---|---|
| GMAC1 千兆（RGMII 14 脚） | GPIO3_A0~A5、A7、B0、B1、B3、B4、B5、C2、C3 | **SDIO WiFi 六脚**、双 MIPI 摄像头、蓝牙、uart7 |
| GMAC0 千兆（RGMII 14 脚） | GPIO2_A6/A7/B0/B1/B2/B3/B6/B7/C0/C1/C2、GPIO4_C2/C4/C5 | **SATA 电源使能**、系统 LED、风扇 PWM、**USB 供电**、音频 I2C、4G |

结论分两种情况，只有实测能分辨：

- **若第二个 RJ45 走 GMAC1** → 与板上 SDIO WiFi 抢同一组 6 个焊盘，**"双千兆 + WiFi" 物理不可能**
  （同一 pad 不可能同时是 func1 和 func2，没有软件解）。
- **若第二个 RJ45 走 PCIe 网卡** → 四件事**全部成立**，且不需要 GMAC1。
  **这条有实证线索**：板上 WiFi 出厂就是启用的 SDIO（`mmc@fe2d0000` okay + `sdio-pwrseq`），
  说明 GMAC1 的 A0~A5 早被 WiFi 占了；而原厂树同时把 `pcie@fe180000` 打开并引用
  `rtl8111-isolate` 引脚组——RK3588 同框架的官方 NAS 板 `rk3588-easepi-r2.dts`
  就是 **4× RTL8125 全走 PCIe、完全不用 GMAC** 的先例。

同理 **GMAC0 那 8 个冲突脚（含 SATA 电源、USB 供电）也必须实测**：若这些 net 真实存在，
GMAC0 千兆会伤 SATA/USB；若它们只是共用树里的历史命名，则无影响。

## 2. 三阶段

### Phase 1 — iNextOS 板级仓 + 第一张 TF 镜像（当前）
- 仓：新建 `lyw-zysj`，形态照 `lyw-hh`（H88K，同为 RK3588 + vendor 6.1）
- 内核树：`armbian/linux-rockchip @ rk-6.1-rkr5.1`（`KERNELPATCHDIR=rk35xx-vendor-6.1`）
- **一镜像两 DTB，切 `fdtfile` 就能换配置**（探测不必重刷）：
  - `rk3588-zysj2288a-net-a.dtb`：gmac0 + gmac1 都千兆，SDIO WiFi 关
  - `rk3588-zysj2288a-net-b.dtb`：gmac0 千兆，SDIO WiFi 保留，gmac1 关
- 参考件已入仓（`refs/vendor-6.1/`，sha 固定）：
  `rk3588-easepi-r2.dts`（官方 NAS 板）、`rk3588-hinlink-h88k.dts`（我们自己的 RK3588 板，
  含 `&gmac0` 的 `rgmii-rxid` + `tx_delay` + `snps,reset-delay` 成熟写法）、
  `rk3588-evb1-lp4.dtsi` + `rk3588-evb1-lp4-v10.dts`（原厂树的 EVB 血统来源）

### Phase 2 — 起机后探测，定稿
一次刷机，两个 DTB 切换，跑同一套判据：

```bash
ip -br link                                   # eth0/eth1 是否出现
for i in /sys/class/net/eth*; do echo "${i##*/} carrier=$(cat $i/carrier) speed=$(cat $i/speed)"; done
dmesg | grep -iE 'stmmac|dwmac|PHY|link up|Cannot attach to PHY'
lspci -nn                                     # 是否有 PCIe 网卡（10ec:8168 / 10ec:8125）
ls /sys/bus/sdio/devices/                     # SDIO WiFi 是否枚举
lsblk; dmesg | grep -iE 'ata[0-9]|SATA link up'   # SATA 是否认盘
dmesg | grep -iE 'hdmi|drm'                   # HDMI 是否出图
lsusb                                         # USB 是否枚举
```

`MDIO device at address N is missing` / `Cannot attach to PHY` = 该组焊盘上没有 PHY，
这本身就是结论（这个口不在那组脚上）。判别表：

| 观测 | 结论 | 定稿动作 |
|---|---|---|
| net-a 下 eth0+eth1 都有 carrier | 双 RJ45 都在 GMAC 上 | WiFi 只能改 USB/PCIe，DTS 用 net-a |
| net-a 下只有 eth0 有 carrier，net-b 下 WiFi 出卡 | 第二个口在 PCIe / 或不存在 | DTS 用 net-b，第二口交给 PCIe 驱动 |
| net-a 下两个都没 carrier | 该板 RJ45 不在 GMAC0/1 的默认焊盘上 | 回头读 PHY 芯片丝印与走线，重推 pad |
| net-b 下 SATA 认不到盘 | `GPIO4_C4` 真是 SATA 电源使能 | 改板：把使能网割到空闲 GPIO，DTS 绑 regulator |

### Phase 3 — 飞牛 fnOS（unifreq linux-6.18.y）
- 仓形态照 `lyw-hk`（H88K 飞牛仓）：`dts/` + `dts/fnos-accel.dtsi` + `build-dtb.sh` + 三层门禁
- 硬件事实与 Phase 2 结论**完全复用**，只把属性写法换成 6.18 基线口径
- 加速器（GPU/VPU/NPU/RGA/AV1）逐节点照官方同 SoC 参照件，CMA 按官方 256M

## 3. 本轮已落地的工具

`tools/fdt-edit.py` —— **不依赖 dtc 的 DTB 读写器**（本机无 dtc，WSL 被沙箱黑名单）。

- 解析 → 树模型 → 改属性 → 重新序列化，写盘前自证可回读
- 自证：原厂 279,642 B DTB 往返后 **1555 节点逐节点、逐属性、逐字节一致**
- 已用它生成 `probe/_s1.dtb`（gmac0 使能 + 五组 pinctrl 挂上，phandle 全部解析成功）

这个工具的意义：**板子是空的、没有 dtc 的情况下，仍能直接对着原厂 DTB 做探测**，
不必先等 CI 跑完一整轮内核构建。

## 4. 验收判据（两套系统同一套）

见 `hw-facts.md` 第 6 节 + 本文件 Phase 2 命令块。补充两条硬线：

- **一板一轮只验一类改动**：先启动 + 网口身份，再 SATA/WiFi，最后 HDMI/USB
- **未上板一律标"未验证"**：CI 绿只证明能构建，不等于板上可用
