## Objective

Implement the approved L4 dual-engine SDR transmitter in an isolated repository: (1) hash-verified official IQ replay and (2) deterministic V1.5 2-GFSK synthetic vectors, both through one arm-gated headless transmitter and source-separated evidence pipeline.

## Current Status

- Design and detailed TDD implementation plan are complete and approved; no transmitter functionality has been implemented.
- An isolated local Git clone/worktree exists at `E:\3SE26-worktrees\l4-rf-transmitter` on `codex/l4-rf-transmitter`.
- Design commit: `ca79a35`; plan commit: `1f5723e`.
- The local branch was not pushed: the local Git process could not acquire GitHub credentials (`SEC_E_NO_CREDENTIALS`). Do not retry push without valid credentials.

## Frozen Decisions

- Use a dual-engine design. Official IQ is replayed as IQ, not regenerated from decoded bytes. Synthetic 2-GFSK vectors prove controlled conformance/robustness only and must never be labelled official compatibility.
- Preserve the user’s 15-byte air-payload, bit/byte-order and cross-packet example as a synthetic fixed test vector.
- Keep current software closed-loop worktree and `E:\sdr` legacy transmitter/GUI untouched. Any future reuse is an explicit imported commit, never a relative-path runtime dependency.
- RF transmission is dry-run by default and requires an explicit per-run arm token. First hardware use is limited to shielded, cabled, or sufficiently attenuated controlled conditions.
- Official recordings, generated IQ, device state, and evidence must stay out of Git; manifests, test vectors, code and documentation may be committed.

## Important Files

- `E:\3SE26-worktrees\l4-rf-transmitter\docs\superpowers\specs\2026-07-27-l4-rf-transmitter-design.md` - approved architecture and acceptance constraints.
- `E:\3SE26-worktrees\l4-rf-transmitter\docs\superpowers\plans\2026-07-27-l4-rf-transmitter.md` - source of truth for eight TDD implementation tasks; execute in order.
- `E:\sdr\iq_transmitter\SDR_GUI_v2.0\Release_Package\transmitting_messages_test_version.py` - read-only historical reference only; do not modify it.
- `C:\Users\Fancy\Desktop\Robomaster\RoboMaster 2026 机甲大师超级对抗赛比赛规则手册V1.5.0（20260519）.pdf` - source rules: printed pp. 119-121 and 149-152.

## Open Questions Or Risks

- Exact native sample rate/format/metadata of each official IQ recording must be confirmed before T2. Deterministic resampling is allowed only when its provenance is recorded.
- T2/T3 need separately granted operator authorization at execution time. This handoff does not authorize an RF transmission.
- GitHub push remains credential-blocked, but local commits are safe and isolated.

## Next Step

Use `executing-plans` for inline implementation of Tasks 1-8 in the approved plan, stopping before any non-dry-run RF transmission.
