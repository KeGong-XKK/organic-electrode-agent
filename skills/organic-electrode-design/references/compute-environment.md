# Gaussian 计算位置与连接契约

状态：已在 `src/organic_electrode/config.py`（`load_environment`）与 `src/organic_electrode/execution.py`（`Executor`）实现；支持 `local`、`ssh`、`already_on_server` 连接与 `none`、`pbs`、`slurm` 调度。模板位于 `configs/environments/`，全部 `configured=false`，不能直接执行。

## 使用者必须选择

计算位置没有静默默认值。首次执行前由使用者明确选择 `local_computer` 或 `remote_server`；设计与分子构建可在环境未定前继续，Gaussian 提交必须阻止并列出缺失字段。任务 JSON 的 `execution.mode` 也必须为 `execute`，同时 CLI 带 `--execute`，才允许提交或重启。

| 位置/连接 | 必需配置 |
| --- | --- |
| 自己电脑 (`local_computer` + `local`) | `gaussian.executable` 或 `gaussian.wrapper`（二选一）、`work_dir`、`scratch_dir`、`resources.cores`、`resources.memory_gb`；`scheduler.kind=none` |
| 服务器：SSH (`remote_server` + `ssh`) | `connection`：`host_alias` 或 `host`+`user`、`port`（默认 22）、`authentication`（`ssh_config` 或 `agent`）、`host_key_policy: "strict"`、可选 `jump_host_alias`；`scheduler.kind` 显式选择 `none`/`pbs`/`slurm`；远端 `work_dir`、`scratch_dir`、`gaussian.executable` 或 `wrapper`、资源配置 |
| 服务器：已登录后运行 (`remote_server` + `already_on_server`) | 引擎在当前机器直接运行，不建立 SSH；同样需要 `work_dir`、`scratch_dir`、Gaussian 程序与显式调度器 |

SSH 的连接方式与 PBS/Torque、Slurm 的调度方式是两个独立字段。服务器也可能允许直接运行，必须由用户指定 `scheduler.kind=none`，不能默认在登录节点执行 Gaussian。

## 配置与认证

环境模板字段：

```json
{
  "document_kind": "compute_environment",
  "schema_version": "0.2",
  "configured": true,
  "target": "remote_server",
  "connection": {"method": "ssh", "host_alias": "cluster-login", "authentication": "ssh_config", "host_key_policy": "strict", "port": 22},
  "scheduler": {"kind": "slurm", "partition": "compute", "account": "chem", "walltime": "24:00:00"},
  "gaussian": {"executable": "/opt/g16/g16", "wrapper": null},
  "work_dir": "/home/user/oea-work",
  "scratch_dir": "/scratch/user",
  "resources": {"cores": 8, "memory_gb": 16}
}
```

- `ssh` 认证只需 `ssh_config`（使用已有 SSH config 别名）或 `agent`（ssh-agent）；必须 `BatchMode=yes` + `StrictHostKeyChecking=yes`。交互式认证在 Agent 外部完成，不能写入配置。
- 密码、私钥内容、passphrase 禁止写入环境配置；`load_environment` 会拒绝 `connection` 中出现 `password`/`private_key`/`passphrase` 键。
- 文件通过 SSH 标准输入/输出（`cat` 流）传输，不依赖 sftp/scp；引擎对路径和参数使用引用，外部名称/SMILES 不拼入 shell。
- `gaussian.executable` 是可直接执行 Gaussian 并接收 `.gjf` 标准输入、把日志写到标准输出的程序；`gaussian.wrapper` 是使用者提供的固定启动脚本，同样接收 `.gjf` 标准输入、输出日志。（若集群需要 `g16.sh <id>` 风格参数，请在包装器内部完成适配。）
- 调度器字段：PBS 可用 `queue`、`account`、`walltime`；Slurm 可用 `partition`、`account`、`walltime`。这些值在生成脚本前按 `[A-Za-z0-9_:.,-]+` 校验，防止注入。其他字段会被忽略或拒绝（按当前实现）。

