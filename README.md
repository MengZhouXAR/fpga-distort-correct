# FPGA 实时畸变与视角矫正系统

2026 年全国大学生嵌入式芯片与系统设计竞赛 · FPGA 创新设计赛道 · 紫光同创

系统接收 1920 × 1080 HDMI 视频，用同一次逆向映射完成镜头畸变矫正与旋转或水平透视变换。四路渲染单元共用标定网格，通过 DDR3 帧缓存和双线性插值生成输出。Windows 上位机负责发送参数、采集画面和测量棋盘格几何误差。

**[下载比赛演示视频](https://github.com/MengZhouXAR/fpga-distort-correct/releases/download/competition-demo-2026/fpga-demo-v9.mp4)**　·　[视频发布页与 SHA-256](https://github.com/MengZhouXAR/fpga-distort-correct/releases/tag/competition-demo-2026)

视频 9 原片，1920 × 1080，60 fps，约 3 分钟，MP4 格式（260.1 MiB）。

[设计报告与公式](docs/design-report.md) · [串口协议](software/pc_evaluator/FPGA串口控制说明.md) · [历史构建记录](docs/build-record.json) · [实机结果图](docs/images/results.png)

![硬件链路与上位机分工](docs/images/architecture.png)

| 矫正前 | 矫正后 |
| --- | --- |
| ![矫正前的棋盘格](docs/images/before.png) | ![矫正后的棋盘格](docs/images/after.png) |

## 仓库内容

| 目录 | 用途 |
| --- | --- |
| [hardware/DistortCorrect](hardware/DistortCorrect) | PDS 工程、FDC 约束、HDMI、RTL、四组标定 ROM 与三份 IP 配置 |
| [verification](hardware/DistortCorrect/verification) | SystemVerilog 测试平台、仿真脚本与测试向量 |
| [software/pc_evaluator](software/pc_evaluator) | 图像采集、几何测量、云台与 FPGA 串口控制、MTF/SFR 接口、单元测试 |
| [docs](docs) | 1.8 版设计报告的 Markdown 副本、系统照片、原理图与历史结果 |

## 先运行上位机样例

在仓库根目录打开 PowerShell。以下 CPU 依赖对应本次测试环境，使用 Windows x64 和 Python 3.12.2，需带 Tkinter。

```powershell
cd software/pc_evaluator
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-cpu-tested.txt
.\.venv\Scripts\python.exe -m unittest test_metrics test_pose_metrics test_fpga_rotation.ProtocolTests test_fpga_rotation.GeometryProtocolTests test_fpga_rotation.SerialDeviceTests
.\.venv\Scripts\python.exe cpu_main.py --demo
```

上面 25 项测试使用模拟或回环串口，可在无开发板时运行。演示界面使用内置棋盘格并尝试自动连接设备。单独体验界面时可先断开采集卡和控制串口。进入实际采集界面时去掉 `--demo`。

- 常规上位机旋转输入为 ±135°，水平透视为 ±30°。硬件支持整周旋转。在仓库根目录执行 `python hardware/DistortCorrect/tools/rotation360.py 30` 可打印 +30° 的串口数据包，省略串口参数时不会发送。
- GPU 路径使用独立环境与 `requirements-gpu.txt`。保留的原始 `requirements.txt` 来自另一组依赖，复现上述测试请使用 `requirements-cpu-tested.txt`。
- SFR 测量需要另行安装 MTF Mapper。可将对应安装程序放在 `software/pc_evaluator/tools/downloads/mtfmapper-0.7.40-win64.exe`，再使用同目录树中的 `setup_sfr.ps1`。仓库没有捆绑第三方安装程序。
- `CPU使用说明.txt` 与 `预览示例.cmd` 供打包后的 Windows 版本使用。打包脚本还需要 PyInstaller、上述安装程序和指向构建环境 Python 的 `FPGA_BUILD_PYTHON`。

## 硬件工程与 IP

原工程使用 Pango Design Suite 2022.2-SP6.1，目标器件为 Logos2 PG2L100H，封装 FBG676，速度等级 −6。顶层模块是 `HDMI_IN_DDR3_HDMI_OUT_top`，由 `HDMI_rotate_board_test.v` 引入。

从仓库根目录进入工程并检查输入。

```powershell
cd hardware/DistortCorrect
python check_project.py
```

公开整理版只带 `pll`、`cfg_pll`、`ddr3_test` 的 IDF 配置。初次检查会提示缺少 76 个 PDS 引用的生成文件。构建前需在本机补齐 IP，可选择以下任一方法。

1. 有原工程时，把环境变量 `DISTORT_ORIGINAL` 指向原 DistortCorrect 目录，执行 `python check_project.py --from-project "$env:DISTORT_ORIGINAL" --restore`。脚本校验原版 85 个 IP 相关文件（含仿真辅助文件），仅补充缺失项，遇到内容冲突会退出。生成文件由 Git 忽略。
2. 有匹配的 PDS 与 IP 环境时，使用 `ipcore` 中的三份 IDF 重新生成相应模块，并在工程中核对文件列表与器件设置。

打开 `HDMI_IN_DDR3_HDMI_OUT.pds`，核对板卡和引脚约束后从编译开始重新构建。映射器中的四个 ROM 路径已改为相对工程根目录，工作目录需设在 DistortCorrect。生成文件、旧版位流、综合缓存和本地工具环境均未收录。

## RTL 回归与性能边界

在 DistortCorrect 目录下，将 `MODELSIM_BIN` 设为包含 `vlib.exe`、`vlog.exe` 和 `vsim.exe` 的本地目录。可依次运行以下脚本。

```powershell
.\verification\run_renderer_origin.ps1
.\verification\run_dark_preservation.ps1
.\verification\run_lowlight_pipeline.ps1
.\verification\run_fps.ps1
```

原工程的 1080p 仿真记录中，正常矫正为 60.000 FPS，旋转 45° 为 54.546 FPS。两组各检查 12 帧。显示扫描频率、内容更新率和实机端到端延迟应分开解读。

原布局布线结果为 25,293 LUT、25,207 FF、113 DRM 和 93 APM。已声明约束下的建立与保持时间最差裕量分别为 +0.669 ns 和 +0.100 ns，外部 HDMI I/O 延迟约束仍不完整。构建摘要中的哈希指向原工程产物。整理版完成了源文件核对和上位机测试，尚未重新执行 ModelSim、PDS 综合布局布线或板上验证。

## 资料范围

本仓库保留主版本。比赛演示原片存放在本仓库的 Releases 中。Windows 成品、历史工程和原始报告另行归档。第三方工具和厂商 IP 由使用者按各自许可取得。
