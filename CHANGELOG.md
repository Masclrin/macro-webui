# 更新日志

所有项目更新都会记录在此文件中。格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 规范。

---

## [未发布]

### 修复（宏编辑器 · 改名链路 · 2026-12-13）

四个用户报的现象，根因是同一条改名链路上有三套实现、且单击与双击在抢同一件事：

- **双击改名会顺手把宏打开**（表现为"高亮与选择的对象不同、也不管上方小窗名称与焦点"）。
  原来单击立刻 `onSelect` → 打开标签 → 整树重渲染，双击改名的第一下就把宏打开了，
  改名框随即被重渲染冲掉；即使命中，界面也停在"改名的是 A、焦点/标签在 B"。
  改为文件管理器惯例：**单击先选中，260ms 后才打开；双击取消这次打开直接改名**。
  另给树行悬停提示标出「正在编辑 / 已选中」，两种高亮不再被误读成错位。
- **标签双击改名没有引用扫描与提示**。原来只有树内双击走 `renameTreeRow`，标签与
  工具条按钮直接调 `rename_macro` —— 引用断了也不提示，且都不进撤销栈。
  现在三个入口共用 `rename-ops.renameMacroPath`：扫引用 → 列清单 → 「改名并修正 /
  仅改名 / 取消」→ 修正 → 标签/小窗标题/树选中全部跟随。
- **改名输入框里框选文字会变成拖动整行**，松手把完整路径塞回输入框。原因：行与标签
  都是 `draggable=true`，输入框里的文字拖选被浏览器当成拖动该元素。改名期间关闭
  `draggable` 并拦截 `dragstart`，恢复交给收尾。
- **各种方式的改名都不能撤销**。撤销栈从"只管复制/剪切粘贴"扩到 `rename`：
  改名后 `Ctrl+Z` 改回原名，撤销同样会扫引用并让用户选「撤销并修正 / 仅撤销 / 取消」。
- 结构：新增 `webui/modules/editor/path-sync.js`（路径变更后的标签/标题/选中跟随）、
  `file-undo.js`（copy / move / rename 统一撤销栈）、`rename-ops.js`（唯一改名实现），
  `file-ops.js` 481 → 320 行，只留复制/剪切/粘贴/建夹/删除。
- 自检：新增 `tools/test_rename_ui.py` **40 项**，用真实鼠标/键盘覆盖——单击打开、
  双击未打开宏改名（断言**不新建标签**）、引用弹窗与修正落盘、Ctrl+Z 撤销还原、
  标签双击改名同样弹引用框、工具条改名可撤销、改名时真实拖选文字（断言不触发
  dragstart、输入值不被整条路径覆盖、选区为原生文本选区）。

### 新增（宏编辑器 · 2026-12-11 提交，2026-12-12 归档）

- **动作包 `pack`**：结构 `["pack", "名称", [子动作...]]`，与 `loop` 同形，执行语义 =
  顺序跑一次，编译期摊平。原「展开动作」改为「打包展开」（内容内联复制，改包不影响
  原路径子宏），新增「解包」；包内支持拖入外部动作与嵌套。
  引擎侧 `compile_macro` 加 pack 分支、`macro_loader.process_block` 递归展开 loop/pack。
- **宏文件夹交互重做**：单击选中/展开、`Ctrl`+单击多选、双击名称就地改名；
  改名/移动同时**修正 `import` 引用**（新增 `macro_io/import_refs.py`，保持原书写风格）
  并同步搬走测试点与行标记伴生文件（`_migrate_sidecars`）。
  新增 `macro_io/parser_api_folders.py`（引用扫描 / 建夹 / 改名 / 删夹）。
- **文件操作撤销**：焦点在宏文件夹时 `Ctrl+Z` —— 复制粘贴撤销删副本、剪切粘贴撤销搬回原位。
  撤销同样会动 import 引用，故重新扫描并弹窗选「修正全部引用 / 仅撤销 / 取消」。
- **6 套主题**：`webui.UI_THEME` 由布尔开关改为主题 id 下拉（深海青 / 午夜紫 / 墨绿 /
  极简灰蓝 / 亮色 / 暖纸），下拉即预览、点保存才落配置，旧配置启动时自动迁移。
- 自检基建：新增 `tools/uitest.py`（无头 Chrome + CDP + 内存桩后端，真实鼠标/键盘/原生拖放），
  配套 `test_pack` / `test_file_api` / `test_files_ui` / `test_file_undo` / `test_themes`。

### 修复（宏编辑器 · 2026-12-12）

- **新建的空文件夹在「宏文件夹」里看不见，也无法当粘贴/移动目标**。
  根因不在 UI 展开：宏树 `build_macro_tree` 只用**宏文件路径**反推目录，空目录根本
  不在树里，所以既点不到也没法选中。修法两层：
  ① 后端新增 `attach_empty_folders`（`macro_io/tree.py`），`list_macro_tree` 走盘时把
  实际存在的目录补进树（带关键字搜索不补，避免搜索结果被无关空目录搅乱）；
  ② 前端空文件夹展开后**多渲染一行「（空）」**，让"展开了"有可见反馈。
  刻意不改 `build_macro_tree` 本身 —— `tools/verify_parser_split.py` 要拿它与拆分前
  老实现做 AST 逐字节比对，动它等于打破拆分母版校验。
- **暖纸（paper）主题下取色盘色块发闷**。paper 为"行底色 + 深色文字"把 `--mk-*` 压成
  纸感棕调，铺到 22px 色块上偏暗。改为**只在 `.mark-menu` 内部**覆盖回亮色主题的鲜亮档
  （`--mk-red #d92b3f` 等 6 个），动作行标记色保持纸感棕调不受影响。
- **删除宏根本删不掉（一直显示"删除失败"）**。根因在 `delete_macro`：函数里有一句
  `paths = [...]` 把模块级 `core.paths` 遮蔽成**局部变量**，于是同一函数前面的
  `path.relative_to(paths.BASE_DIR)` 触发 `UnboundLocalError`，又被 `except Exception`
  吞成 `{ok:false, error:"删除失败"}` —— 界面上只看到"删除失败"，查不到真因。
  拆分切片 2.9 起就带着这个坑（pyflakes 一直报 `local variable 'paths' referenced
  before assignment`）。改为局部名 `kept`。新增 `automation/tests/test_delete_macro.py`
  （删除/绑定剪枝/不存在文件 3 组 8 项）。
- **`test_parser_facade` 的契约期望跟随 998844c 更新**：云端加了 `MacroFolderApiMixin`
  （方法面 23 → 32、子 Mixin 4 → 5）但没同步该测试，导致套件一直是红的；本轮补齐期望值。
- 验证：新增 `automation/tests/test_empty_folder_tree.py`（补树 / 嵌套 / 排序 / 隐藏目录 /
  搜索不补）、`tools/test_empty_folder.py`（新建→可见→收起/展开行数 ±1→**把宏移进空文件夹**
  全链路）；`test_themes.py` 增加"暖纸取色盘 == 亮色"的 computed-style 断言。

### 修复（宏编辑器 · 2026-11-26）

- **行标记不再因大幅改动错行/消失**：匹配从「完整 fp + 最近路径」升级为
  **四重锚点**（完整指纹 + 忽略延时的稳定指纹 + 上下文学指纹 + 同指纹序号）。
  重复动作的标记按序号与上下文消歧，不再互相串色；内容被改过也能按稳定指纹找回。
  读写都以编辑器当前行为基准（避免内存归一化 vs 磁盘原始行的指纹漂移）。
  另修三处丢色路径：关闭标签时先落盘再摘 tab、初始撤销快照放在加载标记之后、
  去抖写盘闭包绑定 tab 而非 view（防止切小窗写错文件）。
  伴生文件版本升到 v2，兼容读取 v1。
- **全屏游戏下的控制热键**：新增 Windows `RegisterHotKey` 系统级热键，
  不依赖 WebView 焦点或键盘钩子；全局暂停 / 启动停止监听 / 停止全部宏默认
  `Ctrl+Alt+P/L/S`，被占用时自动尝试候选组合，实际生效键可在参数页查询。
  执行框架对系统热键刚消费过的同名键做短暂去重，避免 F8 之类双触发。
- **跨宏编辑态不再串写**：动作编辑快照按「小窗 + 宏 + 行」隔离，进入编辑态即拍下
  表单内容；切换焦点/标签/保存/重载时用这份快照收尾，退出时不再读已被别的宏
  覆盖的全局表单。A 宏动作1 不会变成 B 宏动作2，真实修改仍能正常提交。
- 验证：后端 24 套件全绿；前端端到端 51 项全绿（新增跨宏不串写 2 项、
  行标记新锚点 4 项）。详见 `docs/修复记录/宏编辑器三项修复-2026-11-26.md`。

> 详见 `docs/修复记录/宏编辑器四项修复与日志精简-2026-10-19.md`、
> `docs/设计/动作行标记与伴生数据设计.md`、
> `docs/修复记录/防跳秒与窗口选择修复说明.md`、`docs/修复记录/真DXGI与绑核顶栏修复说明.md`、
> `docs/说明/测试点使用方法.md`

### 修复 + 新增（宏编辑器 · 2026-10-19）

- **修复：多选删除会额外删掉下方未选中的动作**（`selection.js`）。根因是
  `deleteSelection` 把 `{path, action}` 对象直接传给"按数组比较"的排序器，
  比较恒返回 0 → 排序失效 → 按文档升序 splice，索引移位后误删。
  改为显式按 `item.path` 排序（深→浅、同层降序）。
- **修复：`c` 快捷键注释动作后自动进入编辑态**（`comment-ops.js`）。注释/恢复
  不再设置 `view.inlineEditingPathKey`，`c` 只做"快速开关"，不展开内联编辑面板。
- **修复：改测试点/动作后引擎不生效**（三处）：
  1. 试运行前 `flush` 测试点 + 自动保存脏宏，并按**当前视图**显式传 `segments`
     （后端读磁盘行，未保存的改动会导致切错段）；
  2. 启动全局监听 / 立即触发前统一 flush（`flushAllPendingTestpoints`），
     并对未保存标签给出明确提示；
  3. **预编译缓存由"只比对绑定路径"改为"比对源文件签名"**：缓存 entry 记录
     本次加载读过的所有文件（含递归 import 子宏）+ 各自测试点伴生文件的
     `(mtime_ns, size)`，任一变化即判过期并在下次触发时自动重编译
     （`_macro_source_signature` / `_binding_cache_fresh`）。
- **新增：动作行颜色高亮（行标记）**。6 色语义色板，右键动作行取色；
  存储于独立伴生文件 `.<stem>.macrostyl.json`（不改宏文件、不影响执行、
  改动不会把引擎缓存判脏）；锚点用"动作指纹 + 路径"，内存用
  `WeakMap<动作对象, 颜色>`，插行/删行/拖动自动跟随；亮暗主题各自配色。
  底色透明度暗 34% / 亮 24% + 左竖条 4px。透明度经三轮实测定标：14% 太淡
  （橙黄混成灰褐、绿与被选中行撞色）→ 38% 太重 → 34%/24% 各自贴合皮肤基调；
  亮色主题色板改用鲜亮档（取色盘色块不再发暗）。理由与混合后的实际 RGB
  见设计文档 §2.4。
- **行标记的传递语义（2026-10-19 第四轮）**：
  - **粘贴/剪切 → 高亮跟着复制**（剪贴板里与 items 一一对应存 `marks`，不塞进动作数据；
    测试点按用户要求**不**跟）；
  - **移动/跨窗拖拽** 同步过继颜色；
  - **注释 ⇄ 恢复、表单「修改」重建动作** 时颜色留在原行（`inheritMark`）；
  - **撤销/重做不再丢色**：`undo.serialize` 额外存 `[[pathKey,color]]`，`jump()` 后按路径
    重建 WeakMap；同时"改颜色"本身也压一步撤销栈（否则退回到标色之前的快照仍会丢）；
  - **左侧动作插入器造出的新行不继承颜色**（用户明确要求：插入的是"新的一行"）。
- **增强已选中动作的渐变**：`.22/.20` 薄雾 → 青绿→薄荷→琥珀三段扫过（`.46/.30/.42`）
  + 顶部极淡受光层；亮色皮肤单独降到 `.34/.22/.32`。受光层用 `background-image` 叠层，
  不占 `box-shadow`（那个属性留给行标记的 4px 竖条）。
- **新增：选中描边**。单选 = 单行 1px 描边；多选 = **连续选中段落的整体外框**
  （首行封顶、末行封底，中间只画左右边线；夹了未选中行 / `loop_end` 自动断组）。
  用 `::after` 伪元素画框（真 border 会撑高行、列表抖动）；颜色 `--sel-outline`
  暗 `#2ee6c8` / 亮 `#0a8f80`。原 `.selected` 的 inset 左条删除（位置让给行标记竖条）。
  实现：`action-list-render.js` 新增 `applySelectionOutline()`，整表重建与就地
  更新高亮两条路径都会调用。
