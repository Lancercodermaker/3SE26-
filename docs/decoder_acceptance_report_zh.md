# 解调器与软硬件整体验收报告

日期：2026-07-16

本报告对应 `codex/hybrid-receiver` 的提交
`f6a9b405cacbe6f8f26a2a30ba7f8105f1a71750`。报告只记录本次实际取得且可复现的结果；本会话没有运行真实射频硬件，也没有把短时或桩测试当作硬件证据。

## 1. 结论

| 项目 | 状态 | 可复核依据 |
| --- | --- | --- |
| Task 6 整体验收 | `INCOMPLETE` | 缺少待比较分支、批准的 IQ 文件和正式硬件证据 |
| 真实硬件验收 | `NOT EVIDENCED / NOT PERFORMED IN THIS SESSION` | 本会话未执行 `run_rf_bench.sh execute`；当前授权扫描范围未提供正式硬件证据 |
| `codex/open-source-replacement` | `MISSING` | 本地引用、已获取的远端引用及远端 heads 查询均无该分支 |
| `codex/hybrid-receiver` 软件回归 | `PASS` | Windows、WSL 和 ROS 2 测试结果见第 3 节 |
| 解调器同源 IQ 对比 | `NOT RUN` | 仓库只有 manifest，没有受批准的 `.c64` IQ 文件 |
| 生产主插件选择 | `NOT DECIDED` | 99% 长稳、上下文不误切和负样本不误报尚无正式证据 |
| 胜者 | `NONE` | 两个候选分支未在同一输入和硬件条件下完成验收 |

因此，本报告不改变当前 production primary：
`sdr_receiver_py_wrapper/config/competition_receiver.yaml` 和
`sdr_receiver_py_wrapper/launch/competition_receiver.launch.py` 仍配置为
`improved_v67`。这只是保留验收前配置，不是本报告作出的胜者决定。本报告不宣布任一解调器胜出，也不构成硬件上场许可。

## 2. 输入与证据盘点

授权扫描范围限定为当前 worktree
`C:\Users\Fancy\.config\superpowers\worktrees\3SE26-\hybrid-receiver`、该仓库的 Git refs/reflog/unreachable objects，以及远端
`origin` 的指定 head。没有扫描操作员主目录、其他 worktree、其他主机或外部证据存储。此范围不能证明历史上从未运行硬件验收，只能说明本次 Task 6 没有取得可核验的正式硬件证据。

在上述范围和提交上执行：

```powershell
git branch -a
git show-ref | Select-String 'open-source-replacement'
git reflog show --all --format='%H %gs' | Select-String 'open-source-replacement'
git fsck --full --no-reflogs --unreachable --no-progress
git ls-remote --heads origin refs/heads/codex/open-source-replacement
Get-ChildItem -Recurse -Force -File |
  Where-Object { $_.Name -eq 'completion.json' -or $_.Extension -eq '.c64' }
```

结果为：

- 当前本地分支只有 `codex/hybrid-receiver`、`codex/receiver-zero-gain-runtime` 和 `main`；已获取的远端引用只有 `origin/main`。
- reflog 中没有 `open-source-replacement` 名称；fsck 报告 5 个不可达对象，其中不可达 commit 数量为 0。
- `git ls-remote` 退出码为 0，但没有返回 `codex/open-source-replacement` head。
- 当前 worktree 内 `completion.json` 数量为 0，`.c64` 文件数量为 0；这不包括示例命令所用的 `$HOME/rf_acceptance_runs` 等外部目录。
- `sdr_receiver_py_wrapper/fixtures/manifest.json` 登记了一个 `confirmed` L1 条目和两个 `candidate` 条目，但目录中没有对应 IQ 数据。L1 条目要求 SHA-256 `8cde16d3fe8230334a9efcb36c81ae105b76b4118f4fe3fc63943aeb791be7cc`、命令 `0x0A06` 和 ASCII key `fcYqTC`。

分支引用缺失意味着不能在本次报告中执行 Task 6 步骤 1；当前授权扫描范围内的 IQ 和完成标记缺失意味着不能生成公平的同源解调指标，也不能验证六组 RF、两条 USB 长稳或真实闭环。历史或外部运行如果存在，必须另行提供其原始 evidence 目录后才能纳入验收。

## 3. 已执行的软件验证

### 3.1 Windows 全量 pytest

```powershell
cd C:\Users\Fancy\.config\superpowers\worktrees\3SE26-\hybrid-receiver\sdr_receiver_py_wrapper
python -m pytest -q
```

实际结果：`795 passed, 11 skipped in 95.01s`，进程退出码为 0。

### 3.2 WSL Ubuntu 22.04 隔离副本全量 pytest

为避免使用仓库内既有构建产物，完整仓库被复制到 `mktemp` 创建的专用 scratch 目录后测试。以下命令整体在 Ubuntu 22.04 的同一个 Bash 会话中执行；清理函数只接受本命令自己的固定临时目录前缀：

