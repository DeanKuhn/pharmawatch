# 016 — Conservative dedup: merge possible duplicates, flag rather than drop

**Date:** 2026-12-13

**Context:** v1.0 dedup keeps the latest caseversion per caseid and breaks ties by data richness. Duplicate filings under different caseids remain. Duplicates cluster on particular drug–reaction pairs (litigation, literature, stimulated reporting), so they inflate `a` more than the margins and can create false signals.

**Decision:** "Conservative" means duplicates must not be able to create a signal. When two reports could be the same case, they are merged, accepting some loss of real cases. This mirrors IC025: the lower bound is reported, and a signal that survives aggressive dedup stands. Matching is deterministic (a fingerprint of case fields, grouped exactly), not similarity-based. Duplicates are flagged with a `dup_group_id`, not dropped, and signals are computed under both v1.0 dedup and aggressive dedup so the number of affected signals is visible. Missing-field handling (null as wildcard vs null matches null) is decided per field from measurement.

**Rejected:** embedding/vector similarity (thresholds and model versions make it non-deterministic and hard to explain); dropping suspected duplicates outright (loses the before/after evidence).

**Consequences:** `srv_signals` gains aggressive-dedup columns and a survives-dedup flag. Some real cases will be merged; the methods page must say so. The same flag-not-drop pattern is the template for lawyer-filed reports in v1.2. Plan: `docs/v1.1_plan.md` phase 3.