- **精简日志**。新增 `core/log.py` 的 `vlog`（默认静音，`MACRO_LOG_VERBOSE=1` 打开），
  把宏加载/触发/执行/停止等**每轮都打**的过程日志降级；保留错误、警告、
  预编译汇总与用户动作结果。删除前端遗留调试输出（`app.js` 启动日志、
  `[preview …]` 自检日志、`modules/auto/**` 的 `[VAR_LIST]` 日志）。
- **测试**：`tools/webcheck_editor.py` 新增 7 项回归（多选精确删除、`c` 不进
  编辑态 ×2、行标记菜单/落盘/重开/清除），共 40 项全绿；新增
  `automation/tests/test_marks_anchor.py`（4 组：锚点跟随、按路径兜底、
  与宏文件/测试点互不干扰、清空删文件）；`test_parser_facade` 同步到
  4 个 Mixin / 23 个 API 方法。

### 修复（standby C 扩展探测路径 · 2026-10-13）

> **现象**：启动日志 `[standby] C 扩展不可用, 回退到 Python 路径: No module named
> '_standby_engine'`——消息不带 ABI 标签，分不清「没编译」与「为别的 Python
> 版本编译过」（cp313 产物对 3.14 解释器不可见，报错同样是裸名）。

- **根因一（部署形态与 import 路径不匹配）**：设计文档规定产物部署在
  `engine/_standby_engine.*.pyd`，探测代码是 plain `import _standby_engine`，
  但**全仓没有任何地方把 `engine/` 插入 sys.path**（只有仓库根）——
  即便正确编译并 `--inplace` 也 import 不到。修复：`_standby_available()`
  探测时幂等插入 `engine/`（`宏执行框架3.2.py`）。
- **根因二（消息不可操作）**：不可用时的日志现在带**当前解释器 ABI 标签**
  （如 `cp314-win_amd64`）+ 构建命令（`python engine/setup_standby.py
  build_ext --inplace`，需 VS Build Tools 2022）。
- **现状澄清**：本机 `engine/` 只有 `.c` 与构建脚本，无 inplace 产物；
  `build/lib.win-amd64-cpython-{311,313}/` 有历史编译残留（`build/` 被
  gitignore，pyd 从未进版本库）；应用跑在 Python 3.14，无 cp314 产物 →
  回退 Python 路径是**设计内的降级**（功能完整、精度低一档），非缺陷。
- 新增 `automation/tests/test_standby_engine_path.py`（3 项：engine/ 入 path、
  日志含 ABI 标签与构建命令、探测缓存幂等）；修复前 2 项红（已实证）。

### 修复（拆分丢名 · 2026-10-13）

> **背景**：engine.py 三分（`automation/runtime/*`）与 bridge/api 职责拆分均采用
> 「原样搬出」，函数体内引用的**其他模块名字**没有随 import 一起搬过去。
> pyflakes 全仓 undefined name 扫描发现 8 处（`automation/` + `bridge/` 现已清零），
> 新增 `automation/tests/test_split_name_surface.py`（8 项）分层防守
> （名字在位 hasattr + 假依赖行为可达）；修复前该套件 6 项红，逐项复现对应 NameError。

- `bridge/api/editor_hotkey.py`：用了 common 的 `_pynput_keyboard` 却没 import
  → **全局热键监听启动即 NameError**（用户实测「[编辑器热键] 启动失败」）。
- `automation/runtime/plugin_node.py`：用 `PluginRegistry` 却没 import
  → **所有插件节点执行即失败**（被自身 except 吞成 fail 流 + 错误日志）。
- `automation/runtime/scheduler.py`：`_run_handler_phase` 用 `_handle_plugin_node`
  却没导入（plugin_node 模块级 import scheduler，改惰性导入防成环）；
  `execute_graph` 用 `_get_old_engine` 却没 import——被自己的
  try/except Exception 吞掉，**静默忽略旧引擎 Interception 全局开关**。
- `automation/runtime/context.py`：`_get_old_engine` 用 `sys` 却没 import
  → 旧引擎回退路径 NameError。
- `bridge/api/coord_overlay.py`：4 处用 `np` 却没 import numpy
  → BitBlt 区域捕获路径 NameError。
- `macro_engine/macro_loader.py`：用 `json` / `_COMMENT_PATTERN`（+`re`）却没 import
  → **lenient_json 不可用时的兜底解析路径全灭**（含 except 子句里的
  `json.JSONDecodeError`）。
- `macro_io/parser_rows.py`：注解用 `Dict` 却没 import（typing）。
- `automation/runtime/{branch_utils,flow_graph,node_support,values}.py`：注解引用
  `ExecContext` 未定义——py<3.14 导入即 NameError（3.14 PEP 649 惰性求值掩盖了它）。
  统一补 `from __future__ import annotations` + TYPE_CHECKING 导入。
- `automation/detection/dxgi_capture.py`：删除 `return True` 之后的死代码块与
  无调用方的 `_initialize_comtypes`（引用未定义的 `_DXGI`/`_D3D11`/`comtypes`）；
  根目录 `dxgi_capture.py`（防跳秒精简版用）的活代码 `_initialize_comtypes`
  补模块级 comtypes 可选导入。

**验证**：新增套件 8 项全绿（修复前 6 项红，已用 patch 回退法实证）；
21 套件全绿；compileall OK；pyflakes 全仓 undefined name 清零。

### 变更（T3-5 性能收尾 · 2026-10-13）

> **状态**：✅ 5-a / 5-b 已完成并提交；**5-c（节点重试默认值）按用户裁定不做**——
> 「节点执行重试次数/延迟」已暴露在全局参数「自动化编辑器」card，由用户自行取舍。
> **验证**：新增 `automation/tests/test_concurrency_events.py`（6 项）+
> `automation/tests/test_click_press_ms.py`（8 项）；后端 20 套件全绿；
> `tools/webcheck_editor.py` 33 项全绿、0 JS 异常；`node --check` OK。

**一、5-a：Fork/Join/Race 事件化（100ms 轮询 → 条件变量通知）**

- `ExecContext` 新增 `_branch_cond`（`threading.Condition`）；`BranchContext.set_status/cancel`
  在释放 `_status_lock` 后经 `_notify_parent()` 通知；等待方统一走
  「谓词 + deadline + 0.5s 安全超时帽」（`_wait_branch_event`）。
  fork/join/race 空闲期不再烧 CPU（原来最坏 10 次/秒的空转），终态到达即唤醒。
- **锁序纪律**（防死锁）：全局恒为 `_branch_cond → _status_lock / _data_lock`，禁止反向嵌套。
- 修复 4 处缺陷：① `race_worker` 无条件 `set_status("completed")` 覆写 cancelled
  （加 `status == "running"` 守卫）；② 全部分支终态无胜者时 `race_event` 永不被 set
  → `timeout_ms=0` 永久挂起（谓词改「全终态即放行」）；③ `race_win` 胜出后
  `winner_branch[0]` 仍为 None，旧实现误走「无胜者」分支把胜者也取消
  （真相源改 `winner_branch[0] or scope.winner_branch_id`）；④ race 主循环所在分支
  被取消时旧实现只查全局 stop → 挂起（`_wait_branch_event` 增加分支 stop 检查）。
- 修复存量**分支注册竞态**：fork/race 旧实现边注册 `scope.branch_ids` 边起线程，
  先启动的分支读到「半边」scope → join 少算期望分支提前放行。改两段式：
  先注册完全部分支，再统一起线程。
- 语义保持：cancelled 分支不计入 join arrivals（刻意行为）；timeout 放行路径不变；
  pause 期间 fork 仍按 100ms 轮询 pause_event。

**二、5-b：鼠标点击「按下-抬起间隔」可配（原硬编码 10ms）**

- 旧实现 click/dblclick 的按下-抬起硬编码 `precise_sleep(0.01)`，部分程序能识别该机械间隔。
  现全局可配：`bridge/base.py` `CLICK_PRESS_MS`（默认 **1ms**，0=立即抬起）
  → `graph.settings["click_press_ms"]` → `ctx.click_press_ms` → `_do_click(press_ms=...)`；
  已暴露在全局参数「自动化编辑器」card。
- 节点级覆盖：`action/mouse_click` 新增 `press_ms`（默认 -1=跟随全局，
  showWhen=click/dblclick）；`hold_time` 补 showWhen=long_press；
  预设子脚本 sub_ctx 同步传播。
- 仅 click/dblclick 受该间隔影响；press/release 是单次事件、long_press 用 hold_time，均不变。

**三、节点参数展示审查（联动/描述/悬停）**

- `action/mouse_click` 的 `store_hwnd_var` 原 showWhen 只放 window/relative，
  但 handler 实际支持四种模式（screen=前台窗口、current=鼠标处窗口）→ 去掉 showWhen
  恒显，描述补全各模式语义。
- 修 **`descMap` 死配置**：`detection/check_digits` 的 `split_width` 与
  `detection/check_screen` 的 `threshold` 在前端 fallback 里写了 `descMap/descMapCond`，
  但渲染器只认 `descriptionMap/descriptionMapCond` → 条件描述从未显示。
  统一命名并后置到后端 schema（payload 模式同样生效），`split_width` 现在按
  projection（最小字符宽度）/ fixed_width（每数字精确宽度）显示不同描述。
- **label/description 去重**：后端 schema 历史上只有 `description`，
  `_normalizeSchema` 会复制为 label，灰色小字又与标签重复展示。
  渲染层改为「描述与标签相同不重复展示」；新改参数补短 label + 长 description
  （如 `press_ms`：label「按下-抬起间隔」+ 描述「ms；-1=跟随全局设置…」）。
- 属性面板标签新增**悬停提示**（描述与标签不同时，悬停标签看完整描述）。
- 前端 fallback 与后端 payload 已逐项核对同步（`press_ms`/`hold_time`/`store_hwnd_var`）。

### 变更（宏编辑保存页改造 · 2026-10-12 · **已结项**）

> **状态**：✅ 已完成并交付（5 轮迭代），**本页的开发与修复任务到此结束**。
> **详细说明**：`docs/修复记录/宏编辑保存页改造总览-2026-10-12.md`（含实现坑清单与遗留项）。
> **验证**：`tools/webcheck_editor.py` 端到端 **33 项断言**全绿；后端回归套件全绿（见交接文档 §4）。

**一、启动性能：宏加载不再重复**

- 「启动全局宏监听」原本把绑定宏加载/编译**两遍**（桥接层全量重载 + executor 的启动阶段预加载）。
  改为新起监听只由 `executor.start_listeners()` 预加载一次，只有"监听已在跑"时才刷新缓存。
- 同一顶层加载内，同一子宏被多次 `import` 原本会**重复解析**。新增按绝对路径的解析缓存
  （命中返回深拷贝、展开次数不变、缓存只在单次加载内有效）。

**二、编辑页交互**

- 「目标目录」由默认值 `宏/录制宏` 改为**占位提示**。
- 新增**复制宏**（后端 `copy_macro` + 前端按钮 + 自动打开副本标签；同名自动加「副本」并提示）。
- 删去左卡「文件操作」`h2`，「动作插入器」升为 `h2`。
- `#editorGrid` 下方新增**高度拖拽淡线**（可拖出视口、双击复位、localStorage 持久化）；
  宏文件夹列表高度随之联动。
- 修复**点开宏文件后列表不绿色标亮**（`loadMacroToEditor` 漏刷 `renderEditorMacroBrowser`；
  标亮目标改走 `targetTab()`）。
- 「小窗焦点」与「标签栏当前标签」统一：点哪个小窗，标签栏跟着切；保存/重新加载/重命名/
  复制/移动/删除统一作用于**当前聚焦小窗**的宏。

**三、快捷键**

| 键 | 行为 |
| --- | --- |
| `Ctrl+S` | 保存**当前聚焦小窗**对应的标签（与「保存」按钮同源） |
| `Ctrl+Z` / `Ctrl+Y` | 撤销 / 重做（按标签快照，含测试点，上限 50） |
| `Ctrl+A` | 全选当前小窗动作 |
| `Ctrl+C` / `Ctrl+X` / `Ctrl+V` | 复制 / 剪切（原动作置浅灰蒙版）/ 粘贴到当前选中行下方 |
| `Del` / `Backspace` | 删除选中（单选走原逻辑，多选批量删并二次确认） |
| `c` 短按 / 长按 | 切换当前动作注释 / 进入批量注释模式（松开退出） |
| `Esc` | 取消剪切蒙版 / 多选 |

- 只在「宏编辑保存页」激活时接管按键；焦点在 input/textarea/select 一律放行；
  按住类按键用 keydown 定时器 + `window.blur` 兜底，避免"粘住"。

**四、多选 + 剪贴板 + 跨窗粘贴**

- **多选**：`Ctrl`+单击切换；`Ctrl`+拖拽拉框选矩形（**追加**到现有选择）；
  **空白区不响应**（无修饰键左键拖拽落在动作行上仍是「单动作移动」）；
  普通单击的行**本身算已选中**，可复制/剪切，也能继续与 `Ctrl` 混合成更大选块。
