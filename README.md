# MacroDriver WebUI（宏驱动控制台）

<div align="center">

![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-green.svg)
![Version](https://img.shields.io/badge/Version-3.3.0-orange.svg)
![License](https://img.shields.io/badge/License-GPL--3.0-red.svg)

</div>

---

## 这是什么

**MacroDriver WebUI（宏驱动控制台）** 是一个本地运行的键盘鼠标自动化工作台：既能把一串按键/鼠标动作做成**高精度宏**，也能用**拖拽节点**的方式搭建带检测与分支的自动化流程。

- 面向游戏连招、重复操作等需要**毫秒级精度**的场景
- 全程可视化管理：编辑、录制、转换、执行、调试都在同一个窗口里完成
- 纯本地运行，不联网、不上传任何数据

> 📺 **视频教程**（获取方式 / 使用说明 / 特色功能演示）：<https://space.bilibili.com/391281988>
> 作者 B 站 UID：391281988，发布视频中的宏均可在本软件与宏仓库中找到对应版本。

---

## 实际效果

以下为作者使用本软件打出的部分游戏成绩（B 站主页有完整视频）：

| 内容 | 说明 |
| --- | --- |
| 【6.5危战】2火0希0少 蒸火 103s n6月守宫 | 以本软件执行的火系循环宏 |
| 2026-04-19 起发布的视频 | 后续部分视频含宏操作，对应宏文件见宏仓库 |

宏文件分为两部分：
- 本仓库 [examples/macros](examples/macros) 仅保留少量示例宏
- 其余宏统一整理在 **[alice9716/GIMacros](https://github.com/alice9716/GIMacros/tree/main)**

---

## 核心特色

### 1. 高度自定义的可视化宏编辑器
- **逐行动作编辑**：新增 / 复制 / 粘贴 / 多选 / 拖动排序，支持内联编辑与 `Ctrl+Z` 撤销
- **动作包 `pack` 与循环 `loop`**：把常用片段打包复用，支持嵌套与 `import` 引用
- **宏文件夹管理**：拖拽移动、双击改名，自动扫描并修正 `import` 引用
- **测试点与行标记**：在任意动作行做标记、设测试点，只跑片段也能定位问题
- **6 套主题**：深海青 / 午夜紫 / 墨绿 / 极简灰蓝 / 亮色 / 暖纸，下拉即预览

### 2. 可视化自动化节点编辑器
- 拖拽式画布：节点 + 流程连线（蓝色实线）+ 数据连线（绿色虚线）
- 并发模型：`Fork / Join / Race`、`goto` 跳转、重试与变量数据流
- 检测节点：图像匹配、颜色检测、OCR 文字识别
- 插件系统：`plugins/` 下可扩展自定义节点（防跳秒、邮件、通知、录屏、截图等内置插件）

### 3. 多格式宏转换
- 支持本项目宏格式与 **Razer / Logitech / AHK / XMouse** 等常见格式互转
- 支持 WebUI 宏 / 通用 JSON / C 数组导入，帧延迟格式导出
- 转换页可在界面内直接粘贴、预览、批量导出

### 4. 高精度执行引擎
- 双输入驱动：`SendInput`（兼容性好）与 `Interception`（内核级注入，精度高）
- 原生 standby 引擎（C 扩展）绕过 Python，微秒级时序
- 延迟补偿（PI 控制器 + 前馈）、点击按下-抬起间隔可配
- 实时控制台输出、多热键启停、参数中心化配置

### 5. 录制与轨迹化简
- 3D 轨迹录制（按键 + 鼠标移动同步）
- Ramer-Douglas-Peucker 算法压缩冗余轨迹点

---

## 获取方式

### 方式 A：直接下载可执行版（推荐新手）

1. 打开本仓库的 [Releases](../../releases) 页面
2. 下载最新版 `MacroDriver-WebUI-v3.3.0-win64.zip` 并**完整解压**到任意目录（不要只解压 exe）
3. 右键 `安装驱动_管理员运行.bat` → **以管理员身份运行**（安装 Interception 输入驱动，仅首次需要）
4. 双击 `宏驱动控制台.exe` 启动软件

> 首次运行如遇杀毒软件误报，请将程序目录加入白名单。
> 安装驱动后若键鼠异常，运行 `键盘急救修复.bat`（或 `bin/键盘急救修复.py`），或重启电脑。

### 方式 B：从源码运行

环境要求：Windows 10/11 (64-bit)、Python 3.10+（建议 3.12 ~ 3.13）、管理员权限

```bash
git clone https://github.com/Masclrin/macro-webui.git
cd macro-webui
pip install -r bin/requirements.txt
# 安装 Interception 驱动（管理员权限）
# 右键 bin\安装驱动_管理员运行_l.bat → 以管理员身份运行
python webui_app.py
```

也可以直接双击 `start.bat`，脚本会自动检测 Python 环境并给出首次运行引导。

### 方式 C：获取宏

- 示例宏：本仓库 [examples/macros](examples/macros)
- 完整宏库：[https://github.com/alice9716/GIMacros](https://github.com/alice9716/GIMacros/tree/main)

---

## 快速上手

1. 双击打开软件，左侧「宏文件夹」会列出 `宏/` 下的所有宏
2. 双击某个宏 → 在右侧动作表里直接改按键、延时；点「▶ 运行」即可执行
3. 想搭流程：切到「自动化编辑」页 → 从左侧拖节点到画布 → 连线 → 点运行
4. 想把其他软件的宏搬进来：切到「格式转换」页 → 粘贴内容 → 一键转换
5. 详细说明见 [docs/说明/使用说明书.md](docs/说明/使用说明书.md) 与 [docs/说明/宏格式说明.md](docs/说明/宏格式说明.md)

常用热键：`F1` 运行自动化 · `F7` 暂停自动化 · `F2` 停止 · `F8` 全局暂停/恢复 · `F10` 全屏

---

## 项目结构

```text
macro-webui/
├── webui/                 # 前端（原生 JS/HTML/CSS，无构建步骤）
│   ├── index.html         # 主窗口：宏编辑 / 录制 / 参数 / 转换
│   ├── automation_editor.html  # 自动化节点编辑器
│   └── modules/           # 宏编辑器、节点编辑器、格式转换器模块
├── bridge/                # 后端 API 桥接层（多个 Mixin）
├── automation/            # 自动化执行引擎（编译/派发/并发/检测/节点）
├── macro_engine/          # 宏执行内核（编译与展开）
├── macro_io/              # 宏文件读写、宏树、import 引用
├── engine/                # 输入驱动（SendInput / Interception / standby C 扩展）
├── recorder/              # 录制与轨迹化简
├── plugins/               # 插件目录（内置 5 个插件）
├── core/                  # 路径、配置、插件管理等公共服务
├── macro_converter.py     # 多格式宏转换器
├── 宏执行框架3.2.py       # 旧版宏执行框架（兼容旧宏）
├── lite/                  # 精简版（仅宏执行，体积更小）
├── Interception/          # Interception 驱动与许可证
├── docs/                  # 文档（使用说明 / 格式说明 / 设计文档 / 修复记录）
├── examples/              # 示例宏
└── bin/                   # 安装、启动、诊断、急救批处理脚本
```

---

## 贡献者

感谢每一位参与项目的同学：

| 贡献者 | B 站 | 贡献 |
| --- | --- | --- |
| [@Masclrin](https://github.com/Masclrin) | Lin-Eric | 项目创建者 & 核心开发者 |
| [@moudai202](https://github.com/moudai202) | 某呆_ | 提供 RTSS 宏方案及软件优化，宏格式转换页 |
| [@alice9716](https://github.com/alice9716) | eva935 | 宏格式与执行基础；维护宏仓库 [GIMacros](https://github.com/alice9716/GIMacros) |

欢迎提交 Issue 与 Pull Request，详见 [CONTRIBUTING.md](CONTRIBUTING.md)。

---

## 免责声明

- 本项目仅供**学习、研究与个人交流**使用，请勿用于任何违反法律法规或游戏用户协议的场景。
- 使用第三方输入注入工具存在**账号封禁风险**，一切后果由使用者自行承担。
- 软件按「现状」提供，不附带任何明示或暗示的担保；因使用本软件造成的任何直接或间接损失，作者与贡献者不承担责任。

---

## 许可证

本项目基于 **[GNU General Public License v3.0](LICENSE)** 开源。
Interception 驱动为第三方组件（非商业用途 LGPL-3.0），商业使用需另行获取其商业授权；
其余第三方依赖的许可信息见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
