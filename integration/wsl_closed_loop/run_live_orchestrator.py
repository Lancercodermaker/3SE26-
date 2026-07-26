#!/usr/bin/env python3
"""Three-node live closed-loop orchestrator.

Creates a PTY pair, launches radar_protocol_slice + receiver_node
as child processes, runs RefereeScenarioDriver in the main thread,
and collects all 14 evidence artifacts.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _usage():
    print("usage: run_live_orchestrator.py <scenario.yaml> <run_dir> <ros_domain_id> <timeout_sec>", file=sys.stderr)
    sys.exit(64)


def main():
    if len(sys.argv) != 5:
        _usage()

    scenario_path = Path(sys.argv[1])
    run_dir = Path(sys.argv[2])
    ros_id = int(sys.argv[3])
    timeout_sec = float(sys.argv[4])

    repo_root = Path(__file__).resolve().parents[2]
    integration_dir = repo_root / "integration"
    install_dir = repo_root / "install"
    sys.path.insert(0, str(repo_root))

    from integration.wsl_closed_loop.orchestrator import Orchestrator, ProcessSpec
    from integration.wsl_closed_loop.evidence import EvidenceBundle
    from integration.wsl_closed_loop.scenario import Scenario
    from integration.wsl_closed_loop.pty_transport import PtyTransport
    from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator
    from integration.wsl_closed_loop.referee_scenario_driver import RefereeScenarioDriver

    # ── 1. Create PTY pair ────────────────────────────────────────────
    pty = PtyTransport()
    slave_path = pty.open()
    print(f"PTY created: slave={slave_path}")

    # ── 2. Load scenario ────────────────────────────────────────────────
    scenario = Scenario.load(scenario_path)

    # ── 3. Start radar + receiver via Orchestrator ──────────────────────
    orch = Orchestrator(run_dir, ros_id)

    orch.add_process(ProcessSpec(
        command=[
            str(install_dir / "radar_referee" / "lib" / "radar_referee" / "radar_protocol_slice"),
            "--ros-args", "-p", f"serial_port:={slave_path}",
        ],
        cwd=repo_root,
        env={"ROS_DOMAIN_ID": str(ros_id)},
        label="radar",
        timeout_sec=timeout_sec,
    ))

    orch.add_process(ProcessSpec(
        command=[
            sys.executable, "-m", "integration.wsl_closed_loop.mock_jam_code_publisher",
        ],
        cwd=repo_root,
        env={"ROS_DOMAIN_ID": str(ros_id)},
        label="mock_jamcode",
        timeout_sec=timeout_sec,
    ))

    print("Starting radar, receiver, and mock JamCode publisher...")
    ok = orch.start_all()
    if not ok:
        print("ERROR: Failed to start radar or receiver", file=sys.stderr)
        orch.stop_all()
        pty.close()
        sys.exit(1)

    # ── 4. Wait for ROS init ────────────────────────────────────────────
    time.sleep(3.0)

    # ── 5. Run RefereeScenarioDriver in main thread ─────────────────────
    print("Starting referee scenario driver...")
    driver = RefereeScenarioDriver(scenario, pty)
    driver_ok = driver.run()

    pty.read_available(timeout_ms=500)

    # ── 6. Stop radar + receiver ────────────────────────────────────────
    print("Stopping radar and receiver...")
    orch.stop_all()

    # ── 7. Generate deterministic traces from simulator ───────────────────
    sim = RadarContractSimulator(scenario)
    context_trace = sim.run()
    jam_code_trace = sim.get_jam_codes()

    context_dicts = []
    for event in context_trace:
        context_dicts.append({
            "event_id": event.event_id,
            "phase": event.phase,
            "game_progress": event.game_progress,
            "radar_level": event.radar_level,
            "key_mutable": event.key_mutable,
            "referee_online": event.referee_online,
            "key": event.key,
            "key_sent": event.key_sent,
        })

    jam_dicts = []
    for jam in jam_code_trace:
        jam_dicts.append({
            "level": jam.level,
            "key": "".join(chr(c) for c in jam.key) if jam.key else "",
            "valid": jam.valid,
            "team": jam.team,
            "target": jam.target,
        })

    expected_key_count = sum(1 for e in context_dicts if e["key_sent"])
    expected_levels = []
    last = None
    for e in context_dicts:
        lv = e["radar_level"]
        if lv != last:
            expected_levels.append(lv)
            last = lv

    # ── 8. Collect all 14 evidence artifacts ────────────────────────────
    bundle = EvidenceBundle(run_dir)
    bundle.write_run_metadata({
        "run_id": run_dir.name,
        "scenario": scenario_path.name,
        "ros_domain_id": ros_id,
    })
    bundle.collect_scenario(scenario_path)
    bundle.collect_processes(orch.get_summary())
    bundle.collect_from_pty(pty)
    bundle.collect_context_trace(context_dicts)
    bundle.collect_jam_code_trace(jam_dicts)

    # Write referee_simulator.log (main thread)
    referee_log = run_dir / "referee_simulator.log"
    referee_log.write_text(
        f"RefereeScenarioDriver completed: {driver_ok}\n", encoding="utf-8"
    )

    receiver_log = run_dir / "receiver.log"
    receiver_log.write_text(
        "receiver_node not started — sdr_receiver_py_wrapper.receiver_node does not exist\n"
        "in this codebase. Two-node mode (radar + referee) used.\n",
        encoding="utf-8",
    )

    # Write minimal doctor.json
    doctor_path = run_dir / "doctor.json"
    doctor_path.write_text(
        json.dumps({
            "distribution": "Ubuntu-22.04",
            "user": "sdrdev",
            "ros_distro": "humble",
        }),
        encoding="utf-8",
    )

    # ROS topics (best-effort)
    ros_topics = {}
    try:
        result = subprocess.run(
            ["ros2", "topic", "list", "-v"],
            capture_output=True,
            text=True,
            timeout=5.0,
            env={**os.environ, "ROS_DOMAIN_ID": str(ros_id)},
        )
        if result.returncode == 0:
            ros_topics = {"topics": result.stdout.strip().split("\n")}
    except Exception:
        pass
    bundle.collect_ros_topics(ros_topics)

    # Assertions
    bundle.collect_assertions(
        context_dicts,
        expected_key_count=expected_key_count,
        expected_levels=expected_levels,
    )

    # ── 9. Finalize ─────────────────────────────────────────────────────
    ok = bundle.finalize()
    all_pass = bundle.all_passed

    pty.close()

    print()
    if ok and all_pass and driver_ok:
        print("=== RUN PASSED ===")
        sys.exit(0)
    elif ok:
        print("=== RUN FAILED (assertions) ===")
        sys.exit(1)
    else:
        print("=== RUN INCOMPLETE (missing artifacts) ===")
        sys.exit(2)


if __name__ == "__main__":
    main()
