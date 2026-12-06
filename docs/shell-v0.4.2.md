# V0.4.2 平背后盖与独立圆尾

12 月 6 日装壳复测的样机使用 V0.4.1 三侧键主体与 V0.4.2 平背后盖。复打整机时，从基础包取主体、PCB 支架、USB-C 底盖和三根侧键推杆，再从补打包取平背后盖和圆尾。已有 V0.4.1 主体的用户只需下载补打包。[V0.4.1 基础包](https://github.com/yelingqing1/xiaodou_companion/releases/tag/v0.4.1) · [V0.4.2 两件补打包](https://github.com/yelingqing1/xiaodou_companion/releases/tag/v0.4.2)

| 补打件 | 3MF 工程 | 放置方式 | 墙数 / 填充 | 估算耗材 | 估算时间 |
| --- | --- | --- | --- | ---: | ---: |
| 平背后盖 | `3MF/cover-V0.4.2.3mf` | 平背贴床 | 12 道 / 100% 同心 | 39.30 g | 1 小时 32 分 41 秒 |
| 独立圆尾 | `3MF/round-tail.3mf` | 贴合面朝下 | 4 道 / 15% 网格 | 6.18 g | 14 分 51 秒 |

以上为 Bambu Lab P1S、0.4 mm 喷嘴、通用 PLA、0.20 mm 层高的两盘切片估算，两盘均不加外沿。其他机型可使用包内的同名 STL 重新切片。

![平背后盖的外观预览](images/v042-cover-preview.png)

先检查扬声器软垫、固定带和线束，再合盖，核对定位、螺丝啮合及格栅净空。参照下图试摆圆尾，确认尾部避开格栅和下方通风槽后再粘接。图中为数字模型，现用样机的圆尾粘接情况待确认。[三侧键与整壳装配说明](../hardware/shell-v0.4.1/README.md)

![独立圆尾在后盖上的安装位置示意](images/v042-mounted-tail.png)

后盖六项碰撞抽样均为零，六条格栅中心线畅通。圆尾模型贴合面积约 572.63 mm²。装壳报告记录了近场拾音、扬声器出音、推杆行程和四轮语音对话。后盖实装缝隙、紧固情况及圆尾粘接仍待补记。[后盖适配抽样](../hardware/shell-v0.4.1/checks/v042-cover-fit-check.json) · [圆尾几何记录](../hardware/shell-v0.4.1/checks/v042-tail-geometry.json) · [装壳复测报告](acceptance-2026-11-28.md)

下载文件 `xiaodou-V0.4.2-back-cover-round-tail-print.zip` 共 27,032,775 字节，含 2 份 3MF、2 份 STL 和 2 张预览图。SHA-256 为 `1cfea5ceeccb2bc34b809e6d5fb9e6a0e9a56467e2def2182cabe1d99f61231c`。
