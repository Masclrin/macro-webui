# 贡献指南

感谢你关注 MacroDriver WebUI！欢迎提交 Issue 与 Pull Request 参与共建。

---

## 开发环境

```bash
git clone https://github.com/Masclrin/macro-webui.git
cd macro-webui
pip install -r bin/requirements.txt
python webui_app.py
```

- 运行环境：Windows 10/11 (64-bit)，Python 3.10+（建议 3.12 ~ 3.13）
- 前端为原生 JS/HTML/CSS，修改后刷新窗口即可，无需构建
- 回归测试：`python -m unittest discover -s automation/tests -p "test_*.py"`

---

## Git 提交规范

本项目使用 **Angular 规范** 格式化提交信息。

| 类型 | 说明 | 示例 |
| --- | --- | --- |
| `feat:` | 新功能 | `feat: 添加宏批量导入功能` |
| `fix:` | Bug 修复 | `fix: 修复录制时轨迹丢失问题` |
| `docs:` | 文档更新 | `docs: 更新 README 安装说明` |
| `style:` | 代码格式（不影响功能） | `style: 格式化前端 JS 代码` |
| `refactor:` | 重构（不影响功能） | `refactor: 重构自动化编译器` |
| `perf:` | 性能优化 | `perf: 优化延时补偿算法` |
| `test:` | 测试相关 | `test: 添加编译器单元测试` |
| `chore:` | 构建/工具/依赖 | `chore: 更新 requirements.txt` |

提交格式要求：

- 使用中文描述（简体），标题不超过 50 字，标题后不加句号
- 描述与标题之间空一行，说明 **what** 和 **why**

---

## 分支与 Pull Request 流程

1. Fork 本仓库并克隆到本地
2. 从 `main` 创建功能分支：`git checkout -b feature/your-feature`
3. 提交改动并推送到你的 fork
4. 向上游 `main` 发起 Pull Request，并填写 PR 模板

PR 检查清单：

- [ ] 已在本地运行并通过相关测试
- [ ] 遵循现有代码风格与项目结构（单文件职责单一，不堆砌巨型文件）
- [ ] 提交信息符合规范
- [ ] 如改变了行为，已同步更新文档与 `CHANGELOG.md`

---

## 关于宏文件

- `宏/`、`自动化脚本/`、`webui_param_config.json` 属于**用户本地数据**，已在 `.gitignore` 中忽略，提交 PR 时请勿包含
- 本仓库 `examples/macros/` 仅保留少量示例宏；大量具体宏请提交到 [alice9716/GIMacros](https://github.com/alice9716/GIMacros)

---

## 发现 Bug？

请提交 Issue 并尽量包含：

- 清晰的标题与复现步骤
- 预期行为 vs 实际行为
- 操作系统版本、Python 版本、软件版本
- 相关日志（控制台输出）或截图

---

## 安全与隐私

请勿在 Issue / PR 中粘贴个人路径、账号、密钥或聊天记录。敏感信息处理方式见 [SECURITY.md](SECURITY.md)。
