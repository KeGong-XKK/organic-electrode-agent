# 项目文档导航

本目录汇总 `organic-electrode-agent` 的架构、使用、规范与验收记录。首次使用建议从 [README](../README.md)（或 [README.en.md](../README.en.md)）开始。

## 文档索引

| 主题 | 文档 |
| --- | --- |
| 项目文件总览 | [file-map.md](file-map.md) |
| 架构设计与模块状态 | [architecture.md](architecture.md) |
| 详细使用指南 | [usage.md](usage.md) / [usage.en.md](usage.en.md) |
| 可迁移性与模块契约 | [portability.md](portability.md) |
| 检查与测试说明 | [validation.md](validation.md) |
| 审稿报告（2026-12-24 基线） | [reviews/SCI_REVIEW.md](reviews/SCI_REVIEW.md) |
| 审稿修复与通用反应模板设计 | [design/2026-12-25-review-fixes-and-generic-reaction-templates-design.md](design/2026-12-25-review-fixes-and-generic-reaction-templates-design.md) |
| 对应实施计划 | [design/2026-12-25-review-fixes-and-generic-reaction-templates-plan.md](design/2026-12-25-review-fixes-and-generic-reaction-templates-plan.md) |
| 可用性与发布验收 | [reports/READINESS.md](../reports/READINESS.md) |
| 自动检查结果摘要 | [reports/design-check-results.json](../reports/design-check-results.json) |

## Skill 与规范参考

- [Agent Skill 总说明](../skills/organic-electrode-design/SKILL.md)
- [声明式反应模板与连接/封端解析](../skills/organic-electrode-design/references/reaction-templates.md)
- [任务与结果契约](../skills/organic-electrode-design/references/contracts.md)
- [规则解析与参考文献](../skills/organic-electrode-design/references/resolution.md)
- [二酐–二胺及通用建模规范](../skills/organic-electrode-design/references/chemistry.md)
- [低 gap 主动学习规则](../skills/organic-electrode-design/references/active-learning.md)
- [计算环境与连接方式](../skills/organic-electrode-design/references/compute-environment.md)

## 端到端测试目录

[e2e/README.md](../e2e/README.md) 说明两套可随项目发布的端到端流程：

- [e2e/simulated/](../e2e/simulated/)：小规模端到端**模拟**验证（`task.json`、`run_e2e.py`、`run/`、`e2e_report.md`）；使用明确标注的模拟执行器，仅验证流程连通性。
- [e2e/gaussian09w/](../e2e/gaussian09w/)：小规模**真实 Gaussian 09W** 端到端测试（`task.json`、`env.json`、`run_e2e_g09.py`、`run/`、`e2e_g09_report.md`）；测试任务显式使用简单协议 `HF/STO-3G` + Loose + CalcFC 以加快流程验证，正式任务的方法必须来自用户指定或文献核实。