- **整组移动**：选中 1~N 个后直接拖拽到落点（同窗/跨窗均可）。
- **剪贴板**：**全局一份**。A 窗多选 → `Ctrl+C/X` → 焦点切到 B 窗 → 选中某行 → `Ctrl+V`
  粘到该行下方（跨小窗 / 跨标签都走这条路）。
- 跨窗**剪切**时源内容会被正确移除（按 `(小窗, 标签)` 三级回退定位源，必要时直接操作
  `tab.rows`）。
- 按用户要求**移除**了最初规划的「`Ctrl`+拖拽 = 跨窗复制」（`Ctrl` 改为纯多选键：
  起手时 `dragstart` 里 `preventDefault()` 掉原生拖拽）。

**五、新增/扩写的自检工具**

- `tools/webcheck_editor.py`：CDP + 注入 `window.pywebview` 桩后端 → 页面走**真实代码路径**，
  可断言交互而不仅是"没白屏"。覆盖 33 项（多选序列 / 全选 / 复制粘贴 / 撤销重做 /
  剪切蒙版 / 框选 / **跨小窗复制粘贴与剪切源移除** / 蒙版跟随标签 / 焦点跟随 /
  普通单击可复制 / `Del`+`Backspace` / `Ctrl` 起手时原生拖拽被取消）。

### 重构（拆分切片 2.10：`automation/engine.py` 1427 行 → 门面 + `automation/runtime/` 9 个模块）

> 方案：`docs/规划/上帝文件拆分方案.md` §2.5 / §2.10；沿用「**门面 + 模块**」模式
> —— `automation.engine` 模块路径不变，handlers / tests / bridge / `automation/__init__`
> 全部导入方**一行未改**（`tools/verify_engine_split.py` 的 AST 等价 + 门面契约测试双重锁定）。
> **这是「上帝文件拆解」任务的最后一项**（用户已裁定 `recorder_3d.py` / `nodes.js` 不拆）。

| 新模块 | 行数 | 内容 |
|---|---|---|
| `automation/engine.py` | 151 | **门面**：重导出拆分前全部名字（自身 0 个函数/类） |
| `automation/runtime/__init__.py` | 16 | 包说明 + 依赖方向图 |
| `automation/runtime/logging.py` | 92 | `NodeLogger` / `BusinessException` / `_node_logger_run_counter` |
| `automation/runtime/context.py` | 395 | `Scope`/`BranchContext`/`ExecContext`/`AsyncTask`/`TaskPool` + `_thread_local`/`_get_old_engine`/`PROFILE_PRESETS` |
| `automation/runtime/values.py` | 156 | `_resolve_value` / `_BUILTIN_VARIABLES`（变量与坐标书签解析） |
| `automation/runtime/node_support.py` | 72 | `_get_hwnd` / const 节点预注册 / `_has_output_port` |
| `automation/runtime/flow_graph.py` | 98 | 流程后代收集 / `_GotoSignal` / `_reset_goto_region` |
| `automation/runtime/branch_utils.py` | 83 | fork 活跃后代 / `_reset_body_nodes` / `_cancel_child_scopes` / `_get_pause_event` |
| `automation/runtime/plugin_node.py` | 84 | `_handle_plugin_node`（插件节点路由） |
| `automation/runtime/input_sim.py` | 76 | 键鼠模拟底层（`_send_key`/`_do_click`/`_interpolated_move`…） |
| `automation/runtime/scheduler.py` | 714 | 图执行主循环（派发栈/goto/节点执行/`execute_graph`） |

**要点**：

- §2.5 原定三分（日志 / 上下文 / 调度）；实施时把「调度」之外的 **handler 面向辅助**
  再分 6 个单一职责模块，使**每个模块都低于项目 800 行阈值**（最大 scheduler 714 行）。
- 跨模块共用的三样东西按「避免循环导入」归位：`_thread_local` / `_get_old_engine`
  （服务 `TaskPool.worker`）/ `PROFILE_PRESETS`（`ExecContext` 与 `execute_graph` 共用）放
  `context.py`；`plugin_node → scheduler`（`_execute_flow`）为模块级单向依赖，
  scheduler 侧对 plugin_node 惰性导入。
- **门面不重导出 `_old_engine_module`**：它在 `_get_old_engine()` 里会被重新绑定，
  门面快照会过期；需要旧引擎一律走 `_get_old_engine()`。
- **验证**（全部自动断言）：`tools/verify_engine_split.py` 对拆分前提交做
  **AST 逐字节等价**（模块级函数 + 赋值 + 10 个类的全部成员，允许差异 = 0；
  基线自动定位"engine.py >800 行"的提交）；新增 `automation/tests/test_engine_facade.py`
  （重导出契约——**AST 扫描全仓 25 个 `from automation.engine import …` 逐个断言可达** /
  门面纯重导出 / 各 runtime 模块 < 800 行 / 核心名字可用）；
  十八套件全绿 + 全库 `compileall` + `webui_app` 真实导入链通过。

### 重构（M6 / T3-6：`automation/engine.py` 递归派发 → 显式栈迭代派发）

> 方案：`docs/规划/后续高难项说明-T3.md` T3-6；前置实证与完整设计见
> `docs/规划/上帝文件拆分方案.md` §2.10。**这是 `engine.py` 三分拆分的硬前置。**

**修的是什么**：执行流程靠 Python 递归推进（`_execute_node` → handler →
`_execute_flow` → `_execute_node`，每节点约 3 帧），默认 `recursionlimit=1000`
→ **约 332 个节点的线性链就触顶**。且 RecursionError 被 `_execute_node` 的宽泛
`except Exception` 当成"节点执行异常"吞掉——只留两行日志、沿 next 端口继续、
驱动函数**正常返回"成功"**：1000 节点的宏会**静默丢掉 2/3 节点**，用户无任何感知。
（实证：340/500/1000 节点链均只执行到第 332 个；现有测试的 300 节点链恰好压在
阈值下，所以从未暴露。）

**怎么改的**：互递归 → **线程本地显式派发栈 + 驱动循环**（`_FlowFrame` /
`_NodeFrame` / `_CallFrame` 三类帧；每个执行线程/分支线程各自一套栈，
对应原来的 Python 调用栈）。栈深度恒定，与流程节点数无关。

- `_execute_flow(node_id, port, ctx, on_complete=None)`：只入栈不再递归；
  新增可选 `on_complete` 延续回调（供"必须等子树跑完"的 handler）。
- `_execute_node` 拆为五件套：`_run_handler_phase`（单遍 handler + 重试/日志/
  异常续流）、`_run_node_frame`（驱动循环帧处理：executed/断点/数据源帧式展开）、
  `_execute_node_inline`（同步路径，保留旧 `_execute_node` 完整语义）、
  `_execute_node`（同步入口，preset 子脚本 / 条件源重算的外部调用方**零改动**）、
  `_restart_from_goto`（goto 统一解栈： reset 区域 → 丢弃目标 FlowFrame 及其上帧
  → 压重启帧；找不到目标则清全程压 init 帧——等价覆盖旧实现"原地重启/信号解栈"
  两条路径，且比 Python 栈更精确）。
- goto 不再抛 `_GotoSignal`（类保留供导入兼容，内部不再抛）；双护栏保留
  （连续重启 1e5 / 总重启 1e6，对应旧 `max_goto_iterations` 与 `_GOTO_TOP_GUARD`）。
- `_drive_with_goto_trampoline` / `_execute_flow_guarded` **签名不变**
  （测试文件与 fork/async 线程在用），内部改为"压帧 + 驱动到栈空"。

**必须同步改的 handler**（AST 全仓实证 48 处 `_execute_flow` 后置代码，46 处为
return/break/纯图读取；真正依赖"子树同步完成"的只有这些）：

| 位置 | 依赖 | 改法 |
|---|---|---|
| `monitor.py` `_handle_monitor_node` | trigger 子树完成后才置 `flow_done`（轮询线程靠它退出等待），且主等待循环要逐轮推进 | 主等待循环改延续链（`on_complete` 回环），否则驱动器卡在 handler 里等帧、轮询线程等 flow_done → **死锁** |
| `monitor.py` `_handle_monitor_time` | 重查循环每轮触发后按定时调度进下一轮 | 循环改 `_recheck_cycle` 延续（否则多轮 trigger 帧堆到返回后倒序执行，调度全丢） |
| `control_loops.py` `_handle_loop_count` / `_handle_loop_while` | 循环逐轮依赖 body 同步跑完（`_reset_body_nodes` / `counter_var` / 条件重算的时机） | 逐轮驱动改 `on_complete` 延续，逐轮语义与旧实现完全一致 |
| `control_concurrency.py` fork 的 `wait_all_branches_done` | 跑在独立等待线程上，无驱动循环 | `_execute_flow` → `_execute_flow_guarded`（压帧 + 本线程驱动到栈空） |

**验收**（`automation/tests/test_engine_deep_flow.py`，7 项，改迭代前 2 项失败）：

| 用例 | 改前 | 改后 |
|---|---|---|
| 1000 节点线性链 | **332/1000**（静默丢节点） | **1000/1000** |
| 嵌套循环 4×2 的 400 节点深链循环体 | **2640/3200** | **3200/3200** |
| 嵌套循环 5×10×60 / 300 链+goto 回跳 / 嵌套循环+goto+深链 | 通过 | 通过（回归保护） |
| fork 双分支各 400 深链 + done 等待线程 | （无覆盖） | **811/811** |
| loop_while 条件源按轮重算（3×350+3） | （无覆盖） | **1053/1053** |

**既有回归**：十七套件全绿（`test_control_nodes` 的"状态机等待 CPU 占用比"
为已知时间敏感断言，本机负载高时抖动——已在 M6 前代码的 worktree 上复现同样
失败与近似数值，与本次改动无关）；全库 `compileall` 通过；`webui_app` /
`MacroBridge` 真实导入链验证通过。

### 重构（拆分切片 2.9：`macro_io/parser.py` 1141 行 → 门面 + 6 个同级模块）

> 方案：`docs/规划/上帝文件拆分方案.md` §2.9；沿用 §2.7 的「**门面 + 同级模块**」模式
> —— **不建包**（模块路径与 `__file__` 深度不变，`macro_io/parser.py:16` 的根目录定位不受影响），
> 所有调用方（bridge / webui_app / lite / 测试）**零改动**。

| 新模块 | 行数 | 职责 |
| --- | --- | --- |
| `macro_io/parser.py` | 66 | **门面**：重导出拆分前全部名字 + `MacroFileApiMixin` 纯组合 |
| `macro_io/parser_paths.py` | 40 | 路径助手（`ensure_json_suffix` / `safe_rel` / `macro_abs_from_rel`） |
| `macro_io/parser_rows.py` | 260 | 行解析 / 序列化（含宽松 JSON 的 `sys.path` 引导） |
| `macro_io/parser_testrun.py` | 62 | 试运行分段临时文件 |
| `macro_io/parser_api_files.py` | 252 | `MacroFileApiCoreMixin`：列表/读取/保存/增删改复制 |
| `macro_io/parser_api_testpoints.py` | 245 | `MacroTestpointApiMixin`：测试点读写 + 试运行切片 |
| `macro_io/parser_api_convert.py` | 294 | `MacroConvertApiMixin`：多格式导入/导出 |

- `MacroFileApiMixin` 变成三个职责 Mixin 的**纯组合**（自身 0 个业务方法，20 个 API 方法
  各自只在唯一一个子 Mixin 中定义，无 MRO 遮蔽）。
- **去重**：拆分前 `parser.py` 内有一份与 `macro_io/tree.py` 逐字节重复的
  `build_macro_tree`（被本地定义遮蔽，`macro_io/__init__.py` 导入的其实是 tree 那份），
  现统一为 `macro_io.tree` 一个对象。
- **路径基准改活引用**：实现模块经 `from core import paths` 用时实时读
  `paths.BASE_DIR` / `paths.MACRO_ROOT`（语义不变；测试打补丁 `core.paths.BASE_DIR`
  即可整体重定向，取代原来打补丁 `macro_io.parser.BASE_DIR` 的写法）。
- **验证**（全部自动断言）：`tools/verify_parser_split.py` 对 `git HEAD` 原版做
  **AST 逐字节等价**（14 个模块级函数 + 2 个赋值 + 21 个类成员 + build_macro_tree 去重等价，
  唯一差异是上述活引用归一化）；新增 `automation/tests/test_parser_facade.py`
  （重导出契约 / 纯组合 / 无遮蔽 / 签名 / 去重 / 活引用 / 行数阈值）；
  `test_macro_copy.py` 补丁点随之更新；十六套件全绿 + 全库 `compileall` 通过。

### 重构（拆分切片 2.7：两个 handler 上帝文件 → 门面 + 同级模块）

`automation/handlers/control.py`（1161 行）与 `detection.py`（1142 行）按职责拆分，
原文件保留为**门面**（导入聚合 + `register()`）：`control.py` 1161 → **76 行**、
`detection.py` 1142 → **46 行**，新增 10 个同级模块（48 ~ 491 行）。

