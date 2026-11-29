# Achieved: PM type fallback

## 系统行为变化
dp-w-type service failure now hands task classification to the owning PM. The PM uses the original card type and an applicable prepared basis; the ordinary dispatch tool can enqueue the worker. Task frontmatter, trace and receipt preserve source=pm, the reason and basis. The unavailable DP remains unavailable and receives no fabricated success receipt.

## 关键决策
Change both the ask tool and dispatch planner because either old refusal alone prevents continuation. Restrict fallback to claimed PM classification and retain material, role, card, image and write-surface gates.

## 触达面
pm/type-fallback.ts; pm/decision-tool.ts; pm/ui-bridge.ts; test/suite/pm-type-fallback.test.ts. Offline scoped verification: 105 tests and full npm run check pass. Review level is implementer self-review only.

## 遗留
Follow-up user authorized build/install. Global MW extension and linked pi dist are now rebuilt and installed; compiled ask/dispatch fallback and actual host loader pass (deployment.md). Current chat cannot send terminal input to the existing pi window; /reload in that window remains a user action and live activation is not claimed. Broader PM decision continuity stays under mw-pm-dp-continuity. Fourteen legacy triage-dispatch fixture failures reproduce identically with the HEAD dispatch implementation and are recorded as pre-existing fixture debt, outside this focused fix.

## 沉淀
No pattern or project architecture snapshot changes.
