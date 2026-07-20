# WSL 闭环三节点系统操作手册

本文档供操作员在 WSL2 环境中运行雷达接收机关闭环证据链。

---

## 1. 前置条件

| 组件 | 版本 / 要求 |
|------|-------------|
| WSL2 | 已启用并安装 |
| Ubuntu 22.04 | 发行版名称 `Ubuntu-22.04` |
| ROS2 Humble | `/opt/ros/humble` |
| 录波文件 | 官方 L3 录波文件存放在 Windows 分区，路径如 `E:\录波\...` |
| 录波清单 | JSON 格式清单文件，包含录波身份、哈希值和分类 |
| 工作区挂载 | `/mnt/e/3SE26-worktrees/wsl-protocol-integration` |

首次使用前请运行 `bootstrap-plan` + `bootstrap-apply` 创建用户 `sdrdev` 并安装依赖。

---

## 2. Doctor 检查

在 PowerShell 中运行 doctor 命令验证环境状态：

```powershell
.\tools\wsl\closed-loop.ps1 doctor -OutputDirectory .artifacts\wsl-doctor
```

输出 `doctor.json` 包含：
- 发行版名称和版本
- WSL 版本和内核
- 默认用户 UID 和 home
- `sdrdev` 账户状态 (存在? UID? home? 拥有者?)
- ROS 发行版
- Python 和 Git 版本
- 磁盘剩余空间
- 所有 manifest 列出的构建依赖 (`build-essential`, `cmake`, `python3-pip` 等)
- localhost 代理警告——如检测到指向 localhost 的代理，不影响离线闭环
- 工作区是否存在且属于 `sdrdev`

如有字段缺失或依赖未安装，doctor 会抛出明确的错误。

---

## 3. 快照验证

Bootstrap 和运行前建议先导出快照作为回滚点：

```powershell
.\tools\wsl\export_snapshot.ps1 -Distribution Ubuntu-22.04 -OutputDirectory E:\wsl-snapshots
```

验证快照完整性：

```powershell
Get-FileHash -LiteralPath E:\wsl-snapshots\Ubuntu-22.04-*.tar -Algorithm SHA256
```

快照 manifest 文件 (`*.tar.json`) 包含：
- 文件名、大小、SHA-256
- 导出时间戳
- 架构版本

操作员应逐项核对 manifest 中的哈希值，确认快照未被篡改。

---

## 4. Bootstrap 审批

生成 bootstrap plan：

```powershell
.\tools\wsl\closed-loop.ps1 bootstrap-plan -OutputDirectory .artifacts\wsl-bootstrap
```

输出 `bootstrap-plan.json` 和 `doctor.json`。查看 plan 内容：

```powershell
Get-Content .artifacts\wsl-bootstrap\bootstrap-plan.json | ConvertFrom-Json | ConvertTo-Json
```

确认 plan 只包含以下四类突变之一：
- `create-user:sdrdev` — 创建 sdrdev 用户
- `set-default-user:sdrdev` — 在 `/etc/wsl.conf` 中设置默认用户
- `install-ros-build-dependencies` — 安装缺失的 apt 包
- `create-workspace` — 从仓库挂载创建 `/home/sdrdev/3SE26-`

**不得出现** 涉及网络、防火墙、代理、DNS、删除操作的突变。

记录 `bootstrap-plan.json` 的 SHA-256 哈希，然后申请审批：

```powershell
Get-FileHash .artifacts\wsl-bootstrap\bootstrap-plan.json -Algorithm SHA256
```

批准后运行 apply：

```powershell
.\tools\wsl\closed-loop.ps1 bootstrap-apply -OutputDirectory .artifacts\wsl-bootstrap -ApprovedPlanSha256 "<SHA256>" -ConfirmSystemChanges
```

Apply 会执行幂等检查：如环境关键字段（发行版、默认用户、仓库挂载）相比 doctor 时已变化，则拒绝执行。

---

## 5. 构建

```powershell
.\tools\wsl\closed-loop.ps1 build
```

等价于 WSL 内的：

```bash
wsl.exe -d Ubuntu-22.04 -- bash /mnt/e/.../tools/wsl/closed_loop.sh build
```

构建使用 `colcon build`，包含：
- `--base-paths src`
- `--build-base build`
- `--install-base install`
- `--cmake-args -DCMAKE_BUILD_TYPE=Release`
- `--symlink-install`

构建成功后可以通过 `colcon test` 验证：

```bash
wsl.exe -d Ubuntu-22.04 -- bash -lc "cd /mnt/e/... && source /opt/ros/humble/setup.bash && colcon test --packages-select radar_referee --event-handlers console_direct+"
```

---

## 6. 单场景重跑

运行单个场景（不需要录制文件，使用合约模拟器）：

```powershell
.\tools\wsl\closed-loop.ps1 run-scenario -Scenario integration/scenarios/compressed_full_match.yaml
```

输出目录：`integration/runs/run_<timestamp>_ros<domain_id>/`

