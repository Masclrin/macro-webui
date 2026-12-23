# 第三方组件与许可声明

本项目以 GPL-3.0 发布，并包含或依赖以下第三方组件。各组件的版权归其原作者所有，遵循各自的许可证。

| 组件 | 用途 | 许可证 | 项目地址 |
| --- | --- | --- | --- |
| Interception | 内核级键盘鼠标输入驱动（`Interception/` 目录，含 dll 与安装器） | **LGPL-3.0（仅限非商业用途）**；商业用途需向作者购买商业授权 | <https://github.com/oblitum/Interception> |
| pywebview | 桌面 WebView 窗口 | BSD-3-Clause | <https://github.com/r0x0r/pywebview> |
| pynput | 全局键鼠监听 | LGPL-3.0 | <https://github.com/moses-palmer/pynput> |
| psutil | 进程与系统信息 | BSD-3-Clause | <https://github.com/giampaolo/psutil> |
| mss | 屏幕截图 | MIT | <https://github.com/BoboTiG/python-mss> |
| RapidOCR (rapidocr_onnxruntime) | OCR 文字识别 | Apache-2.0 | <https://github.com/RapidAI/RapidOCR> |
| ONNX Runtime | 推理运行时（RapidOCR 依赖） | MIT | <https://github.com/microsoft/onnxruntime> |
| OpenCV | 图像处理与模板匹配 | Apache-2.0 | <https://github.com/opencv/opencv-python> |
| NumPy | 数值计算 | BSD-3-Clause | <https://github.com/numpy/numpy> |
| Pillow | 图像读写 | MIT-CMU | <https://github.com/python-pillow/Pillow> |
| Python | 运行环境 | PSF License | <https://www.python.org> |
| Microsoft Edge WebView2 Runtime | 程序界面渲染（系统组件，不随本仓库分发） | Microsoft 软件许可条款 | <https://developer.microsoft.com/microsoft-edge/webview2/> |

## 关于 Interception

`Interception/` 目录中的驱动与库文件来自 oblitum/Interception，其非商业用途采用 LGPL-3.0 授权（许可证原文见
`Interception/licenses/non-commercial-usage/LGPL 3.0.txt`），商业用途需另行获取商业授权（说明见
`Interception/licenses/commercial-usage/`）。

- 本项目仅以动态链接方式调用 `interception.dll`，未修改其源码
- 如需商业使用，请自行联系 Interception 原作者获取商业授权
- Interception 的源码可从其官方仓库获取

## 关于 PyInstaller 打包产物

Releases 中的可执行版由 PyInstaller 打包，内含上述 Python 依赖。如需再分发，请同样保留本声明与各组件许可证。
