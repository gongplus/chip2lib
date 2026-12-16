# STM32F103RCT6 约束规则卡

封装：LQFP-64　规则数：14

| 编号 | 类别 | 级别 | 相关引脚 | 规则 | 出处 |
|---|---|---|---|---|---|
| DECOUPLE-VBAT | decoupling | must | 1 | VBAT（引脚 1）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。 | p31 「VBAT」 |
| DECOUPLE-VDDA | decoupling | must | 13 | VDDA（引脚 13）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。 | p32 「VDDA --WKUP/USART2_CTS(9)」 |
| DECOUPLE-VDD | decoupling | must | 19, 32, 48, 64 | VDD_4（引脚 19, 32, 48, 64）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。 | p32 「VDD_4」 |
| GND-PLANE | ground | must | 12, 18, 31, 47, 63 | 地引脚（12:VSSA, 18:VSS_4, 31:VSS_1, 47:VSS_2, 63:VSS_3）就近多过孔连接到完整地平面；避免地回路绕行，AGND/DGND 单点汇接。 | p32 「VSSA」 |
| CRYSTAL-OSC | crystal | must | 5, 6 | 主晶振引脚 OSC_IN/OSC_OUT（引脚 5, 6）：按数据手册推荐频率选型晶振并配负载电容 （C=2×(CL−C_stray)）；晶振紧贴芯片放置，走线短且两侧包地，下方禁止走其他信号，串联电阻仅按手册要求预留。 | p31 「OSC_IN」 |
| RESET-NRST | pull | must | 7 | NRST（引脚 7）：10kΩ 上拉至对应电源 + 100nF 对地（RC 复位延时）；走线远离干扰源，可预留 RC/按键。 | p31 「NRST」 |
| BOOT-BOOT0 | strap | must | 60 | BOOT0（引脚 60）启动配置脚：10kΩ 下拉至 GND（默认从主 Flash 启动）；预留跳线/按键拉高供 ISP 下载，复位期间电平必须稳定。 | p36 「BOOT0」 |
| DIFF-USB | differential | must | 45, 44 | USB 差分对 PA12(45)↔PA11(44)：按 90Ω 差分阻抗紧耦合等长走线（长度差 <0.15mm），参考地平面完整；ESD 保护器件靠近连接器放置（如 USBLC6-2SC6）；需要串阻时用 0~22Ω，手册注明直连时不得串联。 | p35 「USART1_RTS/USBDP/FT PA12 -CAN_TX(9)/TIM1_ETR」 |
| DEBUG-SWD | layout | should | 46, 49, 50, 55 | 调试口（PA13, PA14, PA15, PB3）引出到测试点/排针，走线短；SWDIO 预留 10kΩ 上拉，SWCLK 预留 10kΩ 下拉（或按调试器要求）。 | p35 「FT JTMS-SWDIO -PA13」 |
| POWER-RANGE | power | must | — | 供电范围：2.0V ~ 3.6V（标称 3.3V）；上电顺序/去耦按上文；严禁超出范围。 |  |
| XTAL-MAIN-STM32 | crystal | must | OSC_IN, OSC_OUT | OSC_IN(5)/OSC_OUT(6)：4–16MHz 主晶振（典型 8MHz）+ 2 个负载电容；PC14/PC15 可接 32.768kHz RTC 晶振；晶振紧贴芯片、包地。 | p1 「4-to-16 MHz crystal oscillator」 |
| BOOT-STM32 | strap | must | BOOT0, PB2 | BOOT0(60) 经 10kΩ 下拉至 GND 从主 Flash 启动；PB2/BOOT1 与 BOOT0 组合配置启动模式，默认保持低电平；预留 BOOT0 拉高跳线/按键供串口 ISP 下载。 | p32 「PB2/BOOT1」 |
| VBAT-STM32 | power | must | VBAT | VBAT(1)：无后备电池时直接接 VDD（并加 100nF 去耦），不可悬空；接纽扣电池时加二极管/切换电路。 |  |
| DEBUG-STM32 | layout | should | PA13, PA14 | PA13(SWDIO)/PA14(SWCLK) 引出 SWD 调试口（排针或测试点），走线短且远离开关电源；复位可在调试口预留。 |  |
