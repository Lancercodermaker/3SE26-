# Learnings

## 2026-07-20 Task 4 Start: Current codebase state

- Task 3 committed: 63141089 — FrameStreamParser + CRC fix
- Task 1 committed: 2cdb35e — rollback point
- Task 2 files exist on disk (tools/, integration/) but are UNCOMMITTED
- Current sendKey() has two-phase approach that must be replaced:
  - Phase 1: password_cmd=2, empty key, triggered by game_progress==4 && !jamMutex
  - Phase 2: password_cmd=3, with key data, triggered by _password_updated
- V1.3.1 spec requires: ALWAYS type-2 (user_data[1]=2), single send per level/key, 10s cooldown, success only after 0x020E level rise
- FrameStreamParser pattern: push() returns vector of complete frames, reset() clears
- WSL commands: wsl.exe -d Ubuntu-22.04 -- bash -lc "..."
- Baseline: 795 passed, 11 skipped (sdr_receiver_py_wrapper)

## 2026-07-20 Task 6 Complete: Canonical match scenarios and V1.3.1 A5 codec

### Files created
- `integration/wsl_closed_loop/__init__.py` — empty
- `integration/wsl_closed_loop/scenario.py` — Phase enum, MatchEvent dataclass, Scenario loader/validator
- `integration/wsl_closed_loop/a5_codec.py` — CRC8/CRC16 (exact CRC.cpp replica), game-state/0x020E/0x0301 codec, fault builders
- `integration/scenarios/pregame_self_check.yaml` — pregame L3 self-check (~5s), L3→L1 reset, zero JamCode
- `integration/scenarios/compressed_full_match.yaml` — full lifecycle ~60s logical time, synthetic K1/K2/K3
- `integration/scenarios/realtime_seven_minute_match.yaml` — 420s real-time match, same lifecycle
- `integration/scenarios/multi_match_stability.yaml` — 3 complete match cycles with ended→offline resets
- `integration/scenarios/a5_faults.yaml` — CRC8/CRC16/truncate/length/noise fault injection + recovery
- `integration/test/test_scenario.py` — 7 schema validation tests
- `integration/test/test_a5_codec.py` — 23 byte-level codec tests

### Key implementation details
- CRC8/CRC16 tables and algorithms copied verbatim from `src/radar_referee/src/CRC.cpp`
- 0xA5 frame: SOF(1) + data_length(2 LE) + seq(1) + CRC8(1) + cmd_id(2) + data(n) + CRC16(2 LE: low,high)
- 0x020E radar_info byte: bits 3-4 = radar_level, bit 5 = key_mutable
- 0x0301 key verification: data_cmd_id=0x0121, receiver_id=0x8080, user_data[1]=2 (type-2)
- Scenario validation: monotonic time, forward-only phase ordering (ended→offline reset allowed), L3→L1 transition when continuing past pregame, key format (6 alphanumeric), level/key progression
- Module is standalone — no imports from sdr_receiver_py_wrapper, radar_referee, ROS, or rclpy

### Test results
- 30/30 tests pass (7 scenario + 23 codec)
- No modifications to existing files outside integration/
