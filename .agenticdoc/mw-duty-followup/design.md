# Design: MW duty follow-up

## §0 设计前提锚定
- spec_path: `.agenticdoc/mw-duty-followup/spec.md`
- spec_locked_at: 2026-11-18T08:58:00Z
- ac_count: 6
- ac_ids: AC-001, AC-002, AC-003, AC-004, AC-005, AC-006
- Scope: explicit limited follow-up only; original PM retains ownership, business authority, deadlines and acceptance. No pi core changes.

## §1 架构选型
### D-001 Explicit mode, not an implicit shift
| Option | Pros | Cons |
| --- | --- | --- |
| Reuse shift approval as permission for every reminder | Existing budget code | Would require fabricated shift authorization for the reported use case; rejected |
| Add explicit limited-follow-up activation alongside observation and shift | Honest authority boundary; observation remains silent | Needs separate mode/status and lifecycle tests |
Choose the second. `/duty-followup-on <project> <key>` explicitly permits status/evidence requests and requests to continue within existing original-PM authority. It cannot approve a gate, create a stage, reset a budget, or authorize new business work. `/duty-on` keeps its existing observation/registered-shift meaning.

### D-002 Existing transport plus persistent bounded supervisor
| Option | Pros | Cons |
| --- | --- | --- |
| Temporary scripts/direct file writes | Short implementation | No formal tool, no consistent lifecycle/reconciliation; rejected |
| Reuse PmChannel and OS monitor/send leases with a small persisted follow-up controller | Stable-ID spool, existing receiver and identity check | Must add original-session pin and honest transport-source labeling |
Choose existing transport. Private per-user persistence is diagnostic/outbox state, not business authorization. It is loaded only after explicit activation, under the same exclusive target leases. Restart must not resend a new ID for an uncertain delivery.

### D-003 Evidence versus receipt
`queued`, `received`, `started`, and heartbeat `working` are transport/activity observations only. File or worker-state changes are evidence candidates, never verified business completion. Status always says `businessProgress=unverified` unless independent engineering acceptance is actually consulted outside this controller. The agent receives concrete paths to inspect. An unchanged stop after a follow-up gets one no-progress escalation, not another automatic message loop. Stable-stop persistence excludes heartbeat timestamp, receipts, and the controller's own files.

Research: `evidence/research/design-followup-20261118.md`; parallel RQ-1/RQ-2 research is reused for both spec and design because the questions concern the same existing wake and transport interfaces, not duplicated research phases.

## §2 核心结构
`window_duty_extension.ts -> DutyFollowup -> StopWatch / PmChannel`
`window_duty_extension.ts -> lockDutyTarget(monitor, send)`
No reverse import, no new daemon, no business-project writes. Existing WindowDuty full-shift path remains separate.

## §3 模块划分与并行性
- C1: new `packages/multi-workers/duty_followup.ts` and `test_duty_followup.ts`; minimum optional transport-origin addition in `pm/codex-channel.ts`. Owns persisted stop/outbox/reconciliation, identity checks, stable-ID send and evidence candidates.
- C2: `window_duty_extension.ts` and a new `test/suite/mw-duty-followup.test.ts`. Owns explicit activation, current observer upgrade, status tool, busy-safe triggerTurn and session cleanup. Develops against frozen C1 interface below; final joint tests wait for C1 implementation.
- PM serial: phase docs and public `docs/mw-window-duty.md`/changelog after implementation. No production-file overlap between workers.
- R1: independent reviewer runs/readbacks both integration and existing shift tests. End-to-end AC ownership stays in this key; the two modules are not independently accepted business deliveries.

## §4 接口与集成
### 4.1 Frozen C1 interface
Exports:
```ts
interface FollowupTarget { project: string; key: string; claim: string; binding: string; session: string }
interface FollowupNotice { id: string; kind: "stop" | "no-progress" | "suspended"; summary: string }
class DutyFollowup {
  constructor(target: FollowupTarget, home?: string);
  readonly target: FollowupTarget;
  readonly watch: StopWatch;
  poll(now: number, emit: (notice: FollowupNotice) => void): void;
  status(now?: number): object;
  send(id: string, note: string, now?: number): object;
}
```
Implementation may export a concrete typed status instead of object. `poll` invokes emit only for a new/persisted pending notice. If emit throws because the supervisor is busy, the event remains pending. Emitting means the actual sendMessage call succeeded, not UI notify. `send` accepts only the current emitted stop ID (or its exact-body retry); arbitrary UUID is not a new stop. Same ID/body is idempotent; changed body/pins is refused. Persist the exact bounded message before transport. Unknown send result stays attached to its ID. `status` reconciles existing receipts without sending or treating them as progress.

### 4.2 Extension public entry points
- `/duty-followup-on <project> <key>`: connected target, not own PM/session, explicit activation; acquire monitor and send leases. Upgrade own same-target observer without taking its monitor twice. Do not silently replace a different target or a full shift.
- `/duty-on <same project> <same key>`: report existing mode/status, no duplicate timer or monitor lock. A different target requires duty-off.
- `/duty-off`: cancel timers, queued local wake, leases; preserve persisted outbox and receipts.
- `mw_duty_status {}`: actual mode, target/pins, observed state, notices, outbox/receipt and unverified business progress. No active mode is explicit, not a tool crash.
- `mw_duty_followup {id, note}`: only live explicit-follow-up mode and supervisor session. Fixed prefix says original PM must verify facts and remain inside its existing authority; note is bounded follow-up context, never a new grant. Refuse observation, offline, completed, owner/binding/session change.