场景包括：
- `pregame_self_check.yaml` — 赛前自检（L3），无 JamCode 发送
- `compressed_full_match.yaml` — 完整压缩比赛（K1→K2→K3）
- `multi_match_stability.yaml` — 多场次稳定性
- `realtime_seven_minute_match.yaml` — 实时七分钟比赛
- `a5_faults.yaml` — A5 帧错误注入

---

## 7. L0–L3 套件

运行指定级别：

```powershell
.\tools\wsl\closed-loop.ps1 run-suite -Level L0
.\tools\wsl\closed-loop.ps1 run-suite -Level L1
.\tools\wsl\closed-loop.ps1 run-suite -Level L2
.\tools\wsl\closed-loop.ps1 run-suite -Level L3
```

### L0 — 单元测试 + GoogleTest

- 所有 Python 单元测试（排除 live-process 和 PTY 测试）
- `radar_referee` C++ GoogleTest 套件
- 覆盖率：35 个 C++ 测试 + 约 80 个 Python 测试
- 基线：810 passed, 11 skipped (sdr_receiver_py_wrapper)

### L1 — 合约模拟器

- 使用 `RadarContractSimulator`，无需 PTY 或真实进程
- 验证零 JamCode、等级递进、结束输出、比赛进度、裁判在线
- 快速、确定性结果

### L2 — PTY 实时测试

- 使用 `RefereeScenarioDriver` + `PtyTransport`
- 需要 WSL/Unix 环境（PTY 支持）
- 验证 A5 帧写入、类型-2 密钥响应、切片生命周期
- 测试在非 Unix 平台自动跳过

### L3 — 官方录波文件

- 运行 `test_recording_evidence_contract.py` 录波证据合约测试
- 如有录波清单 (manifest)，验证每份录波文件的哈希和分类
- 支持 Windows 路径自动转换：`E:\录波\...` → `/mnt/e/录波/...`
- 分类验证：confirmed_oracle / candidate / context_negative / fault
- 设置环境变量 `RECORDING_MANIFEST` 指定清单路径

---

## 8. 报告阅读

运行完成后，证据目录包含以下 artifacts：

| 文件 | 内容 |
|------|------|
| `run.json` | 运行元数据（run_id、场景、时间戳、repo_commit） |
| `doctor.json` | WSL 环境信息 |
| `scenario.yaml` | 输入场景副本 |
| `processes.json` | 进程生命周期记录 |
| `ros_topics.json` | ROS 主题记录 |
| `serial_rx.bin` | 原始串口接收 |
| `serial_tx.bin` | 原始串口发送 |
| `radar_context.jsonl` | RadarContext 时间线（每行 JSON） |
| `jam_code.jsonl` | JamCode 时间线 |
| `receiver.log` | 接收器输出 |
| `radar.log` | 雷达切片输出 |
| `referee_simulator.log` | 驱动输出 |
| `assertions.json` | PASS/FAIL 权威结果 |
| `artifact_sha256.json` | SHA-256 哈希清单 |

### 阅读 assertions.json

```json
{
  "results": [
    {"pass": true, "assertion": "assert_zero_jamcode_pregame", "detail": "..."},
    {"pass": true, "assertion": "assert_exact_key_send_count", "detail": "..."},
    {"pass": true, "assertion": "assert_level_progression", "detail": "..."},
    {"pass": true, "assertion": "assert_no_post_end_output", "detail": "..."},
    {"pass": true, "assertion": "assert_game_progress_sequence", "detail": "..."},
    {"pass": true, "assertion": "assert_referee_online_during_match", "detail": "..."}
  ],
  "pass": true,
  "timestamp": 1712345678.0
}
```

关键字段：
- `pass`: true 表示全部通过，false 表示至少一项失败
- 每项 `results` 包含通过状态、断言名称和详细说明
- 失败时 `detail` 会给出具体违规事件的索引和原因

记录级 JSONL 可用 `Get-Content` (Windows) 或 `cat` (WSL) 直接查看，每行是一条独立记录。

---

## 9. 进程所有权

以下进程属于本次闭环运行：

| 进程 | 所属 | 生命周期 |
|------|------|----------|
| `python3` orchestrator | WSL sdrdev | 本次运行 |
| `python3` RadarContractSimulator | WSL sdrdev | 本次运行 (L1) |
| `radar_node` | WSL sdrdev | 本次运行 (L2+) |
| `radar_protocol_slice` | WSL sdrdev | 本次运行 (L2+) |
| `sdr_receiver_node` | WSL sdrdev | 本次运行 (L2+) |
| `wsl.exe` (Windows) | Windows 用户 | 本次运行 |

**不** 属于闭环运行的进程：
- Windows 防火墙、网络、代理进程
- Docker Desktop
- 其他 WSL 发行版或容器
- 其他 Python 虚拟环境或解释器

运行结束后所有进程应自动退出。如有残留，使用：

```bash
wsl.exe -d Ubuntu-22.04 -- pkill -u sdrdev
```

