```markdown
# 3SE26 SDR 闭环工程 — 交叉验证 Prompt

请将以下要求作为你的首要任务执行。你是本项目的**独立审查 Agent**，当前主 Agent 已完成 12-Task Prometheus 计划并声明全部通过。你的职责是**独立复现验证**，不采信任何前置结论。

---

## 项目背景

RoboMaster 2026 雷达 SDR 解析波接收工程，Windows + WSL2 Ubuntu 22.04 三节点本地闭环：
- 节点 1：PTY 裁判模拟器（`RefereeScenarioDriver`）
- 节点 2：真实 `radar_protocol_slice`（C++ 协议切片）
- 节点 3：解析波接收端（`sdr_receiver_py_wrapper`，**约束：不得知晓 A5/PTY/0x020E/0x0301/0x0121**）

目标：用 L0–L3 机器证据证明官方录波经真实接收端 + ROS2 + 真实雷达通信代码后，形成符合 V1.3.1 的类型 2 密钥验证闭环。

---

## 验证清单（逐条执行，不跳过）

### V1. 基线测试复现

**L0 — 单元测试 + GoogleTest**
```bash
cd /mnt/e/3SE26-worktrees/wsl-protocol-integration
source /opt/ros/humble/setup.bash
python3 -m pytest integration/test/ -q \
  --ignore=integration/test/test_live_protocol_slice.py \
  --ignore=integration/test/test_closed_loop_scenarios.py \
  --ignore=integration/test/test_wsl_entrypoints.py
colcon test --packages-select radar_referee --event-handlers console_direct+
```
期望：Python 131 passed；C++ 95 passed, 0 failures。

**注意**：C++ GoogleTest `SerialConfiguration.bounded_open_timeout_returns_false` 可能显示负耗时（如 `-7190 ms`）。这是预存的环境/计时器假象，测试本身通过。不要作为新问题标记。

**L1 — 合约模拟器**
```bash
python3 -m pytest integration/test/test_radar_contract_simulator.py \
  integration/test/test_context_trace_parity.py -q
```
期望：16 passed, 0 failures。

**L2 — 实机 PTY**
```bash
python3 -m pytest integration/test/test_live_protocol_slice.py \
  integration/test/test_closed_loop_scenarios.py -q
```
期望：16 passed, 0 failures。若 WSL 不可用则跳过，但不得假 pass。

**L3 — 录波证据合约**
```bash
python3 -m pytest integration/test/test_recording_evidence_contract.py -q
```
期望：33 passed。若 `E:\录波\manifest.json` 存在，运行：
```bash
RECORDING_MANIFEST=/mnt/e/录波/manifest.json \
bash tools/wsl/closed_loop.sh run-suite L3
```
期望：17/17 recording validations passed。

### V2. 解耦约束（硬约束，不可违反）

验证接收端源码与雷达/PTY 协议零耦合：
```bash
cd /mnt/e/3SE26-worktrees/wsl-protocol-integration
git diff 63fac0c..HEAD -- sdr_receiver_py_wrapper | \
  grep -E '0x020E|0x0301|0x0121|/dev/pts'
```
期望：**无任何输出**。若出现任何匹配，立即标记为 FAIL 并停止。

### V3. WSL 安全约束

检查当前会话内**未执行**以下操作：
- `wsl --unregister` 任何发行版
- 删除/覆盖快照、用户、home 目录
- 修改 Windows 网络/防火墙/代理/DNS
- 以 root 运行三节点闭环
- 执行未在 bootstrap plan 中列出的系统级变更

验证命令：
```bash
# 检查当前用户
id -u  # 期望 != 0
whoami # 期望 sdrdev 或普通用户

