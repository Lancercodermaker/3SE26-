# L4 RF Transmitter Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` to implement this plan task-by-task. Every production change follows TDD: write a failing test, observe the expected failure, then implement the smallest fix.

**Goal:** Close the P0/P1/P2 findings from the L4 RF transmitter review without transmitting RF, while making the documented CLI and evidence contract executable and source-authentic.

**Architecture:** Keep the transmitter split into typed input loaders, a safety-checked runner, and a narrow device adapter. Put the arm check in both the orchestration layer and the device boundary, bound the actual sample buffer to the requested duration, and make evidence derive source identity and input hashes from validated immutable inputs rather than caller-provided labels.

**Tech Stack:** Python 3.10+, NumPy, standard-library JSON/hashlib/dataclasses, pytest, optional `pyadi-iio`; all verification is dry-run or fake-device only.

## Locked boundaries

- Work only in `E:/3SE26-worktrees/l4-rf-transmitter` on `codex/l4-rf-transmitter`.
- Never call a non-dry-run device, instantiate a real Pluto for a run, or execute RF transmission.
- Do not edit `wsl-protocol-integration` or `E:/sdr`.
- Preserve the two source kinds: `official_iq` is accepted only from a hash-verified manifest; `synthetic_vector` is accepted only from a validated fixture/vector loader.
- `assertions.json` remains the only PASS/FAIL source, and every failure path must write it after a best-effort stop.

### Task 1: Harden safety and the device boundary

**Files:** modify `src/rf_transmitter/safety.py`, `src/rf_transmitter/device.py`, `src/rf_transmitter/runner.py`; test `tests/test_safety.py`, `tests/test_runner.py`.

- [ ] Add failing tests that direct `PlutoTxDevice.transmit(..., dry_run=False, arm_token=bad)` rejects before calling the fake backend, that `TransmitterRunner` passes the token, that a request with an oversized IQ peak or gain outside the controlled range is rejected, and that the transmitted sample count is at most `floor(duration_s * sample_rate_hz)`.
- [ ] Run those focused tests and confirm they fail for the missing token argument, missing waveform validation, and unbounded buffer.
- [ ] Add one shared exact arm-token constant/check, extend `TxDevice.transmit` with `arm_token`, enforce it inside both runner validation and the Pluto adapter, validate gain and finite IQ peak, and slice the samples before transmit. Keep dry-run hardware-free and stop in `finally`.
- [ ] Run focused safety/runner tests, then the full suite.
- [ ] Commit `feat: harden transmitter safety boundary`.

### Task 2: Make input provenance unforgeable at the loader/evidence boundary

**Files:** modify `src/rf_transmitter/models.py`, `src/rf_transmitter/manifest.py`, `src/rf_transmitter/official_iq.py`, `src/rf_transmitter/evidence.py`; test `tests/test_manifest.py`, `tests/test_official_iq.py`, `tests/test_evidence.py`, `tests/test_runner.py`.

- [ ] Add failing tests showing `prepare_official_waveform` cannot receive an arbitrary `Path`, official waveform provenance contains manifest ID and verified SHA-256, malformed source/provenance cannot be finalized, and each assertion carries the immutable source kind and input hash.
- [ ] Run the focused tests and observe the expected API/schema failures.
- [ ] Change official preparation to accept `OfficialIqInput` produced by `load_official_iq_manifest`, resolve relative manifest paths deterministically, and construct provenance from the verified manifest. Validate `Waveform` source kind/provenance in the model and make evidence accept only the typed source kinds with required hashes; reject synthetic-to-official relabeling.
- [ ] Run focused tests and the full suite.
- [ ] Commit `feat: bind evidence to verified input provenance`.

### Task 3: Connect the CLI and both loaders through the runner

**Files:** modify `src/rf_transmitter/cli.py`, `src/rf_transmitter/synth.py`, `src/rf_transmitter/airframe.py`, `src/rf_transmitter/runner.py`, `pyproject.toml`; test `tests/test_cli.py`, `tests/test_airframe.py`, `tests/test_runner.py`.

- [ ] Add failing tests for loading the checked-in synthetic JSON fixture, the CLI `main()` dry-run path creating evidence, manifest-backed official loading, and the console-script entry point metadata.
- [ ] Run the focused tests and confirm the missing loader/main/entry point behavior fails.
- [ ] Add a fixture loader that validates 15-byte payloads and records the fixture SHA-256, implement `cli.main()` with dry-run default and explicit transmit/arm arguments, construct profiles and a fake/device adapter without running hardware in tests, and register `rf-transmitter = rf_transmitter.cli:main`.
- [ ] Run CLI/airframe/runner tests and then the full suite, without using `--transmit`.
- [ ] Commit `feat: connect the safe headless CLI execution path`.

### Task 4: Finalize failures, run identity, and fixture coverage

**Files:** modify `src/rf_transmitter/evidence.py`, `src/rf_transmitter/runner.py`, `src/rf_transmitter/cli.py`; test `tests/test_runner.py`, `tests/test_evidence.py`, `tests/test_cli.py`, `tests/test_airframe.py`.

- [ ] Add failing tests for device exceptions producing `assertions.json` with `passed: false` and a safe failure reason, unique run directories, and the JSON fixture being the actual source of the cross-payload assertion.
- [ ] Run those tests and confirm failure evidence is missing or hard-coded PASS.
- [ ] Implement best-effort stop plus failure finalization, unique run IDs, stable failure reasons, and fixture-backed vector loading; ensure normal completion does not hard-code the oracle result and caller cannot override source identity.
- [ ] Run the full suite and inspect generated temporary evidence only; do not add evidence artifacts to Git.
- [ ] Commit `fix: preserve failure evidence and fixture provenance`.

### Task 5: Add repository EOL policy and operator documentation

**Files:** create `.gitattributes`; modify `docs/l4_rf_operator_zh.md`, `tests/test_acceptance_contract.py`.

- [ ] Add a failing policy test for a repository-wide LF rule and a documentation check that the CLI dry-run and failure-evidence behavior are documented.
- [ ] Run the policy/documentation tests and observe the missing policy/check.
- [ ] Add `* text=auto eol=lf` plus explicit binary rules for IQ/evidence artifacts, update the Chinese runbook with the real CLI flow and safe failure semantics, and keep the T2 template non-executable.
- [ ] Run `git diff --check`, the full pytest suite in the available project runtime, and inspect `git status` for only intended source/test/doc changes.
- [ ] Commit `chore: define L4 repository line ending policy`.

## Final verification

- Run the complete test suite with `pytest -q` from the project environment.
- Run `git diff --check` and `git status --short`.
- Confirm no command used `--transmit`, no hardware adapter was instantiated for a run, no files under `wsl-protocol-integration` or `E:/sdr` changed, and no generated IQ/evidence files are tracked.
- Dispatch a final spec-compliance review followed by a code-quality review before declaring the branch ready.
