# USBLC6-2SC6 约束规则卡

封装：SOT-23-6　规则数：5

| 编号 | 类别 | 级别 | 相关引脚 | 规则 | 出处 |
|---|---|---|---|---|---|
| DECOUPLE-VBUS | decoupling | must | 5 | VBUS（引脚 5）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。 | p1 「Figure 1. Functional diagram (top view): 5 V」 |
| GND-PLANE | ground | must | 2 | 地引脚（2:GND）就近多过孔连接到完整地平面；避免地回路绕行，AGND/DGND 单点汇接。 | p1 「Figure 1. Functional diagram (top view): 2 G」 |
| POWER-RANGE | power | must | — | 供电范围：?V ~ 5.25V（标称 5.0V）；上电顺序/去耦按上文；严禁超出范围。 |  |
| ABS-MAX | power | must | — | 绝对最大额定值（超出可能永久损坏）：VPP: IEC 61000-4-2 ±15 kV (air/contact)；Tj: -40 to 125 °C |  |
| LAYOUT-USBLC6 | layout | must | I/O1, I/O2, VBUS | 直通式 ESD 布局：I/O1(1↔6)、I/O2(3↔4) 走线先经 USBLC6 再到后级器件（不绕支路）；VBUS(5) 就近 100nF 去耦；GND(2) 就近下地。 | p1 「Figure 1. Functional diagram (top view)」 |
