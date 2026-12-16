# W25Q64JVZPIQ 约束规则卡

封装：WSON-8-EP(6x5)　规则数：8

| 编号 | 类别 | 级别 | 相关引脚 | 规则 | 出处 |
|---|---|---|---|---|---|
| DECOUPLE-VCC | decoupling | must | 8 | VCC（引脚 8）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。 | p6 「Supply」 |
| GND-PLANE | ground | must | 4 | 地引脚（4:GND）就近多过孔连接到完整地平面；避免地回路绕行，AGND/DGND 单点汇接。 | p6 「GND」 |
| THERMAL-EP | thermal | must | 9 | 底部散热焊盘（EP, 引脚 9）必须焊接到 GND 铜皮：布置 3×3~4×4 过孔阵列（Ø0.3mm 孔 / 0.6mm 间距，盖油或塞孔）直达地平面；钢网开窗分格内缩（Chip2Lib 已按 -0.10mm 内缩并圆角）。 | p68 「Exposed pad is not connected to any internal」 |
| POWER-RANGE | power | must | — | 供电范围：2.7V ~ 3.6V（标称 3.3V）；上电顺序/去耦按上文；严禁超出范围。 |  |
| ABS-MAX | power | must | — | 绝对最大额定值（超出可能永久损坏）：VCC: -0.6 to 4.6 V |  |
| PULLUP-CS-W25Q64Z | pull | must | /CS | /CS(1) 经 10kΩ 上拉至 VCC：防止 MCU 复位/上电期间高阻态误触发 Flash 读写；/CS 走线远离时钟。 | p6 「Chip Select Input」 |
| PULLUP-IO23-W25Q64Z | pull | should | /WP (IO2), /HOLD or/RESET (IO3) | /WP(IO2) 与 /HOLD(IO3) 在单线/双线 SPI 模式下未使用时上拉至 VCC（10kΩ），不得悬空；使用 Quad SPI 时由主机驱动。 |  |
| SPI-ROUTE-W25Q64Z | layout | should | CLK, DI (IO0), DO (IO1) | SPI 走线：CLK 串联 33Ω 阻尼电阻（预留焊盘）、CLK 与 DO/DI 拉开 3W 以上并包地；WSON 封装 EP 下禁止打裸露过孔（数据手册 Note）。 | p68 「Avoid placement of exposed PCB vias under th」 |