## 执行预检与恢复

`oea doctor --environment env.json` 检查配置完整性（`load_environment`）并调用 `Executor.doctor()`：检查本地/远端 Gaussian 可执行文件或包装器、调度命令（qsub/sbatch）、`work_dir`/`scratch_dir` 可写；SSH 模式检查本机 `ssh` 可执行。预检不提交测试计算，不输出凭据。

- 远端提交：作业目录为 `work_dir/<run_id>/<candidate_id>/attempt_<n>`（`run_id` 为每个运行实例独立的 UUID 标识；目标目录已存在时拒绝覆盖）；提交前保存 `attempt` 状态为 `submitting`，调用外部提交后保存 `scheduler_id`；返回无法解析时标记 `submission_unknown`。
- 未知提交（超时、连接中断、回执不合法）必须先 `oea reconcile --run ... --id <candidate_id> --scheduler-id <jobid>` 由用户提供调度器作业号并核对，之后才允许继续提交；local/direct 执行没有自动 reconcile，需人工检查输出与进程。
- 轮询/取回：`oea collect` 下载/读取 `identifier.out` 并校验输入摘要；调度器作业未关闭时不验收不完整日志；`closed()` 对 PBS 用 `qstat -f`，对 Slurm 用 `squeue -h -j`（已完成作业视为关闭）。
- 重试：步数超限（`opt_step_limit`）且仍有 `max_retries_per_molecule` 额度时，`oea restart --execute` 从日志中最后已验证坐标生成新 attempt（拒绝重复旧几何）；每次重试计入总提交预算。其他失败为终态拒绝并记录原因。
- 每个运行只有一个协调者锁（`.coordinator.lock`，禁止自动删除陈旧锁）；状态在 `state.sqlite` 事务中更新。

## 限制

- 不自动在登录节点运行 Gaussian；`scheduler.kind` 必须显式选择。
- 仅支持单段几何优化日志（不支持 opt+freq 或多 Link1 分段）；接受 Gaussian 16/09 正常终止行，但开放壳层/非限制性 SCF 被拒绝。
- `already_on_server` 要求引擎已在目标服务器上运行；SSH 执行依赖本机 OpenSSH 客户端与已配置的 SSH config/agent。

## Windows Gaussian 09W / 16W 调用选项

- `gaussian.input_mode`：`"stdin"`（默认，`executable < input.gjf > output.out`，适用于 Unix/Linux 与标准命令行）或 `"file_args"`（`executable input.gjf output.out`，Windows 版 `g09.exe`/`g09w.exe` 需要此方式；Windows 上使用 stdin 重定向会报 `PGFIO-F-211 invalid file name`）。
- `gaussian.executable_dir`（可选）：显式设置 `GAUSS_EXEDIR`；未提供且 `executable` 为绝对路径时引擎自动取其父目录作为 `GAUSS_EXEDIR`。Windows 09W 若未设置该变量会报 `No executable for file l1.exe`。
- 本地 `scheduler.kind="none"` 的 `file_args` 模式直接调用可执行文件；`stdin` 模式保持原行为。两者都设置 `GAUSS_SCRDIR`；Windows Gaussian 09W 的实际临时文件通常写在作业当前目录，因此并发本地测试需为每个作业保留独立目标目录。
- 示例（本地 Gaussian 09W）：
  ```json
  "gaussian": {"executable": "F:/G09W/g09.exe", "wrapper": null,
               "input_mode": "file_args", "executable_dir": "F:/G09W"}
  ```
- 快速连通性测试可显式设置简单协议（例如 `HF/STO-3G` + `optimization_convergence: "loose"` + `optimization_hessian: "initial"`），但正式任务必须从用户指定或参考文献得到方法、基组、色散与溶剂；引擎默认值不会因测试而改变。
