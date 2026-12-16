# ESP32-C3 约束规则卡

封装：QFN-32-EP(5x5)　规则数：15

| 编号 | 类别 | 级别 | 相关引脚 | 规则 | 出处 |
|---|---|---|---|---|---|
| DECOUPLE-VDD3P3 | decoupling | must | 2, 3 | VDD3P3（引脚 2, 3）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。 | p15 「VDD3P3」 |
| DECOUPLE-VDD3P3_RTC | decoupling | must | 11 | VDD3P3_RTC（引脚 11）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。 | p15 「VDD3P3_RTC」 |
| DECOUPLE-VDD3P3_CPU | decoupling | must | 17 | VDD3P3_CPU（引脚 17）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。 | p15 「VDD3P3_CPU」 |
| DECOUPLE-VDD_SPI | decoupling | must | 18 | VDD_SPI（引脚 18）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。 | p15 「VDD3P3_CPU IO MUX」 |
| DECOUPLE-VDDA | decoupling | must | 31, 32 | VDDA（引脚 31, 32）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。 | p16 「VDDA」 |
| GND-PLANE | ground | must | 33 | 地引脚（33:GND）就近多过孔连接到完整地平面；避免地回路绕行，AGND/DGND 单点汇接。 | p16 「GND」 |
| THERMAL-EP | thermal | must | 33 | 底部散热焊盘（GND, 引脚 33）必须焊接到 GND 铜皮：布置 3×3~4×4 过孔阵列（Ø0.3mm 孔 / 0.6mm 间距，盖油或塞孔）直达地平面；钢网开窗分格内缩（Chip2Lib 已按 -0.10mm 内缩并圆角）。 | p16 「GND」 |
| CRYSTAL-XTAL_32K | crystal | must | 4, 5 | 低速晶振引脚 XTAL_32K_P/XTAL_32K_N（引脚 4, 5）：外接 32.768kHz 晶振时，负载电容按 C=2×(CL−C_stray) 计算（典型 2×12pF~2×22pF），走线短且包地；不用可配置为普通 IO。 | p15 「VDD3P3_RTC IO MUX Analog」 |
| CRYSTAL-XTAL | crystal | must | 29, 30 | 主晶振引脚 XTAL_N/XTAL_P（引脚 29, 30）：按数据手册推荐频率选型晶振并配负载电容 （C=2×(CL−C_stray)）；晶振紧贴芯片放置，走线短且两侧包地，下方禁止走其他信号，串联电阻仅按手册要求预留。 | p16 「XTAL_N」 |
| ENABLE-CHIP_EN | reset | must | 7 | CHIP_EN（引脚 7）使能脚：10kΩ 上拉至 VDD 并对地加 1µF（上电复位延时）；预留复位按键与下载模式控制。 | p15 「CHIP_EN」 |
| POWER-RANGE | power | must | — | 供电范围：3.0V ~ 3.6V（标称 3.3V）；上电顺序/去耦按上文；严禁超出范围。 |  |
| STRAP-ESP32C3 | strap | must | GPIO2, GPIO8, GPIO9 | Strapping 引脚 GPIO2 / GPIO8 / GPIO9 在上电复位期间的电平决定启动模式（GPIO9=1 进入下载模式）与 ROM 打印；禁止接强上拉/下拉负载或大电容，必要时按目标模式加 10kΩ 上下拉并在原理图标注。 | p24 「2.6 Strapping Pins」 |
| XTAL-ESP32C3 | crystal | must | XTAL_P, XTAL_N | XTAL_P(30) / XTAL_N(29)：外接 40MHz 晶振（±10ppm）+ 负载电容；晶振紧贴芯片，走线短、包地、下方净空；XTAL_32K_P/N(4/5) 可选接 32.768kHz 晶振用于 RTC。 | p12 「XTAL_P | XTAL_N」 |
| DIFF-USB-ESP32C3 | differential | must | GPIO18, GPIO19 | GPIO18(25)=USB_D−、GPIO19(26)=USB_D+（USB Serial/JTAG 控制器）：按 USB 差分对 90Ω 等长布线，GPIO19 内部带 USB_PU 上拉；可串 0Ω 或 22Ω 并靠近连接器放 ESD（USBLC6-2SC6）。 | p19 「USB_D- USB_D+ USB signal is a differential s」 |
| POWER-USB-ESP32C3 | power | should | VDD_SPI | VDD_SPI 为内部 Flash 供电输出，需 0.1µF+1µF 去耦；VDD3P3/VDD3P3_RTC/VDD3P3_CPU/VDDA 每个电源域均需就近去耦（见各 DECOUPLE 规则）。 |  |
