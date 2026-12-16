"""Chip2Lib — 从芯片数据手册 PDF 到零错误嘉立创 EDA 专业版器件库。

公开 API 见各子模块：
  chip2lib.eprj3      — EasyEDA Pro eprj3 文档/工程写入器
  chip2lib.lceda      — lceda-pro CLI 桥接（无头打开 / invoke / 校验）
  chip2lib.model      — 芯片卡数据模型（chip.yaml）
  chip2lib.extract    — PDF 版面感知抽取（引脚 / 封装尺寸 / 约束规则）
  chip2lib.ipc7351    — IPC-7351B 焊盘计算
  chip2lib.symbol     — 原理图符号生成（功能分组 / 多 Part / 电气类型）
  chip2lib.footprint  — PCB 封装生成（焊盘 / 丝印 / 装配 / 1 脚标记 / 热焊盘钢网）
  chip2lib.check      — 零错误自检 + 39 类变异注入
  chip2lib.rules      — 约束规则卡抽取与写回
  chip2lib.builder    — 端到端流水线与 .eprj3 写回
  chip2lib.cases      — 3 个可运行案例工程定义
  chip2lib.verify     — lceda-pro 无头实测与网表/PCB 焊盘网络比对
  chip2lib.official   — 与官方参考工程内嵌符号/封装逐项对拍
  chip2lib.bench      — A1–A9 验收基准
"""

__version__ = "1.0.0"