**关键决定：原文件留作门面，不做 module → package 转换。**

原方案是"留壳 + 建包"，这次**不建包**——`automation.handlers.control` / `.detection`
是**模块路径**，被 `handlers/__init__.py`、`automation/engine.py`（`_clear_script_cache`）、
`monitor.py`（`_parse_target_color` / `_invalidate_frame`）、`preset.py`（`do_image_match`）引用。
保持"模块"则**路径、层级、`__file__` 深度全部不变**，调用方零改动，
也就避开了"搬运导致相对定位变味"这一类隐患（正是上一版事故的成因）。

**验证（自动断言，非人工目视）**：
- 逐函数 AST 等价：`control.py` **28 个函数**、`detection.py` **15 个函数**对比拆分前**全部逐字节等价**；
- 注册表零变化：`register_all_handlers()` 后 `NODE_HANDLERS` **58 个键前后完全一致**；
- 门面仍可导出 `_clear_script_cache` / `_parse_target_color` / `_invalidate_frame` / `do_image_match`
  （`monitor.py` / `preset.py` 实测导入正常）；
- 新增 `automation/tests/test_handler_facades.py`：门面重导出契约 + **注册键无冲突**
  （重名会被静默覆盖）+ handler 全部可调用 + 拆分模块均 < 800 行；
- 十二套件 + 全库 `compileall` 全绿。

**同时补入防再犯机制**：`docs/规划/上帝文件拆分方案.md` 新增 **§2.8 位置依赖清单**，
把全项目所有 `dirname(__file__)` / `os.getcwd()` 用法按"依赖的层级深度"列表，
并定下两条操作规矩：① 能不动层级就不动（优先"门面 + 同级模块"）；
② 非动不可时改用固定锚点并补"换工作目录也能解析"的回归测试。

### 修复（按键绑定宏全部报 `[standby] xxx 无可执行事件, 跳过`）

**现象**：任意绑定的宏，按键触发后都不执行，日志出现
`[宏触发] 已启动实例#N: key=x, macro=xxx.json …` 紧跟
`[standby] xxx 无可执行事件, 跳过`。

**根因（复现证实，不是猜测）**：拆分切片 3 把宏加载逻辑搬进 `macro_engine/macro_loader.py`
后，`resolve_macro_file_path` 里的 `script_dir = dirname(__file__)` 从**仓库根**变成了
`macro_engine/`，搜索路径丢掉「仓库根」与「仓库根/宏」两项。于是：

- 工作目录 = 仓库根 → 一切正常（开发时怎么测都对）；
- 工作目录 ≠ 仓库根（快捷方式"起始位置"为空 / 从别的目录调 `start.bat`）→
  **所有**相对路径的宏都解析不到 → `load_macro_from_file` 返回 **0 条指令** →
  standby 编译出 0 个事件 → 静默跳过。这是典型的"静默劣化"：不报错、不中断。

修复：`project_root = dirname(dirname(__file__))`（等价于本函数原先所在位置），
搜索路径恢复为 `base_dir / cwd / cwd/宏 / 仓库根 / 仓库根/宏`。

验证：从 `C:/` 与 `C:/Users` 作为工作目录分别加载 `宏/火，组件/2P5Z copy.json`，
修复前 `0 条指令 / 0 事件`，修复后 `26 条指令 / 26 事件`。
新增回归 `automation/tests/test_macro_loader_paths.py`（4 项，含"无关工作目录"这条核心不变式）。

### 变更（测试点 v2：绑定「动作」而不是「行号」+ 父子宏独立配对）

**动机**：可视化编辑时行号实时变化，旧版测试点只记行号，编辑几次就漂到别的动作上；
宏里带 `import` 时，切片发生在展开**之后**，行号整体错位；子宏自己的测试点完全被忽略。

**三项改造**：

1. **测试点绑定动作（伴生文件升级 v2）**
   伴生文件 `.<宏名>.macrotest.json` 升级为 v2：每个测试点存
   `{fp: 动作内容指纹, index: 当时行号}`，`lines` 字段继续同步写入（旧读取方零影响）。
   - 编辑器内：增删 / 移动 / 展开 / 录制插入动作时，前端同步**平移**测试点行号
     （新增 `action-ops.js::shiftBreakpointsFor{Insert,Remove,Replace,Move}`）；
   - 落盘：前端把"被标记的那几行**当前内容**"一起传给后端（`buildPointRows`）——
     编辑器有未保存改动时磁盘内容与眼前不一致，用磁盘算指纹会锚错动作；
   - 打开宏：后端按 `fp` 在当前动作里**找回该动作**，认不出才退回 `index`。
   v1 伴生文件**无需迁移**即可继续用，下次保存自动升级。

2. **切片先于 `import` 展开（按文件级应用）**
   `load_macro_recursive` 在**每个文件读出来之后、展开 `import` 之前**就按
   该文件自己的测试点切片；`_load_compiled_macro_lazy` / `run_macro_file_once` /
   预编译缓存 / 自动化"调用宏"节点的**二次切片全部移除**（并删掉已无意义的
   `automation/handlers/control.py::_apply_testpoints` 死代码）。
   → 试运行与按键触发都会真正展开并执行子宏内容，且只执行测试点包含的部分。

3. **父子宏各自独立配对**
   配对只在**同一个文件内**进行。子宏落单的奇数测试点执行到**子宏**末尾为止，
   绝不与父宏的测试点凑成一对（旧版会把子宏后半段整段跑掉）。

**顺带修掉的隐性 bug**：引擎测试点缓存 key 原来只含宏文件的 `(mtime,size)`，
不含伴生文件 —— 在编辑器里改测试点并不会动宏文件，按键触发会一直用旧测试点。
现在 key 同时含两者的 `(mtime,size)`。

**验证（可复现）**：
- 新增回归 `automation/tests/test_testpoints_anchor.py`（4 组 16 项）：
  锚点跨插删重定位 / v1 兼容与越界夹取 / 父子宏独立配对（含落单不串档）/
  切片用本文件行号而非展开后行号；
- 新增 `automation/tests/test_macro_loader_paths.py`（4 项）；
- 前端平移逻辑 16 项断言全过（node 直跑纯函数）；
- 十一套件全绿 + 全库 `compileall` 通过；
- 前端 5 个改动模块 `node --check` 语法通过。

### 重构（bridge/automation_api.py 拆分：2193 行巨型 Mixin → bridge/api/ 子包）

**背景**：`bridge/automation_api.py` 曾是**单个 Mixin 塞了 59 个方法 / 2193 行**
（编辑器热键、运行控制、执行日志、检测预览、窗口抓图、取点取区域、资源文件、坐标叠加），
超过"1500 行必须拆"的阈值 46%。它**只服务于本项目内部**（被 `webui_app.py` 组合进 `MacroBridge`），
不存在"单独复制出去用"的场景，故按规范拆分。

**做法（纯搬运，行为等价）**：按方法族切成 7 个职责 Mixin + 1 个共享基础模块，
`AutomationApiMixin` 改为**纯组合**（30 行），子包位于 `bridge/api/`：

| 新模块 | 行数 | 职责 |
|---|---|---|
| `api/common.py` | 104 | 共享状态/工具（`_ok`/`_err`、pynput 键映射、条件导入） |
| `api/editor_hotkey.py` | 169 | 编辑器全局热键：监听 / 分发 / 配置 |
| `api/run.py` | 189 | 运行控制（运行/停止/暂停/恢复/状态）+ 执行日志 |
| `api/preview.py` | 461 | 检测预览：颜色 / OCR / 图像匹配 / 读文本 / 数字 |
| `api/window.py` | 252 | 屏幕与窗口信息、抓图 |
| `api/picker.py` | 343 | 取点 / 取区域 |
| `api/assets.py` | 162 | 脚本 / 宏 / 模板列表与文件选择、进程列表 |
| `api/coord_overlay.py` | 575 | 坐标叠加预览：规则提取 / 绘制 / DXGI 采集 |

**验证（可复现）**：
1. **逐方法 AST 等价**：59 个方法与 9 个类常量对比 git 原版 **全部逐字节等价**；
2. **API 面无缺失**：59 个方法在组合类上全部可达，MRO 无遮蔽（无重名冲突）；
3. **前后端契约核对**：前端 99 处 `apiCall(...)` 全部在后端可达，**0 缺失**；
4. 后端八套件 + 全库 `compileall` 全绿；`import webui_app`（组合 `MacroBridge`）正常；
5. 新增回归 `automation/tests/test_bridge_api_surface.py`：锁住"纯组合 / MRO 完整 / 无遮蔽"三条不变式。

**对外契约零改动**：`webui_app.py` 的 `from bridge.automation_api import AutomationApiMixin`
与所有前端调用路径保持不变；打包脚本 `bin/打包分发.bat` 整目录 `xcopy bridge` 已自动收录子包。

### 决策（拆分例外：可独立运行的通用脚本保持单文件）

`macro_converter.py`（3303 行）**不拆分**，作为"上帝文件"规则的**已知例外**。
判据是**能否独立使用**：它是带 `main()` 的命令行转换器，可单独复制出去直接运行；
一旦拆成包就失去"单文件即用"的属性，收益（内部整洁）小于代价（丢失独立可用性）。
同类已在册的例外还有根目录 `防跳秒精简版.py` + `dxgi_capture.py`（用户手动运行的外置工具）。
规则已写入 `docs/规范/开发标准与决策约定.md` §10.1。

### 修复（宏文件夹拖入动作编辑小窗仍显示 🚫 + 仅 import JSON）

承接上一条"拖入动作列表失效"的修复 —— 上一版仍有一个**真机必现、无头自检测不出**的问题：

> 真机拖动宏到小窗里，光标始终显示 🚫，drop 不生效；但**同一份拖拽数据能落进「文件操作」的地址栏**。

说明 `dragstart` 与 `dataTransfer` 完全正常，问题**只在接收端**。三处根因：

**1. `dragover` 里用 `getData()` 判断类型 → 判不出（protected mode）**

`dragover` / `dragenter` 阶段，`DataTransfer` 处于 **protected mode**：
规范只保证 `dataTransfer.types` 可读，`getData()` 对**非 `text/plain` 类型返回空串**
（`text/macro-path` 正是自定义类型）。旧代码：

```js
const macroPath = e.dataTransfer.getData('text/macro-path') || '';
if (!isActionDrag && !(macroPath && isMacroAttachable(macroPath))) return;  // ← 空串 → 直接 return
e.preventDefault();                                                         // ← 永远走不到
```

→ 不 `preventDefault()` → 浏览器**不允许** drop → 光标 🚫、`drop` 不派发。

修复：新增 `hasMacroDropType(e)`，**只读 `dataTransfer.types`** 判断"这是不是宏文件拖拽"：

```js
function hasMacroDropType(e) {
  const types = Array.from((e.dataTransfer && e.dataTransfer.types) || []);
  return types.includes('text/macro-path');
}
```

`drop` 阶段（protected mode 解除）才用 `readMacroDropPath(e)` 取实际路径，
并兼容 `text/plain` 回退与 `file://` 前缀剥离。

**2. 小窗标题栏 / 小窗空隙（不在动作列表内）没人接**

`action-list-render.js` 的处理器靠 `closest('.editor-pane')` 找 view，但插入逻辑只覆盖
`<ul class="list action-list">` 内部。落在**标题栏**或**小窗边框/空隙**时无人 `preventDefault` → 同样 🚫。

修复：在 `bindEditorActions` 里给 `#editorPanes` 的 `dragover` 增加
`types.includes('text/macro-path')` 分支（`preventDefault` + `dropEffect='copy'`），
`drop` 里对"列表外落点"调用新增的 `handleMacroFileDropOutsideList(e)` —— 追加到该小窗（或当前聚焦小窗）末尾。

**3. 同一节点上的兄弟监听器重复处理 → 一次拖入插两条**

`#editorPanes` 上同时挂着 **action-list-render.js**（经 `initPaneContainerEvents`）与
**index.js 的面板/标签拖放**两个 `drop` 监听器。它们是**同一元素上的兄弟监听器**，
`stopPropagation()` **挡不住对方**（它只阻止向祖先冒泡）。

修复：双方都用 `e.__macroDropHandled` 标记 + **`stopImmediatePropagation()`**，
保证一次 drop 只被处理一次。（自检里表现为 `added=2`，修复后 `added=1`。）

**4. 落点反馈强化**：宏拖入时给目标小窗加 `.import-drop`（绿色描边 + 外发光），
鼠标所在动作行加虚线 `outline`，明确提示"将插到此处"。

**5. 收窄为只支持 JSON**（按项目定位）：可视化编辑器只处理 `*.json` 宏。
`ATTACHABLE_MACRO_EXTS` 由 6 种收窄为 **`['.json']`**，非 JSON 拖入会 `showToast`
「只支持 JSON 宏：其它格式不在可视化编辑器范围内」而不是静默失败。
（`.macrotest.` / `.__testrun.` / `.recording.` / `.` 开头的伴生与隐藏文件依旧排除。）

