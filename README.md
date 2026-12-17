# Chip2Lib 芯库

**从数据手册 PDF 到嘉立创 EDA 专业版零错误器件库的自动生成工具。**

`#嘉立创EDA AI生态热身赛` ｜ 工具生态赛道 ｜ MIT License ｜ v1.0（2026-12-16）

> 给一颗新芯片建库，不用再翻 100 页 PDF 手工抠引脚、算焊盘、摆符号。一条命令产出「芯片卡 + 原理图符号 + IPC-7351B 封装 + 约束规则卡 + 可直接打开的 `.eprj3` 工程」，并自带零错自检、39 类变异注入测试与 lceda-pro 无头实测验收。

---

## 项目演示视频

- 在线播放 / 下载：[GitHub Release v1.0.0](https://github.com/gongplus/chip2lib/releases/tag/v1.0.0)（直链 [`chip2lib_demo_1080p.mp4`](https://github.com/gongplus/chip2lib/releases/download/v1.0.0/chip2lib_demo_1080p.mp4)）
- 成片（1920×1080，2 分 36.8 秒，中文字幕）：[`docs/video/chip2lib_demo_1080p.mp4`](docs/video/chip2lib_demo_1080p.mp4)
- 封面：[`docs/video/cover_1080p.png`](docs/video/cover_1080p.png)
- 分镜时间轴、核验说明与发布文案：[`docs/video/README.md`](docs/video/README.md)
- 旁白音色「闻怀之」· 百炼 `qwen-audio-3.1-tts-flash` 合成；视频展示真实 CLI 输出、真实数据手册页、lceda-pro 4.1.128 实测截图与异常拦截演示。

## 核心结果（全部可一键复现）

| 验收项 | 结果 |
|---|---|
| A1 手册 → 芯片卡 | 12 颗真实芯片，数据手册 SHA-256 12/12 校验通过；引脚溯源覆盖 100%；8 颗表格型芯片重跑确定性抽取**逐脚 100% 全等** |
| A2 符号/封装零错 | 12/12 芯片 lint + verify **0 issue**；与官方四层板参考工程 CH32V203C8T6 对拍：符号 48/48 脚（主功能名一致 46/48 = 95.83%，2 处差异为我方按手册表格写 `VDD_IO`、官方写 `VDD_VIO`）；LQFP-48 封装 48/48 焊盘，中心最大偏差 **0.0001 mm**，尺寸偏差 **0.0 mm** |
| A3 封装 IPC 合规 | 6 类封装族（LQFP / QFN / SOP / SOT-23 / SOT-223 / WSON）；焊盘号 = 引脚号 100%；`verify_bundle` 0 issue |
| A4 写回即可跑 | 3 个案例工程在 lceda-pro 4.1.128 无头实测：格式校验通过、**原理图 DRC = 0**（含 0 warning）、导出网表与设计逐脚一致（47/47、59/59、26/26）、PCB 焊盘网络与原理图一致 |
| A5 约束规则卡 | 12 颗芯片共 119 条规则；期望标签命中 **72/72（recall = 1.0）**；引脚引用错误 0 |
| A6 变异检测 | **39 类**语义变异，适用 **429/429 检出（100%）**、错误码类别匹配 429、基线误报 **0** |
| A7 3 个可运行案例 | `ch32v203-minimal`、`esp32-c3-flash`、`ch340c-usb-uart` 全部落盘并通过 A4 |
| A8 多模型兼容 | 6 家 OpenAI 兼容厂商预设（OpenAI / DeepSeek / 通义 / Moonshot / 豆包 / 智谱），无 Key 自动降级确定性模式；mock HTTP 端到端测试覆盖 3 家 |
| A9 社区交付 | 公开仓库 [`gongplus/chip2lib`](https://github.com/gongplus/chip2lib) 已推送且统一话题完整保留；演示视频（1080p 中文字幕）发布于 [GitHub Release v1.0.0](https://github.com/gongplus/chip2lib/releases/tag/v1.0.0)；调研/立项/规则/许可/视频文档齐全；真实用户反馈持续收集 |

完整逐项数据见 [`bench/report.md`](bench/report.md)（机器可读版 [`bench/benchmark.json`](bench/benchmark.json)）。赛事提交物速查与复现清单见 [`docs/03_提交说明与复现清单.md`](docs/03_提交说明与复现清单.md)。

## 安装

要求 Python ≥ 3.11（实测 3.11.9）；验证环节需要本机安装嘉立创 EDA 专业版（实测 4.1.128，自动探测 `D:\lceda-pro-4.1.128\lceda-pro.exe` 或通过 `--cli` 指定）。

```bash
git clone https://github.com/gongplus/chip2lib.git chip2lib && cd chip2lib
pip install -e ".[dev]"        # 运行依赖：pydantic / PyYAML / PyMuPDF / typer；开发：pytest
chip2lib doctor                # 检查 Python、lceda-pro CLI、12 份手册、芯片卡与 LLM 预设
```

> 未安装包时也可在仓库根目录用 `python -m chip2lib.cli <命令>`，并设 `PYTHONPATH=src`。

## 一条命令的体验

```bash
# 1) 从 PDF 抽引脚表（表格确定性优先，完全离线；每个脚带页码+坐标+原文）
chip2lib extract datasheets/esp32-c3.pdf --package "QFN-32-EP(5x5)" --mpn ESP32-C3 --pins 32 --no-llm

# 2) 全量零错自检（芯片卡 lint + 符号/封装/焊盘图形 verify）
chip2lib check --all

# 3) 39 类变异注入：每颗芯片 100% 检出 + 错误码类别匹配 + 基线 0 误报
chip2lib mutate --all

# 4) 生成约束规则卡（YAML + Markdown）并跑期望标签召回基准
chip2lib rules --all --benchmark

# 5) 写回 .eprj3：纯库工程 + 3 个可运行案例工程
chip2lib build --library            # -> dist/chip2lib_Library（12 颗芯片符号/封装/器件）
chip2lib build --all-cases          # -> cases/<slug>/（原理图 + PCB + 规则卡注记）

# 6) lceda-pro 无头实测一个案例：格式校验 + 原理图 DRC + 网表比对 + PCB 焊盘网
chip2lib verify cases/esp32-c3-flash --case esp32-c3-flash

# 7) 一键复现 A1–A9 基准报告（含 3 次 lceda 无头会话，约 90 秒）
chip2lib bench
pytest
```

`chip2lib build` 默认开启确定性构建（固定时间戳与全部 id，同输入逐字节可复现）；需要当前时间戳时加 `--live-ms`。

## 12 颗真实芯片基准

| 芯片 | 封装 | 引脚 | 抽取路径 | 确定性重跑逐脚全等 |
|---|---|---|---|---|
| CH32V203C8T6 | LQFP-48 | 48 | 表格确定性 | ✅ |
| ESP32-C3 | QFN-32-EP(5x5) | 33（含 EP） | 表格确定性 | ✅ |
| MPU-6050 | QFN-24-EP(4x4) | 25（含 EP） | 表格确定性 | ✅ |
| STM32F103RCT6 | LQFP-64 | 64 | 表格确定性 | ✅ |
| STM32F103VET6 | LQFP-100 | 100 | 表格确定性 | ✅ |
| W25Q64JVSSIQ | SOP-8(208mil) | 8 | 表格确定性 | ✅ |
| W25Q64JVZPIQ | WSON-8-EP(6x5) | 9（含 EP） | 表格确定性 | ✅ |
| ME6211C33M5G-N | SOT-23-5 | 5 | 表格确定性 | ✅ |
| CH340C | SOP-16 | 16 | 人工复核（图注型表格） | 溯源 16/16 |
| USBLC6-2SC6 | SOT-23-6 | 6 | 人工复核（合并单元格） | 溯源 6/6 |
| AMS1117-3.3 | SOT-223 | 4（含 TAB） | 人工复核 | 溯源 4/4 |
| 2N7002 | SOT-23-3 | 3 | 人工复核 | 溯源 3/3 |

每颗芯片的 YAML 芯片卡在 [`chips/`](chips/)，每条引脚事实带 `cite: {page, bbox, quote}` 可回溯手册原文；数据手册原件在 [`datasheets/`](datasheets/)（SHA-256 校验见基准 A1）。

## 3 个可运行案例（已过 lceda-pro 无头实测）

| 案例 | 内容 | 器件 | 网络 | NC 脚 | 原理图 DRC | 导出网表 = 设计 | PCB 焊盘网 = 原理图 |
|---|---|---|---|---|---|---|---|
| `ch32v203-minimal` | CH32V203C8T6 最小系统（USB 5V → ME6211 3V3） | 15 | 11 | 34 | 0 | 47/47 ✅ | ✅ |
| `esp32-c3-flash` | ESP32-C3 + W25Q64 外部 Flash + USBLC6 ESD + ME6211 | 14 | 16 | 15 | 0 | 59/59 ✅ | ✅ |
| `ch340c-usb-uart` | CH340C USB 转 UART（USBLC6 ESD + V3 去耦） | 7 | 9 | 8 | 0 | 26/26 ✅ | ✅ |

工程位于 [`cases/<slug>/`](cases/)，可直接用嘉立创 EDA 专业版打开（文件夹工程：`sch/Schematic1/P1.esch2` + `pcb/PCB1.epcb2` + `<slug>.eprj3` 索引）。每个案例原理图左下角自动写入主芯片的约束规则卡注记，PCB 预置全部焊盘的网络分配。

> PCB DRC 在「仅摆件、尚未布线」阶段会报 `Connection Error / No Connection`（未走线）与官方参考工程同样出现的 `Netlist Error` 无头提示；因此 PCB 侧验收口径为「`.epcb2` 焊盘网络与原理图导出网表逐脚一致」。

## 工作流与模块

```
chips/*.yaml  ←→  extract/（PDF 表格版面解析 + 多厂商 LLM 兜底 + 引用溯源）
   │
   ├─ check.py     芯片卡 lint + 符号/封装/焊盘图形三库一致性 verify（0 issue 门禁）
   ├─ ipc7351.py   IPC-7351B 焊盘计算（QFP/QFN/SOP/SOT-23/SOT-223/DFN + EP 钢网内缩）
   ├─ symbol.py / footprint.py / eprj3.py   生成 lceda-pro 记录流（SYMBOL/FOOTPRINT/DEVICE/SCH_PAGE/PCB）
   ├─ rules.py     手册 → 去耦/上拉/差分/晶振/EP 散热/NC 等约束规则卡（119 条）
   ├─ mutate.py    39 类语义变异注入（符号 11 + 封装 18 + 芯片卡 10）
   ├─ builder.py / cases.py   3 个案例工程与纯库工程写回（确定性构建）
   ├─ verify.py    lceda-pro 无头会话：format validate / 原理图 DRC / 网表导出 / PCB 焊盘网络比对
   ├─ official.py  与官方参考工程内嵌符号/封装逐项对拍
   └─ bench.py / cli.py        A1–A9 一键基准与 8 个 CLI 子命令
```

### 零错自检与变异测试

- `check.py`：芯片卡不变量（引脚号 1..N 连续/唯一、类型枚举、nc 标志一致、引用齐全、封装几何自洽）+ 符号文档（脚名/脚号/几何热点不重合）+ 封装文档（焊盘号=脚号、位置/尺寸/朝向、EP 尺寸与钢网、courtyard 包住全部焊盘）。
- `mutate.py`：39 类单点语义缺陷（改名、交换脚号、重复/缺失引脚、镜像/旋转/拉伸焊盘、缺 EP、EP 放大、courtyard 缩小、芯片卡几何矛盾等）。12 颗芯片共 429 个适用用例全部检出且错误码类别匹配，基线 0 误报。

### 约束规则卡

`chip2lib rules --all` 输出 [`rules/`](rules/)：每颗芯片一份 YAML + Markdown，共 119 条可执行设计约束（电源去耦、RESET/BOOT 上下拉、USB 差分与 ESD、晶振负载、EP 散热焊盘、NC 禁用脚等），每条带级别（must/should/info）、相关引脚、出处页码与原文摘录；期望标签召回 72/72 = 1.0，引脚引用错误 0。案例原理图自动写入规则卡摘要。

### 多模型兼容

`extract/llm.py` 走 OpenAI 兼容 `/chat/completions` 协议（Bearer 鉴权），预设 6 家厂商：

| 厂商 | 环境变量 | 默认模型 |
|---|---|---|
| OpenAI | `OPENAI_API_KEY` | `gpt-4o-mini` |
| DeepSeek | `DEEPSEEK_API_KEY` | `deepseek-chat` |
| 通义（DashScope） | `DASHSCOPE_API_KEY` | `qwen-plus` |
| Moonshot | `MOONSHOT_API_KEY` | `moonshot-v1-8k` |
| 火山方舟（豆包） | `ARK_API_KEY` | `doubao-1-5-pro-32k-250115` |
| 智谱 | `ZHIPU_API_KEY` | `glm-4-flash` |

任何 OpenAI 兼容端点可用 `CHIP2LIB_LLM_BASE_URL` + `CHIP2LIB_LLM_API_KEY` + `CHIP2LIB_LLM_MODEL` 接入；`CHIP2LIB_LLM_PROVIDER` 可指定尝试顺序。没有可用 Key 时自动降级为确定性表格抽取（无网络、可重复）。`tests/test_llm.py` 用本地 mock HTTP 服务验证 3 家厂商的 base_url / 模型 / Bearer 头 / JSON 解析与失败降级。

## 复现全部数字

```bash
pytest                                     # 61 项单元/集成测试（含 mock HTTP、确定性构建、官方对拍、路径解析、CLI）
chip2lib rules --all --benchmark           # 规则卡 72/72
chip2lib check --all && chip2lib mutate --all
chip2lib bench --skip-lceda                # 快速基准（跳过 3 次 lceda 会话，约 4 秒）
chip2lib bench                             # 完整基准（含 lceda-pro 无头实测，约 90 秒）
```

基准环境：Windows 10/11 + Python 3.11.9 + lceda-pro 4.1.128；报告生成时间与机器信息写入 `bench/benchmark.json`。

## 仓库结构

```
chips/        12 颗芯片卡（YAML：封装几何 + 带溯源的引脚表）
datasheets/   12 份真实数据手册 PDF（SHA-256 固化）
cases/        3 个可运行 .eprj3 案例工程（lceda-pro 无头实测通过）
rules/        12 颗芯片约束规则卡（YAML + Markdown）
bench/        benchmark.json + report.md（A1–A9 基准报告）
src/chip2lib/ 核心包（extract/ 抽取、ipc7351/ 封装、symbol/footprint/eprj3 格式、check/mutate/rules、builder/cases/verify/official/bench/cli）
tests/        61 项 pytest 测试
scripts/      芯片卡重建等辅助脚本
docs/         竞品调研报告、立项与提交说明、CLI 验证记录、演示视频（成片/封面/字幕/旁白）
research/     竞品调研原始数据（GitHub 话题仓库清单）
dist/         本地生成物（chip2lib build --library 输出，未入库）
references/   官方四层板参考工程（版权材料，未入库）
```

## 已知边界

- 4 颗图注型/合并单元格引脚表芯片（CH340C、USBLC6-2SC6、AMS1117-3.3、2N7002）走人工复核 + LLM 兜底路径，不参与确定性表格重跑全等判定；其余 8 颗为全自动表格抽取。
- 真实 LLM 在线调用需自备各厂商 API Key；仓库不包含任何 Key，协议层由 mock HTTP 测试覆盖。
- A4 的 PCB 侧验收为焊盘网络一致性（工程尚未布线/铺铜）；完整 PCB DRC 需在布线完成后执行。
- A9 已发布：公开仓库、统一话题与 1080p 演示视频均可在 GitHub 访问（[Release v1.0.0](https://github.com/gongplus/chip2lib/releases/tag/v1.0.0)）；真实用户反馈在 Issue 中持续收集。
- 当前固化验证环境为 Windows + lceda-pro 4.1.128；其它版本行为可能不同。

## 许可与致谢

本项目代码以 [MIT](LICENSE) 开源。符号/封装起始模板源自 easyeda-eprj3-skill（MIT），数据手册版权归各芯片厂商所有（仅作基准验证用途），详见 [`NOTICE`](NOTICE)。