# BITDEX — BLK-05 DEMO Experiment Readiness Checklist
Generated UTC: 2026-12-20T12:33:00Z
Status: LOCKED (experiment_lock.json authorized=false, REAL_TRADING_PERMANENTLY_LOCKED=true)

## Mandatory Pre-Authorization Gates
- [ ] **BLK-01 Closed:** Written/authenticated Exness confirmation for 17000694512 (dx.2.trial.raw) confirming 1:2000 vs 1.0% margin precedence and 0% hedged margin.
- [ ] **BLK-02 Closed:** Fresh 3-year Bid/Ask EURUSD validation passed under Command 36 pre-registered protocol (fresh_data_validation_protocol.md).
- [x] **BLK-03 Patched:** Command 46 canonical margin engine, fail-closed guard, and persistent HTTP pool staged & verified (py_compile OK, 18/18 watchdog, 7/7 safety/mock).
- [ ] **BLK-04 Closed:** Run /opt/bitdex-research-v2/data/command35/december30_acceptance_test_suite.py after 2026-12-30T20:05:45Z and achieve ACCEPTED.
- [ ] **BLK-05 Sign-Off:** Explicit operator authorization updating experiment_lock.json (account 17000694512 only; customer 17000109575 read-only; real 16000629657 permanently locked).
