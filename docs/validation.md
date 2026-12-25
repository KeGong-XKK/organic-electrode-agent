# 检查与测试说明

## 引擎测试

```bash
python -m pip install -e ".[test]"
python -m pytest -q
```

测试覆盖：

- `tests/test_chemistry.py`：多二酐/多二胺 A–B 构建、元素守恒与封端映射、NTCDA 回归结构、PMDA 分子式、非对称方向、无效胺/重叠位点拒绝、构象有限性与图保持。
- `tests/test_templates.py`：5 个内置声明式模板示例、新模板端基保留、schema/操作/位点/计量反例、模板自动匹配与歧义、`oea template validate` 报告、旧接口兼容。
- `tests/test_utils.py`：Windows 长路径原子写、SQLite 连接关闭后可重命名。
- `tests/test_parser.py`：Gaussian 日志验收/拒绝（route、元素顺序、截断、标题、G16/G09 正常终止、重复终止）与步数超限坐标恢复。
- `tests/test_pipeline.py`：`SimulatedExecutor` 模拟器端到端四分支主动学习循环与 resume、未知提交阻塞重试、`prepare_only` 阻止提交、终态失败不阻塞流程与报告、初始集终态失败自动补样、按实际候选数自适应主动学习规模（`screening-report.json`）、独立运行实例 ID、仅 execution.mode 的授权转换、失败策略成本报告、合并重复产物计数、自定义模板准备流程。
- `tests/test_config.py`：auto 模板推断与来源记录、manual 不猜测、显式覆盖优先、显式/自定义模板与角色校验、连接来源优先级与证据校验、算法/预算/失败策略校验、主动学习 auto 初始/批量规模规则、可选 `optimization_convergence`/`optimization_hessian` route 生成、环境校验（未配置/冲突/凭据/交互认证/Gaussian 输入模式）。
- `tests/test_discovery.py`：单体校验/去重/来源保留/截断、类别查询 SMARTS 端点与属性解析、未知类别拒绝、漏斗统计、大批量增量多样性选样。
- `tests/test_literature.py`：页级文本与证据抽取、候选值/冲突、缺失文件拒绝、不自动解析协议、括号记号 `6-31G(d,p)`/`D3(BJ)` 提取、未检出状态语义。
- `tests/test_execution.py`：Slurm/PBS 脚本指令、调度参数注入拒绝、SSH 目标校验、传输异常与远端缺失区分、目标目录已存在拒绝、Windows Gaussian `input_mode=file_args` 参数与 `GAUSS_EXEDIR`/`GAUSS_SCRDIR` 设置。
- `tests/test_cli.py`：`oea capabilities`（含模板列表）输出、最小 auto 任务 `plan` 与来源记录、`oea templates`、`oea template validate`。

当前完整套件为 82 项测试。2026-12-25 在项目内保留了两套端到端记录（详见 `e2e/README.md`）：`e2e/simulated/`（模拟执行器流程验证）与 `e2e/gaussian09w/`（本机真实 Gaussian 09W 小规模测试，测试任务显式采用 HF/STO-3G + Loose + CalcFC 仅用于加速流程验证；正式任务的方法必须由用户或文献指定）。两套目录都保存了主动学习 `branches/<algorithm>/{round_001,final}/`、`round-comparison.json` 与 `report.md`。

模拟器测试不调用真实 Gaussian，且树模型测试缩减树数；它们只验证流程，不等于真实 SSH/PBS/Slurm/Gaussian 端到端验证。真实 Gaussian 日志验收需要使用者用自己环境的小样本试算确认。若本机无 Gaussian，端到端测试必须明确标注为模拟并在报告中说明限制。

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