**自检升级**：`p_op=dragimport` 现在覆盖 **4 条路径**并用 `document.title` 回报：
- 新增 `p_dropmode=blank|row|title`（列表空白 / 某一行 / 小窗标题栏）；
- **新增关键断言 `drag=<bool>`** —— 即 `dragover` 事件是否真的 `defaultPrevented`，
  这是 🚫 的**直接判据**（`drag=true` ⟺ 光标不会 🚫）；
- 新增非 JSON 拒绝断言 `rejected=`（拖入 `.xml` 后行数必须不变）；
- 新增 `p_badpath=` 指定被拒绝的路径。

实测：`blank/row/title` × 单窗/双窗/三窗 全部 `ok drag=true added=1 rejected=true`。

### 修复（宏文件夹拖入动作列表失效 + 静态预览假标签）

**1. 从「宏文件夹」拖宏到动作列表 → 现在能正确插入 import**

原先**看起来像"功能没实现"**，其实是两个叠加的 bug：

- **`dragover` 提前 return，drop 永远不会触发**（`action-list-render.js`）：
  旧代码在 `!Array.isArray(state.draggedActionPath)` 时**先 return、后 preventDefault**。
  浏览器只有在 `dragover` 里调了 `preventDefault()` 才允许 drop —— 所以从宏文件夹拖入
  （它不带 `draggedActionPath`）时 **drop 事件根本不会派发**，表现为完全无反应。
  现改为：先判断是否为"动作行内部拖拽 / 宏文件夹拖入"两类之一，**先 preventDefault 再继续**。
- **只认 `.json` 扩展名**：旧代码 `macroPath.toLowerCase().endsWith('.json')`，
  拖 `.xml / .lua / .ahk / .xmbcs / .txt` 的宏会被静默忽略。
  现改为 `isMacroAttachable()`，并显式排除隐藏文件、
  `.<stem>.macrotest.json`（测试点伴生）与 `.<stem>.__testrun.json`（试运行临时宏）。
  > 注：中间版本曾把白名单放宽到 6 种扩展名，后又**按项目定位收窄回仅 `.json`**
  >（见上一条修复第 5 点）——可视化编辑器只处理 JSON 宏。
  > **非 JSON 现在会明确 toast 提示，不再静默失败。**

> 落点也遵循拖拽位置：拖到某行上插到该行、拖到空白处追加到末尾。

**2. 静态预览不再默认灌入 3 个假宏标签（连招A/B/测试C）**

- 那些示例宏**没有真实路径**，用户用不到，却一进「宏编辑保存」就占满标签栏、
  且容易与真实宏混淆。现 `seedPreviewTabs` **默认不建任何示例标签**
  （与真实编辑器一致：只开 1 个空窗，等用户从宏文件夹点开）。
- 需要示例数据时显式加 `?p_samples=1`；`p_op=bp* / ext / dragimport` 这些自检
  会自动带上示例宏（作为载体）。
- 新增自检 op `p_op=dragimport`（可配 `p_path=`、`p_dropfirst=1`）：
  程序化派发 `dragover`+`drop` 并断言 rows 末尾 / 顶部多了 `['import', <路径>]`，
  结果写进 `document.title`（配 `--dump-dom` 读）。

### 变更（测试点语义重定义：**两两配对** + 奇偶配色 + 单窗默认 + 试运行 + 落盘持久化）

**1. 执行语义：**两两配对**，跳过配对之间的中间部分**

- 旧版：从"当前选中行之后第一个测试点"跑到"下一个测试点"（需先选中某行）。
- 第一版新版：「从每个测试点执行至下一个测试点或结束」（相邻区间，会全部连起来跑）。
- **最终版（本条目）**：测试点**两两配对** —— 第 1 个是「起点」、第 2 个是「终点」，
  第 3 个是下一个起点……成对区间**两端都执行**，**两对之间的部分被跳过**。
  - 测试点 5 / 19 / 40（1 基行号）→ 执行 **5~19 + 40~末尾**（**跳过 20~39**）；
  - 测试点 5 / 19 / 40 / 60 → 执行 **5~19 + 40~60**（跳过 20~39，且 60 之后不执行）；
  - 只有一个测试点 → 该点到末尾（落单）；
  - **无测试点 → 全量运行当前宏**。
- 区间推导抽成纯函数 `macro_io/testpoints.py::build_segments`，前后端共用同一套语义
  （前端 `webui/modules/editor/testpoint-sync.js::buildSegments`）。
- **区间表示统一为 0 基、左闭右闭** `(start, end)`（`end=None` 表示到末尾），
  切片统一用 `start : end+1`。同步修改三处消费方：
  `macro_io/parser.py`（`run_macro_slice` / `_write_segmented_tmp_macro`）、
  `宏执行框架3.2.py::apply_testpoints_to_script`、`automation/handlers/control.py::_apply_testpoints`。
- 越界/落后的测试点（`>= 总行数`）会被**一致地忽略**：前端配色与区间推导用**同一套过滤**，
  不会出现"颜色编了号但实际没执行"的不一致。
- `format_segments_display` 会追加**跳过提示**：`5~19 + 40~末尾（跳过 20~39）`。

**1b. 测试点奇偶配色（起点浅绿 / 终点橙黄）**

- 配对语义下，两类测试点用不同颜色区分（`webui/modules/editor/bp-visual.js`、`webui/styles.css`）：
  - **奇数序**（第 1、3、5…个）= **起点** → **浅绿**（`--bp-odd-*`）；
  - **偶数序**（第 2、4、6…个）= **终点** → **橙黄**（`--bp-even-*`）。
- **实时联动**：新增/删除任意测试点后，按升序**重算奇偶**并立即换色 ——
  覆盖 `updateBpVisual`（就地刷新）与 `renderViewList`（整表重建）两条路径。
- hover 时**加深**对应色（不再变透明），暗色/亮色主题各自定义。

**1c. 编辑器默认只开 1 个小窗**

- 修复"注册的宏编辑器一进来就摆 3 个空窗"：静态预览 `p_panes` 默认由 `3` 改为 `1`，
  并在 `seedPreviewTabs` 末尾兜底裁剪到 1 个小窗（`p_panes>1` 仅供截图自检临时展开）。
- 新增自检 op `p_op=panes`：把 `states=/dom=/tabs=` 写进 `<title>`（配 `p_diag=1`）。

**2. 按钮改名 + 2 秒倒计时 + 可中止**

- 「测试点运行」→ **「试运行」**（`webui/index.html`）。
- 点击后**等待 2 秒**再执行：按钮显示 `试运行 2s` → `试运行 1s`（橘黄呼吸高亮），
  执行中显示 `运行中…`（`webui/modules/editor/index.js`、`webui/styles.css`）。
- **可中止**：
  - 倒计时期间按 **Esc** → 立即取消启动（捕获阶段监听，优先于其它 Esc 处理）；
  - 已开始执行 → 按**全局中止键**（默认 Esc）打断（引擎 `active_macros` 停止机制）。

**3. 测试点落盘：不影响原宏文件，本机可重复使用**

- 新增 `macro_io/testpoints.py`：测试点存到宏文件**同目录的隐藏伴生文件**
  `.<宏名>.macrotest.json`（`lines` 为 0 基顶层动作行下标）。
- 原宏文件**内容不变**；伴生文件被 `_list_macro_files` 跳过，不会出现在宏列表里；
  设测试点也**不触发"未保存"标记**。
- 「两两配对」后 `lines` 里测试点的**顺序即配对顺序**（升序，第 1/2 个成一对，第 3/4 个成一对…）。
- 前端新增 `webui/modules/editor/testpoint-sync.js`：打开宏时拉取、点行号时去抖写回
  （350ms）、关闭标签时立即落盘。
- 后端新增 `read_testpoints` / `save_testpoints` / `clear_testpoints`
  （`macro_io/parser.py`）；`lines` 为空则删除伴生文件。
- **修复旧版"重开程序测试点就没了"** —— 现在会自动恢复。

**4. 执行器在加载动作前预读测试点**

不止「试运行」按钮，**所有执行路径**都会先读测试点文件，有则只跑必要段：

| 入口 | 位置 |
|---|---|
| 按键触发（预编译/懒加载） | `宏执行框架3.2.py::apply_testpoints_to_script`（带 mtime 缓存） |
| 试运行按钮 | `macro_io/parser.py::run_macro_slice`（支持多区间） |
| 自动化 · 调用宏节点（同步/异步） | `automation/handlers/control.py::_apply_testpoints` |

三者统一打印：`[测试点] 检测到测试点 […] → 仅运行必要的测试部分：5~19 + 40~末尾（跳过 20~39）`。
调用宏节点的 `path` 参数说明里也补了这条提示（`webui/modules/auto/core/nodes.js`）。

**5. 多区间执行实现**

- 单区间：切片写 `.<名字>.__testrun.json` 直接跑（保持原逻辑）。
- 多区间：写「按顺序 `import` 各分段」的组合临时宏（分段与组合宏同目录，
  保证 `import` 相对路径可解析），执行完**立即清理**组合宏与全部分段。
- 无测试点且覆盖全量时**直接跑原文件**，省一次临时文件读写。

**6. 文档**

- 重写 `docs/说明/测试点使用方法.md`：**两两配对**语义（含跳过示例表）、起点浅绿/终点橙黄配色、
  默认单窗、倒计时与中止、伴生文件位置、三条执行路径都会读测试点、实现细节与排查表。

### 变更（测试点入口改版：只保留「点行号」一个入口）

- **删除**动作行左侧原本单独占一列的 `action-bp`（○/●）按钮。它每行都占位、
  又只有顶层行可用，视觉噪声大而功能冷门。
- **唯一入口 = 点行号**：`action-index` 直接承担测试点开关——
  - 未标记：普通行号外观（零噪声）；
  - 已标记：数字**浅橘黄底 + 深色字**，一眼看出哪些行是测试点；
  - 点击行号即**立即**切换（仅顶层动作行可点，子行行号不可点）。
- 双击展开的内联编辑面板**不再有**「设为测试点」按钮，「注释动作 / 恢复动作」按钮
  回到面板右下角原位（`inline-editor.js`）。
- **修复：点击行号后高亮不实时刷新**。原因是 `action-list-render.js` 用
  `export { updateBpVisual } from './bp-visual.js'` 再导出，这只建立"再导出"而
  **不产生本地绑定**，点击回调里调用 `updateBpVisual(...)` 会抛
  `ReferenceError: updateBpVisual is not defined`，异常又打断了后续重绘，
  所以只有重载宏 / 双击（触发整表重建）才看起来"同步上了"。
  现改为顶部 `import { updateBpVisual } from './bp-visual.js'` + `export { updateBpVisual }`。
- **高亮配色改用独立的 `--bp-*` 变量，不再复用 `--warn`**（`--warn` 在亮色主题下是深棕
  `#9a6700`，当背景块很难看）：
  - 暗色主题：`--bp-bg: rgba(255,190,85,.85)` 浅橘黄底 + `--bp-fg: #2a1c06` 近黑字；
  - 亮色主题：`--bp-bg: #ffe0b0` 浅橘黄底 + `--bp-fg: #7a4a00` 深棕字。
- **修复：暗色主题下已标记行号 hover 变透明导致看不清**。原先 hover 规则把背景改成
  近乎透明的 `rgba(255,190,85,.35)`，与深色背景糊在一起；现在已标记项的 hover
  改为**加深**（`--bp-bg-hover`），文字色保持深色，任何状态下都清晰。
- 动作列表网格由 `18px 30px 1fr` 收为 `30px 1fr`，右侧动作文本可视宽度增加。
- 测试点标记仍归属**文档（标签页）**，不改文件内容、不影响脏标记。

### 新增（T1-4 测试点：从测试点运行到下一个测试点）

- 每个顶层动作行左侧可点出**测试点**（●）；标记归属**文档（标签页）**，切换小窗不丢。
  默认不可见，行 hover / 选中时才显现，避免每行都是 ○ 的噪声。
- 新增工具栏按钮 **「测试点运行」**：从"当前选中行所在/之后的第一个测试点"执行到
  "下一个测试点"（没有则到末尾）。
- 后端新增 `run_macro_slice(rel_path, from_index, to_index)`（`macro_io/parser.py`）：
  切出顶层行 → 写到**源文件同目录**的临时宏（保证 `import` 相对路径可解析）→ 交给
  `宏执行框架3.2.py::run_macro_file_once()` 执行 → **加载/编译完成后立即删除临时文件**。
  执行线程注册进 `active_macros`，因此**「停止全部宏 / 全局暂停」对测试运行同样有效**。
- `_list_macro_files` 跳过 `.`/`__` 开头的文件，测试临时宏不会出现在宏列表里。

### 新增（T2-2 ext 指令描述符 + 通用可视化表单）

- `宏执行框架3.2.py` 新增 `EXT_COMMAND_SPECS` / `register_ext_command(spec)` / `list_ext_commands()`；
  `register_ext_handler(name, handler, spec=None)` 支持同时声明描述符。