---

## 10. 磁盘位置

| 内容 | 位置 |
|------|------|
| WSL 快照 (tar) | `E:\wsl-snapshots\Ubuntu-22.04-*.tar` |
| 快照 manifest | `E:\wsl-snapshots\Ubuntu-22.04-*.tar.json` |
| 证据 artifacts | `E:\3SE26-worktrees\wsl-protocol-integration\integration\runs\run_*` |
| 录波文件 | `E:\录波\` |
| 录波清单 | `E:\录波\manifest.json` |
| WSL 发行版磁盘 | `%USERPROFILE%\AppData\Local\Packages\CanonicalGroupLimited.Ubuntu22.04LTS_*\LocalState\ext4.vhdx` |
| Doctor 输出 | `.artifacts\wsl-doctor\doctor.json` |
| Bootstrap plan | `.artifacts\wsl-bootstrap\bootstrap-plan.json` |
| Bootstrap apply 日志 | `.artifacts\wsl-bootstrap\bootstrap-apply-command-log.json` |

磁盘空间提示：每份录波文件约 10–100 MB，快照约 4 GB。请确保上述分区有至少 20 GB 可用空间。

---

## 11. 代理警告

Doctor 可能报告如下代理警告：

```
WSL 内配置了指向 localhost 的代理，
可能无法到达 Windows 侧的代理服务器
```

**这不影响离线闭环运行。** 闭环系统在 WSL 内部使用 ROS2 DDS 和 PTY，不需要网络访问。代理设置影响的是 `apt-get install` 等网络操作。如无法访问外部包源，可临时禁用 WSL 代理：

```bash
# 在 WSL 内取消设置代理
unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY
```

自动化永不修改代理、网络、防火墙或 DNS 设置。

---

## 12. USB/Pluto 可选 L4

L4 扩展在 L3 基础上增加了硬件在环测试：

| 步骤 | 说明 |
|------|------|
| 1 | 确保 ADALM-Pluto SDR 通过 USB 连接并分配给 WSL2 |
| 2 | 确保 Pluto 固件版本 ≥ 0.35 |
| 3 | 使用 `.usb_config` 脚本设置 Pluto IP 和串口 |
| 4 | 运行 `run-suite L4` 触发实际射频收发测试 |

USB 设备分配（需在 Windows 中以管理员身份运行）：

```cmd
:: 确认 Pluto 在 Windows 设备管理器中显示为 "ADALM-Pluto"
:: 将 Pluto USB 设备挂载到 WSL
usbipd wsl list
usbipd wsl attach --busid <BUSID> --distribution Ubuntu-22.04
```

L4 目前为可选扩展。在 L3 阶段不要求硬件在环测试。

---

## 13. 恢复命令

如需回滚到快照状态，操作员手动执行以下命令：

```powershell
# 1. 关闭所有 WSL 发行版
wsl.exe --shutdown

# 2. 从快照导入恢复发行版
wsl.exe --import Ubuntu-22.04-Restored "<install-directory>" "<snapshot.tar>" --version 2

# 3. 启动恢复的发行版
wsl.exe --distribution Ubuntu-22.04-Restored
```

恢复步骤说明：
- `<install-directory>`: 恢复发行版的 VHDX 存储位置（例如 `D:\wsl-instances\Ubuntu-22.04-Restored`）
- `<snapshot.tar>`: 快照文件路径（例如 `E:\wsl-snapshots\Ubuntu-22.04-20260719T023051266-0400.tar`）
- 恢复发行版名称后带 `-Restored` 后缀，避免与原始发行版冲突
- 恢复后运行 `doctor` 确认环境完整性

---

## 14. 安全声明

**自动化系统绝不执行以下操作：**

- ❌ 取消注册 (`wsl --unregister`) 任何 WSL 发行版
- ❌ 覆盖或覆盖安装现有 WSL 发行版
- ❌ 删除或覆盖现有快照、用户、home 目录或历史记录
- ❌ 修改 Windows 网络、防火墙、代理或 DNS 设置
- ❌ 修改 WSL 发行版之外的任何 Windows 注册表或系统设置
- ❌ 执行未在 bootstrap plan 中明确列出且操作员批准的任务
- ❌ 在无明确确认的情况下重新运行 bootstrap apply

**自动化系统始终执行以下操作：**

- ✅ 所有突变前运行 read-only doctor 验证环境一致性
- ✅ 每次突变前执行写前验证，失败则安全停止
- ✅ 所有文件写入使用原子操作（临时文件 + rename）
- ✅ 所有突变步骤记录在 durable 日志中
- ✅ 执行前验证医生、manifest、plan 的 SHA-256 绑定完整

---

> 文档版本: 2026-07-20
> 关联分支: codex/wsl-protocol-integration
> 三节点闭环系统: 接收器 (sdr_receiver) ↔ 裁判 (radar_referee) ↔ 协定模拟器 (radar_contract_simulator)