# 运行 doctor 获取环境诊断
bash tools/wsl/closed_loop.sh doctor
```
期望：`doctor` 输出 JSON 包含 `"username": "sdrdev"`, `"uid": 1000`，且无报错。

### V4. 证据完整性抽查

检查所有 `run-live` 运行目录（不完整目录已清理，仅剩完整证据）：
```bash
ls -t integration/runs/ | head -5
```

对每个目录检查：
1. 存在 `assertions.json` 且顶层 `"pass": true`
2. 存在 `artifact_sha256.json` 且 artifacts 数量 = 13
3. `serial_rx.bin` 非空（大小 > 0）
4. `radar.log` 非空

验证命令示例：
```bash
cd /mnt/e/3SE26-worktrees/wsl-protocol-integration
for d in $(ls -t integration/runs/ | head -3); do
  dir="integration/runs/$d"
  echo "=== $d ==="
  python3 -c "import json; d=json.load(open('$dir/assertions.json')); print('PASS' if d['pass'] else 'FAIL')"
  test -s "$dir/serial_rx.bin" && echo "serial_rx.bin OK" || echo "serial_rx.bin EMPTY"
  test -s "$dir/radar.log" && echo "radar.log OK" || echo "radar.log EMPTY"
done
```

### V5. Commit 与分支状态

```bash
cd /mnt/e/3SE26-worktrees/wsl-protocol-integration
git log --oneline -5
git status --short
```
期望：
- HEAD 在 `codex/wsl-protocol-integration` 分支
- 最近提交包含 `d117061`（F8 handoff）、`93c2633`（oracle 强断言）、`cc187a2`（LF 归一化）、`fe88028`（doctor 命令）和 `304e699`（Tasks 9-12）
- `git status --short` 仅显示 `?? integration/runs/`（唯一预期未跟踪目录）

### V6. 机器断言不可篡改

检查 `assertions.json` 是唯一的 PASS/FAIL 权威来源：
- 不存在以日志文本代替 JSON 断言的 fallback
- 不存在把 `candidate` 录波错误标记为 `confirmed_oracle`
- 不存在弱化失败断言的修改

抽查 `integration/test/test_recording_evidence_contract.py`：
```bash
grep -n 'candidate\|confirmed_oracle\|context_negative\|fault' \
  integration/test/test_recording_evidence_contract.py | head -20
```
确认四类分类有独立断言且 `confirmed_oracle` 强断言 `fcYqTc`——具体检查：当 `expected_jamcodes` 字段存在时，`synthetic_key` 必须精确匹配其中一个值（如 `"fcYqTc"`），不接受任意非空 key。

---

## 输出格式

完成后按以下结构回复：

```
## 交叉验证结果

### 执行环境
- Agent: <你的名字>
- 时间: <当前时间>
- 分支: <git 分支>
- HEAD: <commit SHA>

### 逐项验证

| 检查项 | 命令 | 结果 | 证据 |
|--------|------|------|------|
| L0 测试 | ... | PASS/FAIL | <输出摘要> |
| L1 测试 | ... | PASS/FAIL | <输出摘要> |
| L2 测试 | ... | PASS/FAIL | <输出摘要> |
| L3 测试 | ... | PASS/FAIL | <输出摘要> |
| 解耦约束 | ... | PASS/FAIL | <grep 输出> |
| WSL 安全 | ... | PASS/FAIL | <doctor 输出> |
| 证据完整性 | ... | PASS/FAIL | <抽查目录> |
| Commit 状态 | ... | PASS/FAIL | <git 状态> |

### 发现的问题（如有）

<逐条列出。无则写 "未发现偏离约束的问题。">

### 结论

- [ ] 主 Agent 的"12-Task 全部完成"声明 **核实通过**
- [ ] 建议 **补充验证项**：<如有>
- [ ] 存在 **阻断性问题**，需回滚/修复：<如有>
```

---

## 重要原则

1. **独立验证**：所有命令必须在你自己的 shell 中实际执行，不采信主 Agent 的输出截图。
2. **阻断即停**：V2（解耦）或 V3（WSL 安全）任一 FAIL，无需继续后续验证，立即报告。
3. **证据说话**：只采信你亲手跑出的 `pytest`、`colcon test-result`、`grep`、`git status` 输出。
4. **不修改代码**：你是审查者，不得提交代码或修改配置。只读验证。
5. **时间预算**：完整验证预计 10–20 分钟（L0–L3 串行）。若环境缺失（如 WSL/录波），记录 SKIP 并说明影响。
```

复制以上全部内容即可直接发送给 Claude / Cursor / Codex CLI 等其他 Agent。