### 4.3 Transport
Reuse PmChannel exclusive request creation/idempotence. Add a closed optional source label for MW follow-up; no DutyEnvelope or PmStageGrantV1 is attached or inferred. Existing callers without source remain unchanged. Validate the optional source and include it in idempotence comparison. Receiver uses the honest source label. The sender checks project/key/current claim/binding/session/phase immediately before every send. The receiver still controls when a queued message enters its own turn.

### 4.4 Persistence and stop identity
Store under the target's private PM-channel directory in a dedicated follow-up subdirectory, bound to original target identity. Do not write under Bearing `.agenticdoc`. Use atomic replace and fail closed on malformed/unexpected records. Retain stable stop identity, emitted/pending state, exact message and receipt state across reactivation. Relevant target PM/worker/evidence candidate changes may rearm a new stop; controller messages, heartbeat updates and its own receipt files must not. Activity alone cannot manufacture progress. At most one follow-up per unchanged stop plus one no-progress notice; uncertain delivery never creates a successor ID.

## §5 Function Flow
```mermaid
graph TD
    A["Explicit activate or repeat command"] -->|same target| B["Verify target and leases"]
    A -->|conflict| X["Refuse without replacing current mode"]
    B -->|valid| C["Load pinned persisted state"]
    B -->|identity invalid| X
    C -->|timer tick| D["Observe stop and reconcile receipt"]
    D -->|busy supervisor| E["Retain pending notice"]
    E -->|later idle| D
    D -->|new stable stop| F["Trigger one Agent turn"]
    F -->|followup tool| G["Revalidate identity and persist exact ID body"]
    G -->|valid| H["Idempotent channel send"]
    G -->|stale or forbidden| X
    H -->|receipt or activity| I["Business progress unverified"]
    I -->|unchanged idle| J["One no-progress escalation"]
    D -->|owner session offline done| K["Suspend sends and report once"]
    D -->|off or session change| L["Release leases and keep outbox"]
```

## §6 Coverage Matrix
| Function | Normal | Boundary | Exception | Layer |
| --- | --- | --- | --- | --- |
| Mode/status | explicit activation and same-target repeat | observe upgrade, no duplicate timers | different target/full-shift conflict | L1/L2 |
| Wake | stable idle >=45s | busy/pending event survives, unchanged dedup | offline/worker-lost once | L1/L2 |
| Send | original identity, same-ID/body retry | restart between reservation and receipt | changed body/session/owner/offline/DONE | L1/L2 |
| Progress | receipt correlation | started/working remains unverified | idle/no-evidence escalation once | L1/L2 |
| Existing shift | registered full shift | budgets/deadline | exception/refusal behavior | L1/L2 regression |

## §7 Verification Contract
- VC-001: Observation has zero triggerTurn and zero follow-up sends; mode reports observation. Layer L2. Source AC-001/005.
- VC-002: Explicit follow-up reports exact target and same-target repeat retains one timer/lease. Layer L2. Source AC-001.
- VC-003: Idle <45s causes no wake; idle >=45s causes exactly one real harness agent_start, unchanged stop causes no extra turn. Layer L1/L2. Source AC-002.
- VC-004: Busy or pending supervisor keeps the stop and wakes after idle; exceptions are visible once. Layer L1/L2. Source AC-002.
- VC-005: Real channel gets one request with stable ID/exact text and honest source; same-body retry does not create a new request; changed body is rejected. Layer L1/L2. Source AC-003.
- VC-006: Claim/binding/session/offline/DONE/unenabled/observation sends are refused without request creation. Layer L1/L2. Source AC-005.
- VC-007: queued/received/started/working reports businessProgress unverified; one later unchanged idle notice says no verified progress and does not resend. Layer L1/L2. Source AC-004.
- VC-008: Recreate controller/re-enable explicitly, reconcile persisted ID and receipt with no duplicate send or stop flood; session switch closes runtime send authority. Layer L1/L2. Source AC-003/006.
- VC-009: Existing node window-duty/watch/channel and faux full-shift suites pass unchanged; all new/modified tests pass. Layer L1/L2. Source AC-005/006.
- VC-010: Independent review examines actual source and logs; report source changes separately from live loading, requiring reload/activation evidence before asserting current-window supervision. Layer L2/process. Source AC-006.
Each test output/log supplies the exact corresponding result; do not manufacture [VERIFY] markers not actually run.

## §8 AC → VC 映射表
| AC | VC |
| --- | --- |
| AC-001 | VC-001, VC-002 |
| AC-002 | VC-003, VC-004 |
| AC-003 | VC-005, VC-008 |
| AC-004 | VC-007 |
| AC-005 | VC-001, VC-006, VC-009 |
| AC-006 | VC-008, VC-009, VC-010 |

## §9 非功能实现方案
Five-second local polling reuses current cadence; bounded summaries and filesystem reads, no provider calls from timer itself. Wake calls use Extension API only. All tests use temporary projects/home and faux provider. No actual PM messages, paid APIs, auth/global model writes, build, commits, or full vitest. Run full npm run check only in an isolated frozen copy to preserve concurrent work, with full logs; report unrelated baseline separately.

## §10 决策记录
D-001 explicit mode, D-002 reused transport, D-003 honest evidence separation. Scope unchanged from six ACs. Research findings must be absorbed before coding dispatch; unresolved interfaces are a stop, not permission to invent successful behavior.
