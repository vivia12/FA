# 贡献指南

感谢参与本项目！这是一个「零第三方依赖」的本地资金分析系统：后端为 Python 标准库
（`http.server` + `sqlite3` + `csv`），前端为原生 ES Module，无构建步骤。

## 环境准备

- Python 3.10+（`openpyxl` 仅 Excel 导入/导出需要，见 `requirements.txt`）
- 无需其它依赖，无需构建前端

```bash
git clone <仓库地址>
cd 资金分析
python app/server.py --port 8765 --seed-demo
# 浏览器打开 http://127.0.0.1:8765
```

Windows 也可直接双击 `start.bat`。

## 提交规范

- 一个提交只做一件事，提交信息用「动词 + 对象」的简洁中文，例如
  `fix(imports): 修复单边银行流水方向推断`、`feat(analytics): 新增开户测卡算法`。
- 不要提交运行期数据：`data/` 已被 `.gitignore` 排除（含数据库、上传文件、导出文件）。
  如确需提供样例数据，请放入 `samples/`（仅限合成数据，禁止真实个人信息）。
- 涉及 `app/schema.sql` 的改动请同步更新 `db.py` 的 `_MIGRATIONS`（已有旧库需要平滑升级）。

## 测试

```bash
python tests/test_analytics.py     # 单元测试（无需服务）
python tests/smoke.py              # 本地算法冒烟

# 以下端到端测试需先启动服务：
python app/server.py --port 8765 --seed-demo
python tests/test_import.py
python tests/test_import_wechat.py
python tests/test_workbench.py
python tests/test_graph.py
python tests/test_analysis_features.py
python tests/http_smoke.py
```

提交 PR 前请确保上述测试通过。

## 分支策略

- 从 `main` 拉取最新代码，为每个改动新建功能分支（如 `feat/xxx`、`fix/xxx`）。
- 完成后提交 Pull Request，并在描述里说明改动点与测试情况。

