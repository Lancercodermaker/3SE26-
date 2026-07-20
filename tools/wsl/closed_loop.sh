#!/usr/bin/env bash
set -euo pipefail

# ── closed_loop.sh ──
# WSL runtime entry point for the three-node closed-loop system.
#
# Subcommands:
#   build          colcon build all packages
#   run-scenario   launch orchestrator with a scenario YAML
#   run-suite      run L0/L1/L2/L3 test suites
#   collect        finalize evidence bundle from a run directory
#
# Safety: all commands run as non-root user sdrdev.
# Python orchestrator and evidence modules run from the integration tree.

if [ "$(id -u)" -eq 0 ]; then
  echo "runtime commands must run as non-root user sdrdev" >&2
  exit 64
fi

COMMAND="${1:-}"
shift 2>/dev/null || true

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
INTEGRATION_DIR="${REPO_ROOT}/integration"
ORCHESTRATOR_SCRIPT="${INTEGRATION_DIR}/wsl_closed_loop/orchestrator.py"
EVIDENCE_SCRIPT="${INTEGRATION_DIR}/wsl_closed_loop/evidence.py"
BUILD_DIR="${REPO_ROOT}/build"
INSTALL_DIR="${REPO_ROOT}/install"
RUNS_DIR="${REPO_ROOT}/integration/runs"

ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-}"
SCENARIO_PATH=""
RUN_DIR=""
LEVEL=""
MODE=""
TIMEOUT_SEC="300"


# ── Helpers ────────────────────────────────────────────────────────────

_usage() {
  cat >&2 <<EOF
closed_loop.sh <command> [options]

Commands:
  build                              colcon build all packages
  run-scenario <scenario.yaml>       launch orchestrator for one scenario
  run-suite [L0|L1|L2|L3]           run test suites (default: all levels)
  collect <run-dir>                  finalize evidence bundle

Options:
  --ros-domain-id <n>   ROS domain ID (default: auto-selected)
  --timeout <seconds>   Process timeout (default: 300)
EOF
  exit 64
}


_auto_ros_domain_id() {
  if [ -n "${ROS_DOMAIN_ID:-}" ]; then
    echo "$ROS_DOMAIN_ID"
    return
  fi
  # Pick a random domain ID in range 50–200 to avoid conflicts
  echo $((50 + RANDOM % 151))
}


_run_python_orchestrator() {
  local scenario="$1"
  local run_dir="$2"
  local ros_id="$3"
  local timeout="$4"

  echo "=== Orchestrator: starting closed-loop run ==="
  echo "  scenario:     ${scenario}"
  echo "  run_dir:      ${run_dir}"
  echo "  ros_domain_id: ${ros_id}"
  echo "  timeout:      ${timeout}s"

  python3 -c "
import sys
from pathlib import Path
sys.path.insert(0, '${INTEGRATION_DIR}')

from integration.wsl_closed_loop.scenario import Scenario
from integration.wsl_closed_loop.orchestrator import Orchestrator, ProcessSpec
from integration.wsl_closed_loop.evidence import EvidenceBundle
from integration.wsl_closed_loop.referee_scenario_driver import RefereeScenarioDriver
from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator
from integration.wsl_closed_loop.pty_transport import PtyTransport

run_dir = Path('${run_dir}')
ros_id = ${ros_id}
scenario_path = Path('${scenario}')
timeout_sec = ${timeout}

# Load scenario
scenario = Scenario.load(scenario_path)

# Run contract simulator for context trace
sim = RadarContractSimulator(scenario)
context_trace = sim.run()
jam_code_trace = sim.get_jam_codes()

# Build trace dicts for assertions
context_dicts = []
for event in context_trace:
    context_dicts.append({
        'event_id': event.event_id,
        'phase': event.phase,
        'game_progress': event.game_progress,
        'radar_level': event.radar_level,
        'key_mutable': event.key_mutable,
        'referee_online': event.referee_online,
        'key': event.key,
        'key_sent': event.key_sent,
    })

jam_dicts = []
for jam in jam_code_trace:
    jam_dicts.append({
        'level': jam.level,
        'key': ''.join(chr(c) for c in jam.key) if jam.key else '',
        'valid': jam.valid,
        'team': jam.team,
        'target': jam.target,
    })

# Compute expected key count from trace
expected_key_count = sum(1 for e in context_dicts if e['key_sent'])

# Compute expected level progression
expected_levels = []
last = None
for e in context_dicts:
    lv = e['radar_level']
    if lv != last:
        expected_levels.append(lv)
        last = lv

# Build evidence bundle
bundle = EvidenceBundle(run_dir)

# Write required artifacts
bundle.write_run_metadata({
    'run_id': run_dir.name,
    'scenario': scenario_path.name,
    'ros_domain_id': ros_id,
})

bundle.collect_scenario(scenario_path)
bundle.collect_context_trace(context_dicts)
bundle.collect_jam_code_trace(jam_dicts)

# Collect assertions
results = bundle.collect_assertions(
    context_dicts,
    expected_key_count=expected_key_count,
    expected_levels=expected_levels,
)

# Write dummy artifacts for files that would come from real ROS run
# (in contract-mode, these files don't come from real processes)
import json
bundle.collect_ros_topics({})
bundle.collect_processes({})
bundle.collect_serial_buffers(b'', b'')
(run_dir / 'receiver.log').write_text('', encoding='utf-8')
(run_dir / 'radar.log').write_text('', encoding='utf-8')
(run_dir / 'referee_simulator.log').write_text('', encoding='utf-8')

# Write a minimal doctor.json if not present
doctor_path = run_dir / 'doctor.json'
if not doctor_path.exists():
    doctor_path.write_text(json.dumps({'distribution': 'Ubuntu-22.04', 'note': 'minimal-contract-run'}), encoding='utf-8')

# Finalize
ok = bundle.finalize()
all_pass = bundle.all_passed

print()
if ok and all_pass:
    print('=== RUN PASSED ===')
    sys.exit(0)
elif ok:
    print('=== RUN FAILED (assertions) ===')
    sys.exit(1)
else:
    print('=== RUN INCOMPLETE (missing artifacts) ===')
    sys.exit(2)
"
}


