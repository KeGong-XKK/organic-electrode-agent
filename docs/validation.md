# 检查与测试说明

## 引擎测试

```bash
python -m pip install -e ".[test]"
python -m pytest -q
```

测试覆盖：

- `tests/test_chemistry.py`：多二酐/多二胺 A–B 构建、元素守恒与封端映射、NTCDA 回归结构、PMDA 分子式、非对称方向、无效胺/重叠位点拒绝、构象有限性与图保持。
- `tests/test_parser.py`：Gaussian 日志验收/拒绝（route、元素顺序、截断、标题、G16/G09 正常终止、重复终止）与步数超限坐标恢复。
- `tests/test_pipeline.py`：`SimulatedExecutor` 模拟器端到端四分支主动学习循环与 resume、未知提交阻塞重试、`prepare_only` 阻止提交、终态失败不阻塞流程与报告。
- `tests/test_config.py`：auto 模板推断与来源记录、manual 不猜测、显式覆盖优先、算法选择/预算校验、环境校验（未配置/冲突/凭据/交互认证）。
- `tests/test_discovery.py`：单体校验/去重/来源保留/截断、类别查询 SMARTS 端点与属性解析、未知类别拒绝。
- `tests/test_literature.py`：页级文本与证据抽取、候选值/冲突、缺失文件拒绝、不自动解析协议。
- `tests/test_execution.py`：Slurm/PBS 脚本指令、调度参数注入拒绝、SSH 目标校验。
- `tests/test_cli.py`：`oea capabilities` 输出、最小 auto 任务 `plan` 与来源记录。

模拟器测试不调用真实 Gaussian；真实 Gaussian 日志验收需要使用者用自己环境的小样本试算确认。

## 离线设计文件检查

```bash
python scripts/validate_design.py
```

脚本只用 Python 标准库，检查任务与环境示例 JSON、必要字段、手动覆盖、算法与预算、相对文献路径约定、环境配置安全字段，并检查仓库 Markdown 本地链接；不会联网、读取论文、验证分子图或调用 Gaussian。`oea plan` 会进一步执行引擎的完整解析校验。

环境示例位于 `configs/environments/`，均 `configured=false`；使用者必须填写自己的环境并通过 `oea doctor` 预检。检查脚本只验证字段，不能证明 SSH 可连接、Gaussian 已安装或调度脚本能运行。

设计稿的规则解析输入采用 `schema_version=0.2`。`reaction_template`、`model`、`quantum` 是用户输入/候选设置，只有解析阶段产出的 `resolved-task.json` 才是可执行协议。`examples/minimal-auto.json` 演示 auto 模式自动补齐模板/默认值并记录来源；`examples/drafts/literature-driven.json` 用 null 明确表示等待阅读文献后填写，不可直接提交。

## 发布前人工验证建议

1. 在干净环境执行 `pip install .` 与 `oea capabilities`。
2. 用 `examples/minimal-auto.json` 跑 `oea plan/discover/build/prepare`，检查拒绝表与 `resolution-report.json`。
3. 填写一份本机或服务器环境，`oea doctor` 通过后，用小规模任务（少量候选、`max_job_submissions` 很小）修改 `execution.mode=execute` 并带 `--environment/--execute` 试算。
4. 用真实 Gaussian 日志核对 `labels.csv`、`report.md` 与 `minimum_verified=false`。
5. 用真实论文 PDF/正文+SI 跑 `oea literature`，确认页文本与证据可读、Agent 填写覆盖值有页码依据。
