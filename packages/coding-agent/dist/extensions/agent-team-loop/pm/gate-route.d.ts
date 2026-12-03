export declare const PM_GATE_ROUTING_RULE: string;
interface GateRoute {
    status: "not-applicable" | "state-unavailable" | "framework-gate";
    instruction: string;
    gate_id?: string;
    kind?: string;
    blocker?: "automation-inactive" | "p0-disabled";
}
/** Routing advice only. The framework gate handler owns authorization and effects. */
export declare function resolvePmGateRoute(projectDir: string, key: string, trigger: string): GateRoute;
export {};
//# sourceMappingURL=gate-route.d.ts.map