- **描述符与处理器分离**：插件可只声明描述符（计划中/尚未安装），界面照样能编辑。
- 内置 `ext.echo`（仅打印参数、无副作用）用于**验证 ext 通道**；
  另外注册了 `fps.lock` / `net.set` / `frame.sim` 的**仅描述符**（`planned: true`，`has_handler: false`）。
- 前端新增 `webui/modules/editor/ext-commands.js`：**一份渲染器**驱动所有 ext 指令的参数表单
  （类型 `string / number / bool / enum / slider`）；插件新增指令**无需改前端**。
  动作插入器选 `ext` 时：指令名变成下拉框 + 参数按描述符生成；无描述符时回退为原始参数输入框。

### 新增（T2-3 插件 ext 注册钩子）

- `PluginManager.apply_ext_hooks()`：
  - `manifest.json` 可选 `"ext_commands": [ {描述符} ]` → 只声明描述符；
  - `backend.py` 可选 `def register_ext(api)` → `api.register_handler(name, handler, spec=None)` /
    `api.register_command(spec)`。
  - 可重复调用（幂等）；旧引擎尚未就绪时静默跳过，由 `list_ext_commands` 在引擎就绪后补做。
- 新增桥接 API `list_ext_commands()`（`bridge/plugin_api.py`）。

### 新增（无头截图自检修复 + 诊断开关）

- `tools/shot.sh` **每次使用全新的 Chrome profile**：此前复用 profile 会命中 **HTTP 缓存**，
  截到旧 ES 模块代码（表现为"改动没生效"），排查成本很高。
- `index.html` 新增诊断开关 `?p_diag=1`：把未捕获错误写进 `<title>`，配合 `--dump-dom` 可直接读出
  （本轮就是靠它定位到"模块未导出 `refreshExtForm`"其实是缓存问题）。
- `ext-commands.js` 在加载失败时**不再清空已有缓存**，避免静态预览灌入的描述符被异步失败覆盖。

### 新增（文档）

- `docs/设计/standby长尾优化开关速查.md`：把散落在长文里的实测结论整理成速查表 ——
  **PRIORITY / TIMER 是收益项；MMCSS 单独开在长间隔下 +679% 灾难性劣化，必须与 PRIORITY 同开关**；
  已拒绝的进程 affinity / 2-worker rescue 一并列出。
- `docs/规划/后续高难项说明-T3.md`：T3-2 / T3-4 / T3-5 / T3-6 的「是什么 / 怎么实现 / 有什么用 / 影响与风险」，
  含建议实施顺序与"会不会劣化项目"的判断。
- `docs/规范/交接文档.md`：项目定位、本轮改动、**必须知道的 7 条约定与坑**、自检方法、待办、文件索引。
- `bridge/metadata.py`：`STANDBY_PS_*` 四个开关的提示补上实测数字与 MMCSS 配对警告。

### 新增（无头 Chrome 截图自检 —— 不再需要人工逐条核对）

- 新增 `tools/shot.sh`：用本机 Chrome 的 `--headless=new --screenshot` 对 WebUI 截图，
  无需 pywebview、无需人工核对。用法：`bash tools/shot.sh "<url>" "<out.png>" [w] [h] [budget]`。
- 静态预览新增 **URL 预设参数**（仅无后端时生效）：
  `?p_tab=editor|macro|...`、`?p_panes=1..3`、`?p_sidebar=collapsed`、`?p_topbar=collapsed`、
  `?p_op=reorder-last-first|insert-front|insert-mid`（用于自检小窗排序/插入位置）。
  带 `p_*` 参数时不再弹"静态预览"提示，截图更干净。
- 自检样张输出到 `artifacts/preview/`（如 `12_editor_3panes_h.png`、`14_reorder_last_first.png`）。

### 修复（动作编辑小窗高度 / 滚动）

- **小窗原先会被内容撑开（选中宏后整份宏被"全部打开"）**：`.editor-pane` 固定 `min-height: 260px`
  而 `.editor-panes` 只设了 `max-height`，内容短则塌、长则把整页拉长。
  现改为 `.editor-panes { height: calc(100vh - 245px); }`，小窗按视口高度撑开，
  **每个小窗各自独立滚动条**（`.editor-pane .action-list` 覆盖 `.list` 的 max-height 并自带细滚动条样式）。

### 修复（折叠态 brand-mark 尺寸不一致）

- 折叠侧栏时 `brand-mark` 由 32×32 调整为 **40×40 / 圆角 11px**，与折叠后的 tab 快捷按钮**同高同圆角**。

### 新增（小窗排列：拖动标题栏换位 + 按落点插入新窗）

- **拖动小窗标题栏**即可调整小窗排列位置（`computePaneInsertIndex` 按鼠标横坐标落在哪个窗的左/右半区判定），
  拖动中有 `.dragging` 半透明与 `.reorder-target` 目标高亮。
- **把标签拖到小窗区域新建小窗时，按落点决定新窗位置**（不再一律追加到末尾）。
- 小窗标题栏 `cursor: grab`，`×` 关闭按钮不参与拖动。

### 修复（编辑器批量问题 —— 根因多为"点击后整表重建"）

- **控制台 `action-list-render.js: e.target.closest is not a function`**：拖拽类事件的 `e.target`
  可能是**文本节点**（Chrome 会把拖拽起点报成文字节点）。新增 `elFrom(target)` 统一取最近 `Element`，
  所有 `closest` 调用改走它。
- **双击快捷编辑 / 展开 import / 行内原文编辑全部失效**：点击处理器每次都 `renderViewList()` **整表重建**，
  导致双击的第二次点击落在**新 DOM** 上，`dblclick` 根本不会触发（重命名同理）。
  现在点击只做**就地高亮**（`updateSelectionHighlight`）与**就地收起内联编辑器**
  （`removeInlineEditorInPlace`），不再重建 DOM；`dblclick` 恢复正常。
- **选中动作没有高亮**：高亮规则是 `.list li.active`，而新建小窗的 `<ul>` 只给了 `action-list`、
  **漏了 `list` 类** → 高亮与 hover 都不生效。已补上 `list` 类。
- **双击标签重命名未生效**：除上面的重建问题外，标签点击也会重建标签栏。
  现在 `activateTab` 只做**就地高亮** `syncTabBarActive()`；重命名改为**事件委托**绑定在
  `#editorTabBar` 上（标签栏重建后依然有效）。

### 修复（跨小窗拖拽的落点）

- 原先跨窗格拖拽一律 `view.rows.push(...)`（**只能落到最底部**）。现在按**鼠标所在动作行**计算落点
  （`getDropTargetFromLine`），与同窗拖拽一致，支持插入到指定位置/循环体内；
  并同时高亮目标窗格与目标行，给出落点反馈。

### 调整（小窗行为按需改版）

- **默认只有 1 个小窗**，且**默认不打开任何标签**（标签栏为空时给出提示）。
- 打开/点击标签 → 装入**当前聚焦小窗**（替换其内容），不再自动增加小窗。
- **新增小窗**改为：把**标签页拖到小窗区域**（`card card-panes`）即可新建，最多 3 个。
- **小窗可关闭**：标题栏右侧 `×`（与标题同行）；关掉最后一个会自动补一个空小窗，
  该窗上的标签仍保留在标签栏中，可再次点开或拖出。

### 修复（折叠功能失效 —— 顶栏与侧栏都点不动）

- **根因**：UI 绑定被**重复执行**。`pywebviewready` 会调用 `bootstrap()`，而 `DOMContentLoaded`
  的兜底分支也会绑定同一批按钮，于是同一按钮被 `addEventListener` **两次** →
  点一次触发两次 `classList.toggle`，等于没变（表现为"折叠失效"）。
- 新增 **幂等绑定** `bindOnce(name, fn)`（`app.js`），所有 UI 绑定统一走它，
  并用集合去重。顶栏折叠、侧栏折叠、标签、编辑器、宏绑定、参数、录制、控制台按钮全部生效一次且仅一次。

### 新增（动作编辑小窗：最多 3 个并排，可同时编辑）

- 编辑器重构为 **标签(tab，数量不限) + 小窗(view，最多 3 个)** 两层模型：
  - `state.editorTabs`：文档，持有 `rows`（内容真相源）、保存快照、脏标记；
  - `state.editorViews`：小窗，持有 DOM 与显示/选择/展开/内联编辑状态，并绑定一个 tab。
- **每个小窗内可独立编辑**（选择、loop 展开、双击内联编辑、行内原文编辑、拖拽排序），互不干扰。
- 顶部标签栏**数量不限**；点击某个标签 → 该标签内容装入**当前聚焦小窗**；
  打开新宏时优先放入空窗/新建窗，超过 3 个后替换当前小窗内容。
- **跨小窗拖拽**动作（拖到另一个小窗即搬过去）；聚焦小窗高亮边框；小窗标题显示宏名与未保存 ●。
- 左侧「文件操作 / 动作插入器」与「重新加载 / 保存」作用于**当前聚焦小窗 / 当前标签**。
- 编辑器各子模块（`action-ops` / `action-list-render` / `inline-editor` / `comment-ops`）
  已改为**按视图实例**调用，为并排多窗提供支撑。

### 修复（编辑器报 "Uncaught Error: 未知动作类型"）

- `buildActionFromInputs` 原对未知类型直接 `throw new Error('未知动作类型')`。
  现在**未知类型不再抛错**，而是落为**原文行**（`{__raw: 文本}`），可直接编辑、保存原样写回。
- `fillActionEditorByAction`：遇到未识别指令/原文行时，表单自动切到新增的
  **`custom（自定义原文）`** 类型并回填原文，不再让表单与列表脱节。

### 新增（"自定义"原文行插入 —— 宏编辑器与"调用宏"节点动作编辑器一致）

- 动作类型下拉新增 **`custom（自定义原文）`**：插入后可填任意原始内容——
  合法 JSON 数组则结构化为指令（如 `["ext","fps.lock",30]`），否则原样保留为原文行。
- **"调用宏"节点动作编辑器（`block-editor.js`）逻辑对齐宏编辑器**：
  - 新增 `ext`、`custom` 两种指令，并把 `isRawRow` 判定、`kindOf`、`defaultRow`、
    `_changeKind`、参数渲染全部对齐（原先遇到 `{__raw}` 行会因 `kindOf` 取 `row[0]` 而**退化成一个 wait 行**，内容被污染）；
  - 未识别指令仍保留"原始 JSON"输入框，可直接改写。

### 修复（"宽度调整"占版面）

- 分栏改为**更窄**：拖拽条 6px → 4px，列间距 12px → 6px，
  右侧动作区默认占比提高（`minmax(400px,1.3fr)`），两张卡片更紧凑。

### 新增（附加宏指令 ext —— 命名空间隔离的内联扩展点）

- **新增 `ext` 附加指令语法**：`["ext", "<域>.<动作>", <参数...>]`。用于把"内核不负责、由插件或
  外部工具执行"的动作（帧率切换 / 联网状态 / 帧数模拟…）以内联文本指令写进同一份宏文件。
- **`宏执行框架3.2.py` 新增扩展点**：`register_ext_handler(name, handler)` /
  `unregister_ext_handler` / `list_ext_handlers()` + 模块级 `EXT_HANDLERS` 注册表。
  `compile_macro` 增加 `ext` 分支：命中注册表即执行，未注册则**告警并跳过**（不再静默）。
- **不影响核心时间线（关键约束）**：ext 动作延时恒为 `0.0`，且**不参与随机延迟修正
  （`calc_adjusted_delay_seconds`）与误差补偿**（PI / 前馈控制器对 `ext` 直接返回 0），
  因此插入任意条 ext 都不会位移 `kd/ku/md/mu` 等核心动作的时间线。
- **不再静默丢弃未知指令**：`compile_macro` 遇到完全无法识别的指令会告警一次
  （原文由 parser 层保留，可在编辑器修复）。

### 新增（未识别行"原文保留"，杜绝保存丢数据）

- `macro_io/parser.py`：`load_macro_rows_with_notes` 对**解析失败**或**顶层非数组**的行，
  不再 `continue` 丢弃，改为保留 `{"__raw": "<原文>"}`；`save_macro_rows_with_notes`
  原样写回（自动去掉原文残留的行尾逗号后统一补逗号）。往返一致，内容不丢。
- 前端 `action-model.js` 新增 `isRawRow` / `makeRawRow`；`normalizeMacroRows` 不再过滤掉原文行；
  `formatActionLabel` 对原文行显示"⚠ 原文（未识别）：…"。
- 前端 `inline-editor.js` 新增原文行编辑器：双击未识别行 → 直接编辑原始文本 → 应用修改。

### 新增（宏编辑页多标签 + 可拖拽分栏）

- **多标签（最多 3 个）**：从宏文件夹点击文件即在新标签打开（已打开则激活）。支持切换、关闭
  （有未保存修改会二次确认）、**双击标签名重命名（改文件名，走 `rename_macro`）**、
  **跨标签拖拽动作**、未保存脏标记（●）。
  存储：`state.editorTabs` / `activeEditorTabId`。活动标签的 `rows` 与 `state.editorRows`
  是**同一引用**，其余编辑模块无需改动。