```bash
set -euo pipefail
task6_scratch="$(mktemp -d -t task6-hybrid-wsl.XXXXXX)"
cleanup_task6_scratch() {
  case "$task6_scratch" in
    /tmp/task6-hybrid-wsl.*) rm -rf -- "$task6_scratch" ;;
    *) printf 'refusing to remove unexpected scratch path: %s\n' "$task6_scratch" >&2 ;;
  esac
}
trap cleanup_task6_scratch EXIT

cp -a /mnt/c/Users/Fancy/.config/superpowers/worktrees/3SE26-/hybrid-receiver/. \
  "$task6_scratch/"
cd "$task6_scratch/sdr_receiver_py_wrapper"
python3 -m pytest -q
```

实际结果：`803 passed, 3 skipped in 19.45s`，进程退出码为 0。

### 3.3 WSL ROS 2 Humble 两包构建与测试

```bash
set -eo pipefail
source /opt/ros/humble/setup.bash
set -u
task6_ros_scratch="$(mktemp -d -t task6-hybrid-ros.XXXXXX)"
cleanup_task6_ros_scratch() {
  case "$task6_ros_scratch" in
    /tmp/task6-hybrid-ros.*) rm -rf -- "$task6_ros_scratch" ;;
    *) printf 'refusing to remove unexpected scratch path: %s\n' "$task6_ros_scratch" >&2 ;;
  esac
}
trap cleanup_task6_ros_scratch EXIT

mkdir "$task6_ros_scratch/src"
cp -a /mnt/c/Users/Fancy/.config/superpowers/worktrees/3SE26-/hybrid-receiver/. \
  "$task6_ros_scratch/src/"
cd "$task6_ros_scratch/src"
colcon --log-base "$task6_ros_scratch/log-build" build \
  --packages-select sdr_receiver sdr_receiver_py_wrapper \
  --build-base "$task6_ros_scratch/build" \
  --install-base "$task6_ros_scratch/install"
set +u
source "$task6_ros_scratch/install/setup.bash"
set -u
colcon --log-base "$task6_ros_scratch/log-test" test \
  --packages-select sdr_receiver sdr_receiver_py_wrapper \
  --build-base "$task6_ros_scratch/build" \
  --install-base "$task6_ros_scratch/install"
colcon test-result --test-result-base "$task6_ros_scratch/build" --verbose
```

实际结果：构建 2 个包成功，耗时 43.3 秒；测试 2 个包完成，`806 tests, 0 errors, 0 failures, 3 skipped`，测试阶段耗时 19.8 秒，进程退出码为 0。构建日志同时记录了 `sdr_receiver` 生成文件相对系统时钟约超前 9.7 秒的 clock-skew 警告；该次构建和测试没有因此失败。

这些结果证明上述提交的软件测试在两个操作系统环境中通过，但不替代真实 IQ、ROS/雷达闭环或硬件验收。

## 4. 缺少 IQ 时的离线 benchmark 行为

使用 manifest 中的精确 L1 名称、但指向不存在的 IQ 路径执行：

```powershell
$env:PYTHONPATH=(Resolve-Path 'sdr_receiver_py_wrapper').Path
python -c "import sys; from sdr_receiver_py_wrapper.decoder_benchmark import main; raise SystemExit(main())" `
  --iq "$env:TEMP\task6-no-fixture\RX_BLUE_ganrao_1" `
  --manifest "sdr_receiver_py_wrapper\fixtures\manifest.json" `
  --decoders upstream,improved_v67 `
  --out "$env:TEMP\task6-missing-iq-benchmark.json"
```

实际结果：退出码为 2；标准错误输出为 `success=false`，错误原因为不能捕获不存在输入的受保护 identity；输出 JSON 文件未创建。该结果只证明缺少 IQ 时工具拒绝运行，不能产生任何解调成功率、CRC、耗时或胜负指标。

## 5. 正式 RF 验收入口和完成门

本次只运行了无硬件动作的计划命令：

```bash
bash sdr_receiver_py_wrapper/scripts/run_rf_bench.sh plan
```

计划输出确认：0 dB 起始、5 dB 步长、70 dB 上限；六组组合按 `sdr_direct`、`sdr_saw`、`sdr_lna`、`sdr_lna_saw`、`full_chain_10db`、`full_chain_20db` 顺序；最坏测量窗口数为 92；短 USB 3 和比赛 3 米 USB 各 1800 秒。`plan` 不启动 ROS、不连接 SDR，也不产生硬件通过证据。

取得授权和受控射频条件后，从当前仓库根目录执行正式入口。下方只是命令模板：所有 `<...>` 占位符都必须替换为本次运行的真实绝对路径、运行标识或实测元数据；只要仍有一个字面占位符，命令就不可执行。执行前还必须完成以下前置条件：