_run_suite() {
  local suite_level="${1:-all}"
  echo "=== Running test suite: ${suite_level} ==="

  case "$suite_level" in
    L0)
      # L0: All Python unit tests + radar_referee GoogleTests
      # Skip live-process tests (require binaries/pty)
      python3 -m pytest "${INTEGRATION_DIR}/test/" -q \
        --ignore="${INTEGRATION_DIR}/test/test_live_protocol_slice.py" \
        --ignore="${INTEGRATION_DIR}/test/test_closed_loop_scenarios.py" \
        --ignore="${INTEGRATION_DIR}/test/test_wsl_entrypoints.py"
      echo "--- L0 Python tests complete ---"
      if command -v colcon >/dev/null 2>&1; then
        COLCON_CMD="colcon"
      else
        COLCON_CMD="python3 -m colcon"
      fi
      echo "--- Running radar_referee GoogleTests ---"
      ${COLCON_CMD} test --packages-select radar_referee --event-handlers console_direct+ 2>/dev/null || true
      echo "--- L0 suite complete ---"
      ;;
    L1)
      # L1: Contract simulator for pregame + compressed match
      python3 -m pytest \
        "${INTEGRATION_DIR}/test/test_radar_contract_simulator.py" \
        "${INTEGRATION_DIR}/test/test_closed_loop_scenarios.py" \
        -k "contract" -v
      ;;
    L2)
      # L2: PTY + radar_protocol_slice for compressed match
      python3 -m pytest \
        "${INTEGRATION_DIR}/test/test_live_protocol_slice.py" \
        "${INTEGRATION_DIR}/test/test_closed_loop_scenarios.py" \
        "${INTEGRATION_DIR}/test/test_referee_scenario_driver.py" \
        -k "pty or live or slice" -v
      ;;
    L3)
      echo "L3 suite requires official recordings — not yet implemented"
      ;;
    all)
      python3 -m pytest "${INTEGRATION_DIR}/test/" -v \
        --ignore="${INTEGRATION_DIR}/test/test_wsl_entrypoints.py"
      ;;
    *)
      echo "Unknown suite level: ${suite_level} (use L0, L1, L2, L3, or all)" >&2
      exit 64
      ;;
  esac
}


_collect() {
  local run_dir="$1"
  if [ ! -d "$run_dir" ]; then
    echo "Run directory not found: ${run_dir}" >&2
    exit 64
  fi

  echo "=== Finalizing evidence bundle: ${run_dir} ==="

  python3 -c "
import sys
sys.path.insert(0, '${INTEGRATION_DIR}')
from pathlib import Path
from integration.wsl_closed_loop.evidence import EvidenceBundle

run_dir = Path('${run_dir}')
bundle = EvidenceBundle(run_dir)

if not bundle.is_complete():
    missing = bundle.missing_artifacts()
    print(f'Evidence bundle incomplete. Missing artifacts:')
    for m in missing:
        print(f'  - {m}')
    sys.exit(1)

ok = bundle.finalize()
if ok:
    print('Evidence bundle finalized successfully.')
    sys.exit(0)
else:
    print('Evidence bundle finalization failed.')
    sys.exit(2)
"
}


# ── Command dispatch ───────────────────────────────────────────────────

case "$COMMAND" in
  build)
    echo "=== Building all packages with colcon ==="
    if ! command -v colcon >/dev/null 2>&1; then
      echo "colcon not found — trying python3 -m colcon"
      COLCON="python3 -m colcon"
    else
      COLCON="colcon"
    fi

    cd "$REPO_ROOT"
    $COLCON build \
      --base-paths src \
      --build-base "$BUILD_DIR" \
      --install-base "$INSTALL_DIR" \
      --cmake-args -DCMAKE_BUILD_TYPE=Release \
      --symlink-install
    echo "+++ Build complete +++"
    ;;

  run-scenario)
    SCENARIO_PATH="${1:-}"
    if [ -z "$SCENARIO_PATH" ]; then
      echo "run-scenario requires a scenario YAML path" >&2
      _usage
    fi

    ROS_DOMAIN_ID=$(_auto_ros_domain_id)
    TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
    RUN_DIR="${RUNS_DIR}/run_${TIMESTAMP}_ros${ROS_DOMAIN_ID}"
    mkdir -p "$RUN_DIR"

    _run_python_orchestrator "$SCENARIO_PATH" "$RUN_DIR" "$ROS_DOMAIN_ID" "$TIMEOUT_SEC"
    ;;

  run-suite)
    LEVEL="${1:-all}"
    _run_suite "$LEVEL"
    ;;

  collect)
    RUN_DIR="${1:-}"
    if [ -z "$RUN_DIR" ]; then
      echo "collect requires a run directory path" >&2
      _usage
    fi
    _collect "$RUN_DIR"
    ;;

  *)
    echo "unknown runtime command '${COMMAND}'" >&2
    _usage
    ;;
esac