- **重新加载 / 保存仅作用于当前活动标签**（原为全局唯一文档）。
- **节点编辑按钮改按活动标签**：新建→新标签打开；删除/移动/重命名→作用当前标签并同步标签栏。
- **可拖拽分栏**：新增 `webui/modules/layout-resize.js`，在宏编辑页 2 列网格中间插入竖直拖拽条，
  拖动时左右卡片联动收缩，比例持久化到 localStorage，双击拖拽条恢复默认。

### 修复（"调用宏"节点动作编辑器读取失败 —— 能存不能读）

- **根因**：`block-editor.js` 检查 `res.data.rows`，而 `read_macro` 返回的是**扁平结构**
  `{ok, path, rows}`（`core/response.ok`），`res.data` 恒为 `undefined` → 被判为"读取失败：未知错误"；
  保存只校验 `res.ok` 故一直正常。已改为读取 `res.rows`。

### 修复（宏编辑器动作类型补全）

- 宏编辑页 `#actionType` 与 `ACTION_FORM_DEFAULTS/UI` **原先缺失 `move_to` 与 `scroll`**
  （这两类动作只能以原始 JSON 显示、无法可视化编辑）。现补全：
  `move_to` → 目标坐标(X,Y) + 时长；`scroll` → 滚动量。`normalizeAction` / `formatActionLabel` /
  内联编辑器同步适配。
- 新增 `ext（附加指令）` 动作类型与参数编辑（参数支持空格分隔或 JSON 数组）。

### 新增（侧栏折叠 + 图标化快捷按钮）

- **点击 `brand-mark` 折叠/展开左侧 sidebar**（状态持久化到 localStorage）。
- 折叠后各 **tab 按钮**与 **sidebar-foot 按钮**收窄为**小型快捷按钮**（仅图标），
  保留原有 `.active` / `primary` / `pause-active` 等状态配色，功能照常可用；`brand-mark` 同步缩小。
- 为 8 个 tab 与 3 个底部功能按钮设计**内置 SVG 图标**（不依赖 FontAwesome CDN，
  离线可用；原本 `index.html` 引用的 `fa-solid` 图标类实际未加载任何图标资源）。
- `dashboard.js` / `macro-bind.js` 改为更新按钮内 `.btn-label` 文本，避免 `textContent`
  覆盖掉图标。

### 修复（顶栏折叠态仍偏高）

- `.topbar.collapsed` 由 `padding:4px 36px 4px 10px; min-height:30px` 收紧为
  `padding:0 28px 0 8px; min-height:18px`，折叠按钮同步缩小（22→18px）。

### 修复（自动化节点 `target_task` 下拉误导）

- `target_task` 的 `nodeRef` 原先同时列出 `调用宏(异步)` 与**同步阻塞**的 `执行子脚本`，
  但后者不注册进 `TaskPool`，`停止/暂停指定任务` 对其无效。现仅保留
  `script_block/call_script_async`。

### 新增回归测试

- `automation/tests/test_ext_and_raw_rows.py` —— 原文行保留与往返、ext 注册/未注册/零延时。
  运行：`python -m automation.tests.test_ext_and_raw_rows`

### 新增（静态预览）

- 无 pywebview 环境时（例如直接用浏览器打开 `webui/index.html`）也会绑定纯前端交互
  （侧栏折叠、顶栏折叠、标签栏、分栏拖拽）并以示例标签填充编辑页，便于纯 UI 预览与设计评审。

### 新增（真 DXGI 截图 —— 不再依赖 comtypes 的 type library）

- **新增 `automation/detection/dxgi_duplication.py`**：用**纯 ctypes 按虚表调用**实现真正的
  DXGI Desktop Duplication（`CreateDXGIFactory1 → EnumAdapters1 → EnumOutputs →
  QI(IDXGIOutput1) → DuplicateOutput`；`D3D11CreateDevice → CreateTexture2D(staging)`；
  `AcquireNextFrame → QI(ID3D11Texture2D) → CopyResource → Map/Unmap → ReleaseFrame`）。
  DXGI/D3D11 的 type library 不属于标准 Windows 组件，comtypes 路线必然拿到
  `TYPE_E_CANTLOADLIBRARY`，因此此前"DXGI 截图源"实际一直是**每帧一次全屏 BitBlt**
  （窗口化可用，独占全屏只能取到黑屏）。现在无需任何 type library。
- **启动自检**：`_selftest_pipeline()` 用一张已知图案的小纹理实测
  「建纹理 → CopyResource → Map 读回」整条通路，只有内容能正确搬回才启用原生 DXGI ——
  避免"DuplicateOutput 成功、取帧也返回 S_OK 但帧恒为全零（画面全黑）"的机器上
  让所有检测节点看到全黑画面（那比回退 BitBlt 更糟）。不通过则打印明确警告并回退 BitBlt。
- 设备改为**绑定到拥有该输出的适配器**（`pAdapter` + `DriverType=UNKNOWN`）：混合显卡下
  用默认适配器会出现 `DuplicateOutput` 成功但 `AcquireNextFrame` 永远超时。
- `automation/detection/dxgi_capture.py`：comtypes 不可用时先尝试原生 DXGI，再退 BitBlt。

### 修复（宏绑核 `OverflowError: int too long to convert`）

- **根因**：`GetCurrentThread` 被声明为 `restype=HANDLE`（返回 64 位 `0xFFFF...FFFE`），
  而 `SetThreadAffinityMask` **没有声明 argtypes**，ctypes 按 32 位 int 传参 →
  `argument 1: OverflowError`。即使不报错，句柄被截断后该调用也会返回 0 失败，
  而旧代码不检查返回值，日志照样打印"→ CPU n"——**绑核一直是坏的**。
- 补声明 `SetThreadAffinityMask` / `GetProcessAffinityMask`（`DWORD_PTR` 用 `c_size_t`）。
- `set_thread_affinity()` 改为**返回 bool**：索引非法 / 不在进程允许的核集合内 / 系统调用失败
  → `False`（同一警告只打印一次），调用方据此区分"已绑核 / 绑定失败"。
- `clear_thread_affinity()` 改为恢复**进程亲和掩码**，而不是 `(1<<cpu_count)-1`。

### 修复（浅色主题顶栏状态条布局）

- `.status-grid` 从固定 `repeat(4, …)` 网格改为 `flex + wrap`：**窗口够宽一行放 6 枚状态块，
  变窄自动折行**（原来固定 4 列、6 块必然折两行且不随窗口变化）。
- `.pill` 改单行胶囊（标签 11px + 数值 13px、内边距 4px 11px）：顶栏高度约 140px → **约 43px**。
- 顶栏右侧留出 36px 给折叠按钮（原按钮会压在最后一枚状态块上）；折叠按钮垂直居中，
  折叠态加 `min-height` 避免退化成几像素细条。

### 修复（插件「防跳秒」常见不触发 —— 根因：坐标退化）

- **失效窗口句柄 / 窗口最小化会让检测区域变成零面积。** `mode=relative` 时，
  `hwnd` 失效（游戏重启后变量里残留旧句柄）→ `GetClientRect` 返回 `(0,0,0,0)`；
  窗口最小化 → `ClientToScreen` 返回 `(-32000,-32000)`。换算后黑屏/亮屏/点击区域**全部为
  零面积**：黑屏/亮屏检测恒为 `False`，点击区域 `rx<=mx<=rx+rw` 恒不成立 —— 表现为
  **插件完全不触发且无任何日志**（外置脚本用屏幕绝对坐标，故不受影响）。
- 现在 `_resolve_region()` 做三级兜底：正常解析 → 退化时按**屏幕尺寸**换算（等价外置脚本
  绝对方案）→ 仍不可用则把框选值当**屏幕绝对像素**（兼容"切换模式后未重新框选"）；
  全部失败时**立即报错返回**，不再静默空转。句柄另经 `IsWindow` + `IsIconic` 校验。
- 已排除"坐标偏"与"全屏截图 vs 区域截图"两种猜测：实测两者内容一致（差异仅来自画面变化）。

### 修复（亮屏检测超时 / 恢复帧率）

- 亮屏超时补发 RTSS 恢复键**原本已有**；本次强化为：截图通道连续失败（≈0.5s）时
  **立即按超时处理并恢复帧率**（原先最多白等满 `bright_timeout`，期间游戏一直锁帧）。
- 统一恢复路径：亮屏确认 / 亮屏超时 / 截图失效 / 停止 / 异常，**每一次锁帧都必有一次恢复**。

### 修复（DXGI / 截图源）

- **真 Desktop Duplication 不可用时不再含糊**：`comtypes.gen` 缺 `DXGI`/`D3D11`、
  `GetModule` 报 `TYPE_E_CANTLOADLIBRARY` 时会退化为"全屏 BitBlt"（独占全屏只能取黑屏），
  现打出明确提示。新增插件参数「自带DXGI采集」（默认开）：无「截图源」节点时插件自建全屏采集，
  不再依赖"截图源是否启用"。
- **DXGI 取帧缺陷修复**：原用 `MAP_FLAG_DO_NOT_WAIT` 映射上一帧且不校验 `Map` 的 HRESULT、
  失败时不 `Unmap`，导致经常取不到新帧/拿到陈旧帧。改为阻塞 `Map` + 校验 HRESULT +
  `finally` 保证 `Unmap`（与外置脚本一致，每帧新鲜有效）。
- **回退模式限速**：实测全屏 BitBlt ≈19ms/帧，回退模式下按默认 60fps 会占用 >100% 单核，
  现把回退模式运行帧率上限压到 20fps（不改变用户请求值，避免反复重启采集）。

### 修复（「选择窗口」提示「未找到可见窗口」）

- 后端枚举实测正常（17~18 个窗口，<1ms），失败面在调用链异常/序列化/时序。加固
  `get_window_list`：回调所有分支 `return True`、句柄改用 `c_void_p`（避免 32 位截断）、
  清洗标题中的孤立代理字符（避免 `json.dumps` 抛错导致整个接口失败）、结果为空时放宽重试一次。
- 前端 `browseWindowList` / `browseWindowTitle`：失败或为空时**自动重试 2 次（150ms）**
  （等价把用户"点开别的窗口再点回来"的绕行办法自动化），仍失败则弹出**手动填写句柄/标题**兜底。

### 新增回归测试

- `plugins/anti_jump/test_backend.py` —— 坐标退化兜底 +「每一次锁帧必有对应恢复」六个流程场景。
  运行：`python plugins/anti_jump/test_backend.py`

---

## [v3.3.2] - 2026-10-05

### 新增

- **宽松 JSON 解析器 `lenient_json.py`** —— 容忍宏文件里 `//` `/* */` 注释、
  **动作结尾多余的逗号**、**两条动作之间漏写的逗号**（含 loop 内最后一条子动作）。
  只覆盖 JSON 子集（数组/对象/字符串/数字/布尔/null），合法 JSON 的解析结果与标准解析完全一致。

### 修复（宏加载/编辑的逗号兼容）

- **宏执行**：`load_macro_recursive` 原用 `remove_comments + json.loads`，用户手工编辑
  产生的"结尾多逗号 / 少逗号"会让整份宏加载失败。改为宽松解析。
- **宏编辑器读取**：`macro_io.parser._tokenize_macro_top_level` 在两条动作之间漏写逗号时
  会把相邻动作**合并成一个 token**（随后解析失败被静默丢弃）。改为"顶层值配对闭合即结束本 token"，
  并改用宽松解析；注释仍按原有行为保留为 `note` 行。读写 round-trip 稳定。
- **导入/导出**：`macro_converter._load_json_with_comments` / `_parse_jsonc_str` /
  格式探测探针均改用宽松解析。
- **轨迹化简工具**：`recorder.simplify_tool.load_macro` 改用宽松解析。

### 修复（"调用宏"节点的动作编辑模块）

- 旧 `AutomationBlockEditor` 读写的是 `node.properties.actions` —— 该属性既不在节点定义里，
  执行器也**从不读取**（执行读的是 `path` 指向的宏文件），因此永远是空列表；
  且其指令集（`left_click` / `key_press` …）与**真实宏指令**（`kd`/`ku`/`md`/`mu`/`view`/
  `move_to`/`scroll`/`wait`/`loop`/`import`/`note`）完全不一致。
- 现已重写：**直接读取/写回节点 `path` 指向的 .json 宏文件**（`read_macro` / `save_macro`），
  使用真实宏指令集做可视化增删改与排序，支持 **loop 嵌套子动作**、毫秒/帧延迟（`2f`）、
  按键名补全、注释(note)编辑；保存后写回宏文件（脚本编译缓存按 mtime 失效，立即生效）。

### 说明（"调用宏(异步)"随流程图结束而终止 —— 属既定设计，未修改）

