/**
 * BadgeComponent.js
 * Standardized status badges and indicators for 5-trigger states, scopes, and patch levels.
 */
class BadgeComponent {
  static formatTriggerState(state, consecutiveFailures = 0, consecutiveHealthy = 0, detail = "") {
    if (!state) return '<span class="badge">-</span>';
    const s = state.toUpperCase();
    let badgeClass = "state-HEALTHY";
    let icon = "✓";

    if (s === "SUSPECT") {
      badgeClass = "state-SUSPECT";
      icon = "⚠";
    } else if (s === "CONFIRMED") {
      badgeClass = "state-CONFIRMED";
      icon = "✕";
    } else if (s === "RESOLVED") {
      badgeClass = "state-RESOLVED";
      icon = "↺";
    }

    const counter = (consecutiveFailures > 0 || consecutiveHealthy > 0)
      ? `(${consecutiveFailures}F/${consecutiveHealthy}H)`
      : "";

    return `<span class="badge ${badgeClass}" title="${detail || ''}">${icon} ${s} ${counter}</span>`;
  }

  static formatScope(scope) {
    if (!scope) return "-";
    const sc = scope.toUpperCase();
    if (sc === "HOST") return '<span class="badge badge-warning">HOST SCOPE</span>';
    if (sc === "VLAN") return '<span class="badge badge-danger">VLAN WIDE</span>';
    if (sc === "ISP_UPSTREAM") return '<span class="badge badge-purple">ISP / WAN</span>';
    return `<span class="badge badge-info">${scope}</span>`;
  }

  static formatPatchRisk(riskLevel, score = 0) {
    const rl = (riskLevel || "").toUpperCase();
    if (rl === "CRITICAL") return `<span class="badge badge-danger">CRITICAL (${score} pts)</span>`;
    if (rl === "HIGH") return `<span class="badge badge-warning">HIGH (${score} pts)</span>`;
    if (rl === "MEDIUM") return `<span class="badge badge-info">MEDIUM (${score} pts)</span>`;
    return `<span class="badge badge-success">LOW (${score} pts)</span>`;
  }

  static formatPatchStatus(status) {
    const st = (status || "").toUpperCase();
    if (st === "ROLLED_BACK") return '<span class="badge badge-danger">ROLLED BACK</span>';
    if (st === "DEGRADED") return '<span class="badge badge-danger">HEALTH DEGRADED</span>';
    if (st === "VERIFIED_HEALTHY" || st === "COMPLIANT") return '<span class="badge badge-success">COMPLIANT</span>';
    if (st === "SCHEDULED") return '<span class="badge badge-warning">SCHEDULED</span>';
    if (st === "OUTDATED") return '<span class="badge badge-warning">OUTDATED</span>';
    return `<span class="badge badge-info">${status}</span>`;
  }
}

window.BadgeComponent = BadgeComponent;

