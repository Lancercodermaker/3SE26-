```markdown
# 3SE26 SDR Closed-Loop — Cross-Validation Prompt

Execute the following as your primary task. You are the **independent review agent** for this project. The primary agent claims completion of all 12 Tasks in the Prometheus plan with all gates green. Your job is to **independently reproduce and verify** — do not trust any prior conclusions.

---

## Project Background

RoboMaster 2026 Radar SDR passive-receive engineering project. Windows + WSL2 Ubuntu 22.04 three-node local closed-loop:

- Node 1: PTY referee simulator (`RefereeScenarioDriver`)
- Node 2: Production `radar_protocol_slice` (C++ protocol slice)
- Node 3: Passive receiver (`sdr_receiver_py_wrapper`, **hard constraint: must NOT know about A5/PTY/0x020E/0x0301/0x0121**)

Objective: Use L0–L3 machine evidence to prove that official recordings, when processed through the real receiver + ROS2 + production radar code, form a V1.3.1-compliant type-2 key-verification closed loop.

---

## Verification Checklist (Execute in Order, Do Not Skip)

### V1. Baseline Test Reproduction

**L0 — Unit Tests + GoogleTest**
```bash
cd /mnt/e/3SE26-worktrees/wsl-protocol-integration
source /opt/ros/humble/setup.bash
python3 -m pytest integration/test/ -q \
  --ignore=integration/test/test_live_protocol_slice.py \
  --ignore=integration/test/test_closed_loop_scenarios.py \
  --ignore=integration/test/test_wsl_entrypoints.py
colcon test --packages-select radar_referee --event-handlers console_direct+
```
Expected: 131 Python passed; 95 C++ passed, 0 failures.

**Note**: C++ GoogleTest `SerialConfiguration.bounded_open_timeout_returns_false` may display negative elapsed time (e.g. `-7190 ms`). This is a pre-existing environment/timer artifact; the test itself passes. Do not flag as a new issue.

**L1 — Contract Simulator**
```bash
python3 -m pytest integration/test/test_radar_contract_simulator.py \
  integration/test/test_context_trace_parity.py -q
```
Expected: 16 passed, 0 failures.

**L2 — Live PTY**
```bash
python3 -m pytest integration/test/test_live_protocol_slice.py \
  integration/test/test_closed_loop_scenarios.py -q
```
Expected: 16 passed, 0 failures. Skip if WSL is unavailable, but do not report a fake pass.

**L3 — Recording Evidence Contract**
```bash
python3 -m pytest integration/test/test_recording_evidence_contract.py -q
```
Expected: 33 passed. If `E:\录波\manifest.json` exists, run:
```bash
RECORDING_MANIFEST=/mnt/e/录波/manifest.json \
bash tools/wsl/closed_loop.sh run-suite L3
```
Expected: 17/17 recording validations passed.

### V2. Decoupling Constraint (Hard Constraint, Must Not Violate)

Verify zero coupling between receiver source and radar/PTY protocol:
```bash
cd /mnt/e/3SE26-worktrees/wsl-protocol-integration
git diff 63fac0c..HEAD -- sdr_receiver_py_wrapper | \
  grep -E '0x020E|0x0301|0x0121|/dev/pts'
```
Expected: **No output whatsoever**. If any match appears, immediately mark as FAIL and halt.

### V3. WSL Safety Constraint

Verify that the current session has **NOT** performed:
- `wsl --unregister` on any distribution
- Deletion or overwrite of snapshots, users, home directories, or historical evidence
- Modification of Windows network, firewall, proxy, or DNS settings
- Running any of the three nodes as root
- System-level changes not listed in the approved bootstrap plan

Verification commands:
```bash
id -u       # Expected: != 0
whoami      # Expected: sdrdev or normal user

# Run doctor for environment diagnostics
bash tools/wsl/closed_loop.sh doctor
```
Expected: `doctor` outputs JSON containing `"username": "sdrdev"`, `"uid": 1000`, and no errors.

### V4. Evidence Integrity Spot Check

Check all `run-live` directories (incomplete runs cleaned; only complete evidence remains):
```bash
ls -t integration/runs/ | head -5
```

For each directory, verify:
1. `assertions.json` exists and top-level `"pass": true`
2. `artifact_sha256.json` exists and artifacts count = 13
3. `serial_rx.bin` is non-empty (size > 0)
4. `radar.log` is non-empty

Sample verification script:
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

### V5. Commit & Branch Status

```bash
cd /mnt/e/3SE26-worktrees/wsl-protocol-integration
git log --oneline -5
git status --short
```
Expected:
- HEAD is on `codex/wsl-protocol-integration` branch
- Recent commits include `d117061` (F8 handoff), `93c2633` (oracle strong assertion), `cc187a2` (LF normalization), `fe88028` (doctor command), and `304e699` (Tasks 9-12)
- `git status --short` shows only `?? integration/runs/` (sole expected untracked directory)

### V6. Machine Assertions Are Immutable

Verify `assertions.json` is the sole PASS/FAIL authority:
- No fallback using log text instead of JSON assertions
- No misclassification of `candidate` recordings as `confirmed_oracle`
- No weakening of failed assertions

Spot-check `integration/test/test_recording_evidence_contract.py`:
```bash
grep -n 'candidate\|confirmed_oracle\|context_negative\|fault' \
  integration/test/test_recording_evidence_contract.py | head -20
```
Confirm four classifications have independent assertions and `confirmed_oracle` strongly asserts `fcYqTc` — specifically: when `expected_jamcodes` is present, `synthetic_key` must exactly match one of them (e.g., `"fcYqTc"`), not just any non-empty key.

---

## Output Format

Reply using this structure after completion:

```
## Cross-Validation Results

### Execution Environment
- Agent: <your name>
- Time: <current time>
- Branch: <git branch>
- HEAD: <commit SHA>

### Itemized Verification

| Check | Command | Result | Evidence |
|-------|---------|--------|----------|
| L0 tests | ... | PASS/FAIL | <output summary> |
| L1 tests | ... | PASS/FAIL | <output summary> |
| L2 tests | ... | PASS/FAIL | <output summary> |
| L3 tests | ... | PASS/FAIL | <output summary> |
| Decoupling | ... | PASS/FAIL | <grep output> |
| WSL Safety | ... | PASS/FAIL | <doctor output> |
| Evidence Integrity | ... | PASS/FAIL | <spot-checked dirs> |
| Commit Status | ... | PASS/FAIL | <git status> |

### Issues Found (if any)

<List each. Write "No issues diverging from constraints found." if none.>

### Conclusion

- [ ] Primary Agent's "All 12 Tasks complete" claim **verified**
- [ ] Suggested **additional verification items**: <if any>
- [ ] **Blocking issue** requiring rollback/fix: <if any>
```

---

## Key Principles

1. **Independent verification**: Every command must be executed in your own shell. Do not trust screenshots from the primary agent.
2. **Block on failure**: If V2 (decoupling) or V3 (WSL safety) FAIL, stop immediately without continuing to V4–V6.
3. **Evidence only**: Only trust output from `pytest`, `colcon test-result`, `grep`, `git status` that you ran yourself.
4. **No code changes**: You are a reviewer. Do not commit code or modify configuration. Read-only verification.
5. **Time budget**: Full verification takes ~10–20 minutes (L0–L3 serial). If environment is missing (e.g. WSL/recordings), record SKIP and note impact.
```

Copy everything above to send directly to Claude / Cursor / Codex CLI / OpenCode / etc.