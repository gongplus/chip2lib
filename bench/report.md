# Chip2Lib 验收基准报告（A1–A9）

- 生成时间：2026-12-16T21:58:12+08:00
- 环境：Python 3.11.9 / Windows-10-10.0.26300-SP0
- lceda-pro 实测：是；耗时 88.6s
- 复现：`chip2lib bench`（或 `python -m chip2lib.bench`）

| 编号 | 验收项 | 结果 | 关键数字 |
|---|---|---|---|
| A1 | 手册 → 芯片卡 | ✅ | 12 颗；SHA-256 12/12；溯源覆盖 ≥100.0%；确定性表格抽取 8/8 逐脚全等 |
| A2 | 符号/封装零错 | ✅ | 12/12 lint+verify 0 issue；官方符号引脚数 48/48，主名一致 95.83%；官方封装中心偏差 ≤0.0001 mm、尺寸偏差 0.0 mm |
| A3 | 封装 IPC 合规 | ✅ | 12 颗、6 类封装族；焊盘号=引脚号 100%；verify_bundle 0 issue |
| A4 | 写回即可跑 | ✅ | ch32v203-minimal: ERC=0, 网表 47/47, PCB网表一致=True；esp32-c3-flash: ERC=0, 网表 59/59, PCB网表一致=True；ch340c-usb-uart: ERC=0, 网表 26/26, PCB网表一致=True |
| A5 | 约束规则卡 | ✅ | ['2N7002', 'AMS1117-3.3', 'CH32V203C8T6', 'CH340C', 'ESP32-C3', 'ME6211C33M5G-N', 'MPU-6050', 'STM32F103RCT6', 'STM32F103VET6', 'USBLC6-2SC6', 'W25Q64JVSSIQ', 'W25Q64JVZPIQ'] 颗；命中 72/72（recall=1.0）；引脚引用错误 0 |
| A6 | 变异检测 | ✅ | 39 类变异；适用 429 例，检出 429（100.0%），代码类别匹配 429；基线误报 0 |
| A7 | 3 个可运行案例 | ✅ | ch32v203-minimal（15 器件/11 网/34 NC）；esp32-c3-flash（14 器件/16 网/15 NC）；ch340c-usb-uart（7 器件/9 网/8 NC） |
| A8 | 多模型兼容 | ✅ | 6 家预设：ark, dashscope, deepseek, moonshot, openai, zhipu；无 Key 降级=是 |
| A9 | 社区交付 | ✅ | 公开仓库 gongplus/chip2lib；README 与视频简介保留统一话题；1080p 中文字幕演示视频发布于 GitHub Release v1.0.0；调研/立项/规则/许可/视频文档齐全 |

## A4 案例实测明细

| 案例 | 器件 | 网络 | NC 脚 | format validate | 原理图 DRC | 网表导出=设计 | PCB 焊盘网=原理图 | 检查项 |
|---|---|---|---|---|---|---|---|---|
| ch32v203-minimal | 15 | 11 | 34 | True | 0 | True（47/47）| True | True |
| esp32-c3-flash | 14 | 16 | 15 | True | 0 | True（59/59）| True | True |
| ch340c-usb-uart | 7 | 9 | 8 | True | 0 | True（26/26）| True | True |

> PCB DRC 在未布线阶段会报大量 `Connection Error / No Connection`（未铺铜布线）与官方参考工程同样出现的 `Netlist Error` 无头提示；因此 PCB 侧以 `.epcb2` 焊盘网络与原理图网表的逐脚一致性作为验收口径。

## A2 官方参考工程逐项比对（CH32V203C8T6 / LQFP-48）

- 官方 SYMBOL uuid `d2f47ec11c3cfb9c`：引脚数 48 vs 48（一致=True）；主功能名一致 46/48（95.83%）；差异：[{'pin': 24, 'official': 'VDD_VIO_1', 'chip2lib': 'VDD_IO_1'}, {'pin': 48, 'official': 'VDD_VIO_3', 'chip2lib': 'VDD_IO_3'}]
- 官方 FOOTPRINT uuid `f3115d51c8c57bba`：焊盘数 48 vs 48；焊盘中心最大偏差 0.0001 mm；X/Y 尺寸最大偏差 0.0/0.0 mm

## A6 变异明细

| 芯片 | 适用 | 检出 | 代码匹配 | 基线误报 |
|---|---|---|---|---|
| 2N7002 | 35 | 35 | 35 | 0 |
| AMS1117-3.3 | 35 | 35 | 35 | 0 |
| CH32V203C8T6 | 35 | 35 | 35 | 0 |
| CH340C | 35 | 35 | 35 | 0 |
| ESP32-C3 | 38 | 38 | 38 | 0 |
| ME6211C33M5G-N | 35 | 35 | 35 | 0 |
| MPU-6050 | 38 | 38 | 38 | 0 |
| STM32F103RCT6 | 35 | 35 | 35 | 0 |
| STM32F103VET6 | 35 | 35 | 35 | 0 |
| USBLC6-2SC6 | 35 | 35 | 35 | 0 |
| W25Q64JVSSIQ | 35 | 35 | 35 | 0 |
| W25Q64JVZPIQ | 38 | 38 | 38 | 0 |

## A5 规则卡逐芯片

| 芯片 | 规则数 | 期望标签命中 | Recall | 引脚引用错误 |
|---|---|---|---|---|
| 2N7002 | 1 | 0/0 | 1.0 | 0 |
| AMS1117-3.3 | 6 | 4/4 | 1.0 | 0 |
| CH32V203C8T6 | 15 | 9/9 | 1.0 | 0 |
| CH340C | 13 | 6/6 | 1.0 | 0 |
| ESP32-C3 | 15 | 11/11 | 1.0 | 0 |
| ME6211C33M5G-N | 8 | 6/6 | 1.0 | 0 |
| MPU-6050 | 15 | 10/10 | 1.0 | 0 |
| STM32F103RCT6 | 14 | 7/7 | 1.0 | 0 |
| STM32F103VET6 | 12 | 7/7 | 1.0 | 0 |
| USBLC6-2SC6 | 5 | 4/4 | 1.0 | 0 |
| W25Q64JVSSIQ | 7 | 3/3 | 1.0 | 0 |
| W25Q64JVZPIQ | 8 | 5/5 | 1.0 | 0 |

