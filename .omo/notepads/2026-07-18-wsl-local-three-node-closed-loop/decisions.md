# Decisions

## 2026-07-20 Execution strategy

- Wave 1 (PARALLEL): Tasks 4 (JamKeyTransaction), 6 (Scenarios+A5 codec), 8 (Receiver gates)
  - All three are independent — no file conflicts, no input dependencies
- Wave 2 (PARALLEL): Tasks 5 (Serial config+slice), 7 (PTY driver), 9 (Contract simulator)
  - Task 5 depends on Task 4 (links JamKeyTransaction.cpp)
  - Task 7 depends on Task 6 (imports scenario model)
  - Task 9 depends on Task 6 (imports scenario model)
- Wave 3: Task 10 (Orchestrator) — depends on Tasks 7, 9
- Wave 4: Task 11 (L0-L2 proof) — depends on Tasks 4-10
- Wave 5: Task 12 (L3 + handoff) — depends on Tasks 10-11
