# STM32F103VET6 约束规则卡

封装：LQFP-100　规则数：12

| 编号 | 类别 | 级别 | 相关引脚 | 规则 | 出处 |
|---|---|---|---|---|---|
| DECOUPLE-VBAT | decoupling | must | 6 | VBAT（引脚 6）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。 | p31 「VBAT」 |
| DECOUPLE-VDD | decoupling | must | 11, 28, 50, 75, 100 | VDD_5（引脚 11, 28, 50, 75, 100）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。 | p31 「VDD_5」 |
| DECOUPLE-VREF- | decoupling | must | 20 | VREF-（引脚 20）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。 | p32 「VREF」 |
| DECOUPLE-VREF+ | decoupling | must | 21 | VREF+（引脚 21）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。 | p32 「VREF+」 |
| DECOUPLE-VDDA | decoupling | must | 22 | VDDA（引脚 22）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。 | p32 「VDDA --WKUP/USART2_CTS(9)」 |
| GND-PLANE | ground | must | 10, 19, 27, 49, 74, 99 | 地引脚（10:VSS_5, 19:VSSA, 27:VSS_4, 49:VSS_1, 74:VSS_2, 99:VSS_3）就近多过孔连接到完整地平面；避免地回路绕行，AGND/DGND 单点汇接。 | p31 「VSS_5」 |
| CRYSTAL-OSC | crystal | must | 12, 13 | 主晶振引脚 OSC_IN/OSC_OUT（引脚 12, 13）：按数据手册推荐频率选型晶振并配负载电容 （C=2×(CL−C_stray)）；晶振紧贴芯片放置，走线短且两侧包地，下方禁止走其他信号，串联电阻仅按手册要求预留。 | p31 「OSC_IN」 |
| RESET-NRST | pull | must | 14 | NRST（引脚 14）：10kΩ 上拉至对应电源 + 100nF 对地（RC 复位延时）；走线远离干扰源，可预留 RC/按键。 | p31 「NRST」 |
| BOOT-BOOT0 | strap | must | 94 | BOOT0（引脚 94）启动配置脚：10kΩ 下拉至 GND（默认从主 Flash 启动）；预留跳线/按键拉高供 ISP 下载，复位期间电平必须稳定。 | p36 「BOOT0」 |
| DIFF-USB | differential | must | 71, 70 | USB 差分对 PA12(71)↔PA11(70)：按 90Ω 差分阻抗紧耦合等长走线（长度差 <0.15mm），参考地平面完整；ESD 保护器件靠近连接器放置（如 USBLC6-2SC6）；需要串阻时用 0~22Ω，手册注明直连时不得串联。 | p35 「USART1_RTS/USBDP/FT PA12 -CAN_TX(9)/TIM1_ETR」 |
| DEBUG-SWD | layout | should | 72, 76, 77, 89 | 调试口（PA13, PA14, PA15, PB3）引出到测试点/排针，走线短；SWDIO 预留 10kΩ 上拉，SWCLK 预留 10kΩ 下拉（或按调试器要求）。 | p35 「FT JTMS-SWDIO -PA13」 |
| POWER-RANGE | power | must | — | 供电范围：2.0V ~ 3.6V（标称 3.3V）；上电顺序/去耦按上文；严禁超出范围。 |  |