- 反馈过"异步节点不执行宏"。核查后确认：这是**流程到达结束节点即终止全部**的既定设计
  （`flow/end` 会 `stop_event.set()` + `task_pool.stop_all()`，`execute_graph` 收尾同样 `stop_all()`），
  节点本身执行正常。**曾按"缺陷"改动过该逻辑（结束节点不再停任务 + 收尾等待异步完成），已回退**，
  保持原设计不变。
- 因此：若流程图在启动异步宏后很快走到结束节点，后台异步宏会被立即终止 —— 这是预期行为。
  如需异步宏真正跑完，流程图应在异步宏执行期间保持运行（例如用「条件循环 / 等待条件」占住主流程，
  或用「动作控制 → 暂停指定任务 / 恢复指定任务」等显式控制），而不是让主流程直接走到结束。

### 新增回归测试

- `automation/tests/test_lenient_macro_json.py` —— 5 项：逗号问题容忍、合法 JSON 结果一致、
  macro_io 读取与 round-trip、化简工具读取、导入导出读取。运行：
  `python -m automation.tests.test_lenient_macro_json`

---

## [v3.3.1] - 2026-10-05

### 用户体验改造：状态机 / 序列检测（面向用户层重做）

- **`序列检测` 更名为 `多条件检测`** —— 原名暗示"按顺序检测"，实际语义是
  "所有条件同时满足才放行"（AND 门闸），名实不符是最大困惑源。现更名并在描述里写清语义。
- **状态机 `states` 改为可视化「阶段列表」编辑器** —— 不再手写 `待机→攻击→冷却`，
  改为可添加/删除/上下移动的列表；节点内仍以只读文本显示执行顺序。
- **`fail_state` 改为「失败回退阶段」下拉框** —— 从阶段列表中选择，不再手填阶段名；
  若当前值不在阶段列表中，面板直接给出橙色提示（原先会被运行时静默忽略）。
- 存储格式保持不变（仍是 `→` 连接的字符串），旧脚本、后端、图序列化完全兼容。

### 修复（状态机 / 多条件检测）

- **状态机未连接 cond 时无限死等** —— 旧实现 `cond` 为空时 `cond_val=None`，
  进入永久 sleep 轮询（表现为"卡死"）。现在明确报错并直接放行 `done`。
- **状态机 cond 为假时忙等 100% CPU** —— 旧实现在 `fail_state` 分支不 sleep，
  紧循环重跑检测节点抢 CPU（违反"不抢占游戏 CPU"约束）。现在等待类分支一律
  `precise_sleep(poll_interval)`；实测等待 0.5s 的 CPU 占用比 ≈ 6%（此前接近满载）。
- **状态机新增单阶段超时 `stage_timeout_ms`** —— 某阶段一直等不到 cond 为真时，
  可按超时=失败处理（回退/前进），避免无出口的等待。
- **状态机失败语义理顺** —— `fail_state` 留空时，cond 为假改为"停在当前阶段等待"
  （原为"失败也强制前进"，与直觉相反）；填了 `fail_state` 则回退到该阶段。
- **`fail_state` 填错不再静默** —— 名字不在阶段列表时给出告警日志（运行时）与面板提示。
- **多条件检测未接 cond 时立即 fail** —— 旧实现会白等到最大重试次数耗尽（默认约 10 秒）；
  现在立即报错走 `fail`。
- **多条件检测新增 `timeout_ms`** —— 直接以"总超时"表达最长等待，不再只能靠
  `max_retries × poll_interval` 换算。

### 参数与 UI 一致性

- 两个节点的全部参数补齐独立 `label` 与通俗 `description`（此前后端不提供 label，
  前端会退化为把 description 当 label 显示）；新增 `stage_list` / `stage_ref`
  两种参数渲染类型（`property/renderers.js`、`core/utils.js` 内联显示、
  `property/events.js` 绑定）。

### 新增回归测试

- `automation/tests/test_control_nodes.py` —— 8 项，覆盖：状态机未接 cond 不死等、
  顺序推进、等待时不忙等（CPU 占用比断言）、阶段超时、失败回退；
  多条件检测未接 cond 快速失败、全真 pass、关闭重试立即 fail、timeout_ms 生效。
  运行：`python -m automation.tests.test_control_nodes`

### 遗留（未改，供后续决策）

- `调用宏(异步)` 被"动作控制→停止指定任务"终止后，`TaskPool` worker 会把状态
  无条件覆写回 `completed`（`automation/engine.py`），导致走"完成"分支而非"中断"分支。
- `动作控制` / 监视器的 `target_task` 下拉把同步阻塞的 `执行子脚本` 也列为可选项，
  但该节点不注册进 `TaskPool`，`stop_task/pause_task` 对它无效。
- ESC（旧引擎 `STOP_MACRO_KEY`）无法终止"调用宏"节点启动的子宏（两套监听互不相通）。

---

## [v3.3.0] - 2026-10-05

### 新增功能

- **精度/占用档位（Precision Profile）** — 统一入口 `PRECISION_PROFILE`，
  一键联动 15 项参数：`latency_first`(延迟优先) / `balanced`(均衡) / `cpu_saver`(低占用) / `custom`(自定义)。
  新增 `core/precision_profile.py`
- **进程优先级档位化且可恢复** — 新增 `PROCESS_PRIORITY_TIER`、`set/restore_process_priority()`，
  解决此前进程被抬到 HIGH_PRIORITY_CLASS 后永不恢复、持续抢占游戏 CPU 的问题
- **共享帧缓存** — 同一循环迭代内多个检测节点复用一次截图（实测 5 次全屏检测 91.3ms → 15.9ms）
- **热键冲突检测** — 新增 `get_hotkey_conflicts()` API，可报出 F8 三方冲突、F7/F10 双方冲突
- 新增 `automation/tests/test_engine_realtime.py` 回归测试（6 项）
- 新增 `docs/规划/项目需求与持续开发目标.md`

### 修复（Critical）

- `goto` 循环只能执行一圈（跳转时仅重置目标节点，中间节点仍带 executed 标记）
- `goto` 循环导致递归栈随圈数线性增长，约 500 圈后 RecursionError
  改为 `_GotoSignal` 解栈 + 顶层 trampoline，2000 圈无溢出
- 检测结果默认 100ms 陈旧缓存且跨循环迭代永不失效 → 默认改为 `disabled`，循环迭代强制失效
- DXGI `_pool_desc_key` 应为 `_staging_desc_key`，导致硬件采集 100% 不可用并静默回退 BitBlt
- 前端调用不存在的 `get_node_defs`（正确名 `get_node_definitions`）→ 插件重载后节点定义永不刷新
- 保存对话框返回值取 `result[0]` → 宏导出路径变成单个字符（如 "C"）
- 配置非原子写 + 损坏时被默认值静默覆盖 → 原子替换 + 隔离 `.corrupt-*.bak` 备份
- 中止宏后普通按键与鼠标中键卡死 → 新增按下跟踪 `release_tracked_inputs()`
- `move_to` 从屏幕原点 (0,0) 插值 → 改为从当前光标位置插值（原会导致视角瞬移）

### 修复（性能 / High）

- `_execute_flow` 每次转移 O(M) 全量扫 `check_results`（死代码）→ 300 节点链 0.91ms，与规模解耦
- `_reset_body_nodes` O(M×B) 嵌套扫描 → 降为 O(M)
- 检测缓存判定移到截图之前（原先先付 13.7ms 截图再丢弃）
- `frame_diff` 固定阈值 2.0 在大区域+小目标场景永久漏检 → 改为按 ROI 面积自适应
- 分支绑核 `4 + index` 在 4/6 核机器越界 → 按实际 CPU 拓扑倒序分配
- 监视器暂停期间仍全速截图/OCR → 暂停时停止检测

### 修复（Medium）

- 分支被取消后状态被覆写为 `completed`（可导致 Join 提前放行、被取消分支"赢得" Race）
- `loop_while`/`wait_cond`/`seq_check`/`state_machine` 不响应分支取消信号
- `CaptureManager` 无锁，并发迭代会抛 `Set changed size during iteration` → 加 RLock
- OCR 缓存命中时原地修改并返回同一 dict → 返回副本

### 修复 / 完善（参数与 UI 一致性）

- **共享帧缓存对「阻塞轮询检测」的副作用** —— 持续等待（wait=true）的检测节点
  以及监视器，此前可能连续命中同一帧导致"实时检测"退化为"盯旧画面"。
  现在轮询每轮调用 `_invalidate_frame()` 强制取新帧；共享帧缓存只服务于
  「同一轮遍历里多个检测节点复用一次截图」。新增回归用例实测：
  未作废 8 轮看到旧帧 7 次 → 每轮作废后 0 次
- **参数页枚举中文化** —— `bridge/metadata.py` 为全部枚举参数补充 `display_names`，
  参数行下发给前端，下拉框显示「延迟优先(最低延迟/占用高) (latency_first)」而非裸英文串
- **「快捷键速查」按真实配置渲染** —— 原为硬编码 F8/ESC/F6/F7/F11，
  与实际配置（编辑器运行=F1、暂停=F7、停止=F8、全屏=F10）严重不符且无视冲突。
  改为读取 `get_hotkey_conflicts().flat` 渲染，并高亮标注冲突按键
- **热键冲突检测上线 UI** —— 全局参数页新增「热键冲突检测」按钮与结果面板；
  `get_hotkey_conflicts()` 增补 `flat` 扁平绑定清单
- **顶栏常显引擎状态** —— 新增「精度档位」「Standby 引擎」两枚状态指示
  （新增 `get_engine_summary()`）。Standby 开关开着但 native 扩展未加载时会高亮告警，
  避免用户误以为在用高精度引擎
- **前端兜底节点定义对齐后端** —— `webui/modules/auto/core/nodes.js` 中
  `cache_strategy` 默认值 `time_interval` → `disabled`（3 处），
  消除静态预览/API 异常时注入陈旧缓存的隐患
- **「功能一览」补充新能力条目**（精度/占用档位、热键冲突检测）

---

## [v3.2.0] - 2026-06-28

### 新增功能

- 项目正式迁移至 GitHub 私有仓库，支持多人协同开发
- 完善项目文档与贡献指南

---

## [v2.8.0] - 2026-05-10

### 新增功能

- 启动时显示版本号、Python 版本、平台信息 Banner
- `health` API 返回完整环境信息（Python/平台/pywebview/OpenCV/NumPy/ONNX Runtime 版本）
- 额外功能页新增「快捷键速查」卡片，分类展示全局/编辑器/录制热键
- 版权信息页版本号改为从 API 动态获取
- `kbd` 标签样式支持（快捷键展示）

### 改进

- 自动化编辑器节点系统完善（8 期审查全部通过）
- 图片匹配帧差缓存策略已实现
- 编译缓存、轮询间隔可配置等待办功能已全部完成
- goto 在分支内的已知缺陷已修复
- 监视器分支中 goto 编译期警告机制已实现

---

## [v1.0.0] - 2026-04-27

### 首发版本

欢迎使用 MacroDriver WebUI！这是项目的首个正式版本。

### 新增功能

#### 核心功能

- 可视化宏编辑器 - 图形化编辑界面，支持拖拽式节点操作
- 3D 宏录制系统 - 支持按键与轨迹同步录制
- 轨迹化简工具 - Ramer-Douglas-Peucker 算法压缩轨迹
- 双输入驱动模式 - SendInput（兼容模式）与 Interception（精准模式）

#### 执行引擎

- 高精度执行 - 单宏微秒级延时控制，OCR识别毫秒级
- PI 延时补偿 - PI 控制器 + 前馈算法补偿系统延迟
- PID Boost - 执行时自动提升进程优先级
- CPU 核心绑定 - 支持绑定指定 CPU 核心执行宏

#### 用户界面

- 实时控制台 - 后端日志实时推送至 WebUI
- 热键系统 - F5 运行 / F6 暂停 / F7 停止
- 参数配置面板 - JSON 统一管理所有运行时参数
- 宏管理 - 宏的导入、导出、编辑、删除

#### 检测能力

- 图像检测 - 基于 OpenCV 的图像匹配
- 颜色检测 - 屏幕指定坐标颜色识别
- OCR 识别 - 基于 RapidOCR 的文字识别

### 技术特性

- Python 3.10+ 后端核心
- pywebview 5.1 桌面窗口框架
- 原生 JavaScript 前端（无框架依赖）
- 模块化 Mixin 架构 - 8 个功能 Mixin 便于扩展
- Interception 驱动 - 底层键盘鼠标模拟

### 包含模块

| 模块            | 说明               |
| --------------- | ------------------ |
| `bridge/`     | WebUI API 桥接层   |
| `automation/` | 宏执行引擎与编译器 |
| `engine/`     | 底层输入控制       |
| `recorder/`   | 宏录制与轨迹处理   |
| `macro_io/`   | 宏文件解析         |
| `core/`       | 公共基础服务       |

### 快速启动

1. 安装 Python 依赖：`pip install -r bin/requirements.txt`
2. 安装 Interception 驱动（管理员权限）
3. 运行：`python webui_app.py`

---

**注意**：此为 Windows 专用项目，需要 Windows 10/11 系统。
