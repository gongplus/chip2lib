# Chip2Lib 芯库 · 作品演示视频

`#嘉立创EDA AI生态热身赛` ｜ 工具生态赛道

## 在线播放与发布

- 发布页：[GitHub Release v1.0.0](https://github.com/gongplus/chip2lib/releases/tag/v1.0.0)
- 视频直链：[`chip2lib_demo_1080p.mp4`](https://github.com/gongplus/chip2lib/releases/download/v1.0.0/chip2lib_demo_1080p.mp4)
- 封面直链：[`cover_1080p.png`](https://github.com/gongplus/chip2lib/releases/download/v1.0.0/cover_1080p.png)
- 发布简介完整保留统一话题 `#嘉立创EDA AI生态热身赛`；公开仓库 README 同步保留该话题。

## 文件

| 文件 | 说明 |
|---|---|
| `chip2lib_demo_1080p.mp4` | 成片：1920×1080 / 30 fps / H.264 + AAC / 2 分 36.8 秒，已烧录中文字幕 |
| `cover_1080p.png` | 视频封面（1920×1080） |
| `../audio/chip2lib_voiceover_wenghuaizhi.mp3` | 旁白原轨：闻怀之音色，`qwen-audio-3.1-tts-flash`（百炼语音合成），155.52 s |
| `../video_script.md` | 分镜脚本与口播稿来源 |

## 内容结构（与旁白逐段对齐）

| 时间 | 段落 | 画面 |
|---|---|---|
| 0:00–0:11 | 痛点半分镜 | 100 页真实数据手册第 15 页，人工手抠引脚表、算焊盘、画符号；错 1 脚报废整板 |
| 0:11–0:15 | 标题卡 | Chip2Lib 芯库：把这件事变成一条命令；PDF → CLI → `.eprj3` → 嘉立创 EDA |
| 0:15–0:30 | 成绩单 | 12 颗真实芯片 / 3 个可运行工程 / 39 类变异 429/429 检出 / 规则卡 72/72 / 基线 0 误报；底部生成 `chip2lib bench` A1–A8 PASS |
| 0:30–0:55 | 演示 1：表格确定性抽取 | 真实命令 `chip2lib extract datasheets/esp32-c3.pdf ... --no-llm`，33 脚逐脚输出到终端；右侧真实手册表格与 `cite` 页码/坐标/原文；脚注/断行清洗；8/8 表格型 100% 一致，4 颗图注型兜底 |
| 0:55–1:24 | 演示 2：自检 / 变异 / 规则卡 | 真实 `chip2lib check --all`（12 行 OK）与 `chip2lib mutate --all`（12 行 OK，Σ 429 检出 / 429 错误码匹配 / 0 误报）；异常演示：删除 1 个 `cite.page` 后 `LINT_CITE` 拦截；规则卡示例与 72/72 |
| 1:24–1:59 | 演示 3：写回即可跑 | 3 个可运行工程；嘉立创 EDA 专业版 4.1.128 真实截图（原理图 DRC=0、PCB 焊盘网络）；真实 `chip2lib verify` 输出；47/47、59/59、26/26；放大展示原理图左下角自动生成的约束规则卡 |
| 1:59–2:29 | LLM 增强层 & 官方库对拍 | 6 家 OpenAI 兼容预设（OpenAI / DeepSeek / 通义 / Moonshot / 豆包 / 智谱）；无 Key 自动降级为确定性模式；LQFP-48 封装 48 焊盘与官方参考工程对拍：中心最大偏差 0.0001 mm，尺寸偏差 0.0 mm |
| 2:29–2:36.8 | 收尾 | MIT 开源；`pip install -e .` → `chip2lib bench` → `pytest`；`github.com/gongplus/chip2lib`；参赛话题 `#嘉立创EDA AI生态热身赛` |

## 核验说明

- 画面内所有终端文本、DRC/网表结果、规则卡、`verify` 输出均来自仓库当前 v1.0 代码与本机 `lceda-pro 4.1.128` 无头实测采集（原始输出留存于开发过程，未使用合成假日志）。
- 手册表格画面来自 `datasheets/esp32-c3.pdf` 第 15 页真实渲染；EDA 画面来自 lceda-pro 4.1.128 打开 `cases/esp32-c3-flash/` 的真实截图。
- 旁白音频由百炼控制台 `qwen-audio-3.1-tts-flash` 模型、音色「闻怀之」合成；字幕按段落边界与静音间隙对齐后烧录。
- 复现方法见仓库根目录 `README.md` 与 `bench/report.md`。

## 发布文案

**标题**：从 100 页 PDF 到零错误嘉立创 EDA 器件库 —— Chip2Lib 芯库

**简介**：

> Chip2Lib 芯库 —— 面向嘉立创 EDA 专业版的自动建库与约束提取工具。表格确定性抽取 + IPC-7351B 封装 + 零错自检 + 39 类语义变异测试 + 规则卡 + lceda-pro 无头验收，全部结果一键复现。
>
> 12 颗真芯片 · 3 个可运行工程 · 39 类变异 429/429 检出 · 规则卡 72/72 · 6 家模型兼容
>
> 开源仓库：https://github.com/gongplus/chip2lib
>
> #嘉立创EDA AI生态热身赛 #嘉立创EDA #硬件开发 #开源项目