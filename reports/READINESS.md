# 可用性与发布验收

结论：**可运行引擎、CLI 与 Skill 已实现，通过自动化测试、离线示例检查、打包安装验证、PubChem 小规模真实查询和 GitHub Actions CI；已通过 SSH 推送到 GitHub（<https://github.com/KeGong-XKK/organic-electrode-agent>）。** 真实 Gaussian 端到端实算与真实集群/扫描版 PDF 仍需在使用者实际环境验证。本次检查未连接计算服务器、未提交 Gaussian。

## 实测结果（2026-12-24）

| 检查 | 结果 | 证据/范围 |
| --- | --- | --- |
| 自动化测试 | 53/53 通过 | `python -m pytest -q`；覆盖化学构建、Gaussian 日志解析、四分支主动学习模拟闭环、配置/环境、PubChem 模拟、文献抽取、执行脚本、CLI |
| 离线示例检查 | 通过 | `python scripts/validate_design.py`：10 份示例/环境文件，0 错误；含 Markdown 本地链接检查 |
| 从源码安装 | 通过 | `python -m pip install --no-deps --no-build-isolation --target <tmp> .` 成功；`python -m organic_electrode capabilities` 输出正确；`pyproject.toml` 声明 `oea` console script |
| 包安装后的入口 | 通过 | 临时安装目标中 `organic_electrode` 可导入，`cli.main(["capabilities"])` 返回 0；CLI 计划测试通过 |
| PubChem 真实小规模查询 | 通过 | 名称解析 NTCDA（CID 6678→1 条有效结构）；`aromatic_primary_diamine` 类别前 100 条中筛出 3 条有效二胺；`cyclic_dianhydride` 前 100 条中筛出 2 条有效二酐；8 次请求 |
| 候选多样性选择 | 通过 | PubChem 结果多于目标数量时按 Murcko 骨架覆盖 + Morgan 指纹最大最小 Tanimoto 距离选择；真实小规模查询选 5 个覆盖 5 个不同骨架；用户 SMILES 清单保持原顺序（`tests/test_discovery.py`） |
| 类查询修正 | 通过 | 旧 `N.N`/`C(=O)OC(=O)...` SMILES 查询特异性低；已改为 SMARTS 不连通分量查询并本地严格校验（`tests/test_discovery.py` 覆盖） |
| 模拟器端到端主动学习 | 通过 | `tests/test_pipeline.py`：四分支共享 DFT、去重、resume、`submission_unknown` 阻塞重试、`prepare_only` 阻止提交、终态失败不阻塞并进入拒绝报告 |
| Gaussian 日志验收 | 通过（合成日志） | 正常终止 G16/G09、route/标题/电荷/原子/元素/几何/轨道、截断、步数超限恢复（`tests/test_parser.py`） |
| 真实 Gaussian 计算 | 未验证 | 仓库/CI 环境无 Gaussian 许可与可执行文件；需使用者填写环境、`oea doctor` 通过后小样本试算 |
| 文献解析 | 已测文本抽取 | `tests/test_literature.py`：页级文本、候选值/冲突、缺失文件、DOI 未取得全文；真实扫描 PDF/SI 需人工/视觉复核 |
| 许可证与 CI | 已补齐 | `LICENSE`（MIT）、`.github/workflows/tests.yml`（Ubuntu/Windows × Python 3.10/3.12） |
| Git 仓库/远端 | 已推送 | 仓库 <https://github.com/KeGong-XKK/organic-electrode-agent>（public），SSH 远端 `git@github.com:KeGong-XKK/organic-electrode-agent.git`，分支 `main`；50 个文件 |
| GitHub Actions CI | 4/4 通过 | Ubuntu/Windows × Python 3.10/3.12：安装、`validate_design.py`、pytest、`oea capabilities` 全部成功（run 51531392770） |

配置与自动检查摘要见 [design-check-results.json](design-check-results.json)。

## 发布前仍需使用者完成的人工步骤

1. 在干净环境执行 `pip install .` 并确认 `oea capabilities`。
2. 用 `examples/minimal-auto.json` 跑通 `oea plan/discover/build/prepare`，检查拒绝记录与 `resolution-report.json`。
3. 填写自己的本机或服务器环境文件，`oea doctor --environment ...` 通过后，把任务 `execution.mode` 改为 `execute`，在预算内做小规模真实 Gaussian 试算。
4. 用真实 Gaussian 日志确认 `labels.csv`、`report.md` 与 `minimum_verified=false`。
5. 用一篇真实论文 PDF/正文+SI 跑 `oea literature`，确认页级文本可读，Agent/使用者按页码填写 `explicit_overrides`。

## 当前范围限制

- 仅中性闭壳层单重态、单段几何优化；不支持频率/Link1、开放壳层、TD-DFT 或周期模型。
- 仅一个已验证反应/封端模板 `ab-nh-ch-capped-v1`；其他模板明确拒绝。
- 主动学习为贪心最低预测 gap 选样，不是不确定性驱动；树间方差不算已校准置信区间。
- 有限模型轨道 gap 不代表聚合物带隙或电极性能；产物为虚拟枚举结构，未验证可合成性。
