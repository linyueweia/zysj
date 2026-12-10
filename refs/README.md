# refs —— 上游参照件

这里的文件全部来自公开内核树，用于**离线核对 label 与板级写法**（本机无 dtc、无网络时也能查）。
不参与编译：CI 编译用的是现场稀疏克隆的真实内核树，本目录只是对照。

## 来源

| 目录 | 仓库 | 分支 | 许可 |
|---|---|---|---|
| `vendor-6.1/` | [armbian/linux-rockchip](https://github.com/armbian/linux-rockchip) | `rk-6.1-rkr5.1` | GPL-2.0+ OR MIT |
| `fnos-6.18/` | [unifreq/linux-6.18.y](https://github.com/unifreq/linux-6.18.y) | `main` | GPL-2.0+ OR MIT |

所有文件保留原 SPDX 头，未做修改。

## 两棵树的 label 分布（关键差异，写 dts 必看）

| label | 6.1 位置 | 6.18 位置 |
|---|---|---|
| `gmac0` / `mdio0` | `rk3588.dtsi` | `rk3588-extra.dtsi` |
| `gmac1` / `mdio1` | `rk3588s.dtsi` | `rk3588-base.dtsi` |
| `gmac0_*` pinctrl | `rk3588-vccio3-pinctrl.dtsi` | `rk3588-extra-pinctrl.dtsi` |
| `gmac1_*` pinctrl | `rk3588s-pinctrl.dtsi` | `rk3588-base-pinctrl.dtsi` |
| `sata0` / `combphy0_ps` | `rk3588s.dtsi` | `rk3588-base.dtsi` |
| `pcie2x1l2` | `rk3588s.dtsi` | `rk3588-base.dtsi` |

两侧 `gmac{0,1}_{miim,tx_bus2,rx_bus2,rgmii_clk,rgmii_bus}` 的 **label 名完全一致**，
所以 `dts/zysj-2288a-common.dtsi` 能一份共用。

## 对照件清单

`vendor-6.1/`
- `rk3588.dtsi` / `rk3588s.dtsi` — SoC 节点（gmac0 在 3588、gmac1 在 3588s）
- `rk3588-vccio3-pinctrl.dtsi` / `rk3588s-pinctrl.dtsi` — pinctrl 组
- `rk3588-evb1-lp4.dtsi` / `rk3588-evb.dtsi` / `rk3588-rk806-dual.dtsi` — EVB 板级基线
- `rk3588-evb1-lp4-v10-linux.dts` — 实际要照抄的 Linux 入口（非 Android 版）
- `rk3588-linux.dtsi` — chosen / aliases / cspmu 等 Linux 专用节点

`fnos-6.18/`
- `rk3588.dtsi`（166 B 薄壳）/ `rk3588-base.dtsi` / `rk3588-extra.dtsi` / `rk3588-opp.dtsi`
- `rk3588-base-pinctrl.dtsi` / `rk3588-extra-pinctrl.dtsi`
- `rk3588-evb1-v10.dts` — 上游 EVB 板级（整份 .dts，CI 会剥掉 `/dts-v1/;` 后 include）
