# Spec: PM dispatch type fallback

## §0 Goal Alignment
预期收益：dp-w-type 不可用时，合法 PM 的原始任务卡仍可派发，来源明确记录为 PM。
Support the project goal of PM-managed parallel workers: a failed classification service must not stall otherwise authorized dispatch. Preserve file coordination, worker isolation and all claim/write/capability checks. Expected benefit: a valid PM card reaches the worker queue during dp-w-type outages, with honest provenance.

## Scope
Implement only the dp-w-type slice explicitly requested by the user. Existing mw-pm-dp-continuity contains the broader requirements discussion; this focused key leaves its draft unchanged. The PM selects from existing types using original card material and an applicable prepared basis. No synthetic model answer, decision_id or lifecycle receipt is permitted.

## Acceptance
AC-001: An owned PM dp-w-type request that fails at the service hands type selection back to the PM without a human-wait directive or tool-loop termination. Other decision points and forbidden callers retain their gates.
AC-002: With a claimed key, matching card type, valid original material and applicable prepared basis, service unavailability permits dispatch using the PM-selected type. Missing/invalid preparation, foreign claim, mismatching card, and image capability failure remain refused.
AC-003: Fallback task and receipt record source=pm, type, failure reason and basis; no fabricated decision header or successful DP lifecycle facts.
AC-004: Offline targeted regressions pass and npm run check completes; report any pre-existing failures accurately. No real model calls, build, install or commit in this scope.

## Memory feedforward
### 可复用资产
Reuse decide-policy validators, claimedPmKey, original dispatch card sections, task frontmatter and trace writer, and the faux-provider suite harness.
### 需规避坑点
P-005: wire the provenance writer into the actual task path, not just a helper test. P-003/B-001: compute complete edits before writing. Preserve failure facts and use bounded attempts; never fabricate a DP authorization.