- 已 source `/opt/ros/humble/setup.bash` 和包含本仓库当前构建结果的 ROS workspace `install/setup.bash`，且 `ros2` 能找到两个接收包及消息接口；
- 雷达主工程已经由同一用户启动，PID 文件指向当前仍在运行的雷达进程；
- `--radar-log` 指向该进程当前写入的现有普通日志文件，并能在最终阶段停止雷达、刷新日志；
- 已完整阅读并遵守同仓库的[《SDR 分级射频硬件台架验收规程》](./rf_hardware_acceptance_zh.md)，包括发射授权、屏蔽/衰减、物理换线和证据目录要求。

模板为：

```bash
set -eo pipefail
cd "<repository-root>"
source /opt/ros/humble/setup.bash
source "<ros-workspace-install>/setup.bash"
set -u
bash sdr_receiver_py_wrapper/scripts/run_rf_bench.sh execute \
  --acknowledge I_ACKNOWLEDGE_CONTROLLED_RF_BENCH \
  --out-dir "$HOME/rf_acceptance_runs/<new-run-id>" \
  --own-team RED \
  --cable-length-m "<measured-value>" \
  --power-supply '<asset-and-rating>' \
  --tx-distance-m "<measured-value>" \
  --polarization "<measured-value>" \
  --radar-log "$HOME/radar_logs/current.log" \
  --radar-pid "$(cat "$HOME/radar_logs/current.pid")" \
  --closed-loop-source replay \
  --l1-iq "$HOME/sdr_fixtures/RX_BLUE_ganrao_1.c64"
```

正式运行必须使用默认的两个 1800 秒稳定性窗口，不能传入 `--allow-short-duration`。短时执行固定为 `NOT_ELIGIBLE_SHORT_DURATION`，不得用作硬件证据。每个候选分支必须使用新的输出目录和相同的 manifest、IQ、RF 组合、线缆、供电、距离、极化和闭环源。

只有脚本正常结束并发布可重新校验的 `completion.json`，该次运行才到达完整机器检查边界。完成证据仍必须同时满足：

- 两条 USB 窗口的采集占空比均不低于 0.99；
- `queue_drops == 0`、`libiio_timeouts == 0`，采集/设备读错误和 recorder 丢弃均为 0；
- 六组 RF 组合完整，增益只在 `linear` 后增加，任何 `clipped` 立即停止更高增益；
- confirmed L1 闭环恰好发布一次正确 `/sdr/jam_code`，雷达回调保存 key 并进入、发送第二阶段；
- `completion.json` 与当前只读 artifacts 的 identity、大小和 SHA-256 一致。

脚本在完成摘要中保持 `hardware_acceptance_claimed_by_script=false`；因此即使存在有效完成标记，仍需负责人复核物理接线、发射许可、资产编号和原始证据。

## 6. 尚不可执行的 Task 6 项目

| Task 6 条目 | 当前状态 | 缺失证据 |
| --- | --- | --- |
| 在 `codex/open-source-replacement` 重复离线、ROS、硬件验收 | `BLOCKED` | 分支引用缺失 |
| 两插件同源 L1/L2/L3 回放 | `BLOCKED` | 已批准且哈希匹配的 IQ 文件缺失；L2/L3 仍是 candidate |
| 现场负样本不误报 | `BLOCKED` | 受批准的负样本及期望诊断缺失 |
| 两分支六组 RF 同条件对比 | `NOT EVIDENCED` | 本会话未运行真实 RF；当前授权扫描范围没有 `completion.json` |
| 短 USB 3 与比赛 3 米 USB 各 1800 秒 | `NOT EVIDENCED` | 当前授权扫描范围未提供两段正式长稳 artifacts |
| L1 `/sdr/jam_code` 到雷达第二阶段闭环 | `NOT EVIDENCED` | 当前授权扫描范围未提供 confirmed L1 IQ、正式 result 和雷达日志证据 |
| 选择 production primary | `NOT ELIGIBLE` | 三项选择门：99% 长稳、上下文不误切、负样本不误报均未形成正式对比证据 |

## 7. 完成 Task 6 所需的最小输入与操作

1. 恢复或创建可审计的 `codex/open-source-replacement` 精确提交，并在独立 worktree 中确认其 HEAD。
2. 提供受批准且可由 manifest 校验的 L1/L2/L3 正样本，以及带明确预期“不得输出 key”和诊断期望的现场负样本；不得修改文件来迎合现有哈希。
3. 在两个分支分别运行 Windows/WSL 离线 benchmark 与 ROS 闭环，保存同一清单下的原始 JSON 指标。
4. 在取得发射授权、屏蔽或合规衰减条件后，按第 5 节对每个分支运行完整 RF 规程；使用相同硬件、元数据和顺序，每次使用新的输出目录。
5. 保存并校验两个分支各自的 `completion.json` 和全部只读 artifacts；任何短时、stub、人工补写或缺少完成标记的目录均排除。
6. 只比较可重放成功率、CRC 证据、误报、上下文切换、采集占空比、丢弃/超时和闭环结果；三项生产选择门全部满足后，才记录主插件决定。

在这些输入和证据齐备前，Task 6 必须保持 `INCOMPLETE`。
