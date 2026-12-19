/**
 * app.js
 * Main Client Application Orchestrator.
 * Wires together ThemeComponent, NavigationComponent, and Server-Side Paginated DataTable Components.
 */

let ws = null;
let reconnectTimer = null;
window.currentUser = null;

async function initApplication() {
  // 0. Verify authenticated session before initializing dashboard
  const meRes = await fetch("/api/v1/auth/me");
  if (!meRes.ok) {
    window.location.href = "/login";
    return;
  }
  window.currentUser = await meRes.json();
  applyRbacUi(window.currentUser);

  updateTime();
  setInterval(updateTime, 1000);

  // 1. Initialize Theme Component (fetches persisted theme from server)
  await window.themeComponent.init();

  // 2. Initialize Navigation Component
  window.navComponent.init();

  // 3. Initialize Collapsible Network Analytics Widgets & Topology Map
  if (window.AnalyticsWidgetsComponent) {
    window.analyticsWidgets = new AnalyticsWidgetsComponent("analytics-widgets-container");
  }
  if (window.TopologyMapComponent) {
    window.topologyMap = new TopologyMapComponent("topology-map-container", {
      isAdminFn: isAdminUser,
      onDataUpdated: (analytics) => {
        if (window.analyticsWidgets) window.analyticsWidgets.update(analytics);
      },
      onMutation: () => refreshAllViews()
    });
    window.topologyMap.reload();
  }

  // 4. Enhance static collapsible panels
  if (window.CollapsiblePanelComponent) {
    CollapsiblePanelComponent.enhanceAll(".panel[data-collapsible]");
  }

  // 5. Initialize Server-Side Paginated DataTable Components
  initDataTables();

  // 6. Setup Live WebSocket Stream
  setupWebSocket();

  // 7. Initial KPI Fetch, keyboard accessibility & periodic refresh
  document.querySelectorAll(".kpi-clickable").forEach(card => {
    card.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        card.click();
      }
    });
  });
  fetchKPIs();
  setInterval(fetchKPIs, 5000);
}

function isAdminUser() {
  return window.currentUser && window.currentUser.role === "NOC_ADMIN";
}

function applyRbacUi(user) {
  const nameEl = document.getElementById("user-name-display");
  const roleBadge = document.getElementById("user-role-badge");
  const auditTabBtn = document.getElementById("nav-tab-audit");
  const readonlyBanner = document.getElementById("rbac-readonly-banner");

  if (nameEl) nameEl.innerText = user.username;
  if (roleBadge) {
    roleBadge.innerText = user.role;
    roleBadge.className = user.role === "NOC_ADMIN" ? "badge badge-purple" : "badge badge-info";
  }

  const admin = user.role === "NOC_ADMIN";
  if (auditTabBtn) auditTabBtn.style.display = admin ? "inline-flex" : "none";
  if (readonlyBanner) readonlyBanner.style.display = admin ? "none" : "block";

  if (!admin) {
    const forceBtn = document.getElementById("btn-force-check");
    if (forceBtn) {
      forceBtn.disabled = true;
      forceBtn.title = "NOC_ADMIN privileges required";
      forceBtn.style.opacity = "0.5";
    }
    document.querySelectorAll(".workflow-panel .console-body button, .workflow-panel .workflow-header-actions button, .console-panel .console-body button").forEach(btn => {
      btn.disabled = true;
      btn.title = "NOC_ADMIN privileges required";
      btn.style.opacity = "0.5";
    });
    const smtpNotice = document.getElementById("smtp-readonly-notice");
    if (smtpNotice) smtpNotice.style.display = "block";
    ["btn-scan-wifi", "btn-scan-wifi-full", "btn-add-lan-device", "btn-save-smtp", "btn-test-smtp", "lan-auto-discover-toggle", "btn-export-docs"].forEach(id => {
      const el = document.getElementById(id);
      if (el) {
        el.disabled = true;
        el.title = "NOC_ADMIN privileges required";
        el.style.opacity = "0.5";
      }
    });
  }
}

async function logoutUser() {
  try {
    await fetch("/api/v1/auth/logout", { method: "POST" });
  } finally {
    window.location.href = "/login";
  }
}

async function apiPostJson(url, bodyObj = null) {
  const opts = { method: "POST" };
  if (bodyObj !== null) {
    opts.headers = { "Content-Type": "application/json" };
    opts.body = JSON.stringify(bodyObj);
  }
  const res = await fetch(url, opts);
  if (res.status === 401) {
    window.location.href = "/login";
    return null;
  }
  if (res.status === 403) {
    const err = await res.json().catch(() => ({}));
    Toast.show(err.detail || "NOC_ADMIN privileges required for this action", "warning");
    return null;
  }
  return res;
}

function updateTime() {
  const now = new Date();
  const el = document.getElementById("system-time");
  if (el) el.innerText = now.toUTCString().slice(17, 25) + " UTC";
}

function setupWebSocket() {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  const wsUrl = `${protocol}//${window.location.host}/ws`;

  ws = new WebSocket(wsUrl);

  ws.onopen = () => {
    const ind = document.getElementById("ws-indicator");
    const txt = document.getElementById("ws-status-text");
    if (ind) ind.className = "status-dot live";
    if (txt) txt.innerText = "LIVE STREAM";
    clearTimeout(reconnectTimer);
  };

  ws.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);
      if (data.event === "CYCLE_COMPLETED") {
        fetchKPIs();
        const nextTotal = data.summary?.total_devices;
        const deviceCountChanged = nextTotal !== undefined && nextTotal !== window._lastTopologyDeviceCount;
        window._lastTopologyDeviceCount = nextTotal;
        if (deviceCountChanged && window.topologyMap) {
          window.topologyMap.reload();
        }
        // Refresh visible tables & topology map
        if (window.navComponent.activeTab === "tab-ops") {
          if (!deviceCountChanged && window.topologyMap) window.topologyMap.reload();
          if (window.devicesTable) window.devicesTable.reload();
          if (window.incidentsTable) window.incidentsTable.reload();
          if (window.recoveryTable) window.recoveryTable.reload();
        } else if (window.navComponent.activeTab === "tab-patching") {
          if (window.patchesTable) window.patchesTable.reload();
        } else if (window.navComponent.activeTab === "tab-telemetry") {
          if (window.telemetryTable) window.telemetryTable.reload();
        } else if (window.navComponent.activeTab === "tab-alerts") {
          if (window.alertsTable) window.alertsTable.reload();
        } else if (window.navComponent.activeTab === "tab-wifi") {
          refreshLanRegisteredList();
        } else if (window.navComponent.activeTab === "tab-docs") {
          if (window.docsTable) window.docsTable.reload();
        }
      } else if (data.event === "TOPOLOGY_UPDATED") {
        if (window.topologyMap) window.topologyMap.reload();
        if (window.devicesTable) window.devicesTable.reload();
        if (window.navComponent.activeTab === "tab-wifi") refreshLanRegisteredList();
      } else if (data.event === "PATCH_UPDATED" || data.event === "PATCH_ROLLED_BACK") {
        fetchKPIs();
        if (window.patchesTable) window.patchesTable.reload();
        if (window.docsTable) window.docsTable.reload();
      } else if (data.event === "THEME_UPDATED") {
        window.themeComponent.applyTheme(data.theme);
      }
    } catch (e) {
      console.error("WS parse error", e);
    }
  };

  ws.onclose = () => {
    const ind = document.getElementById("ws-indicator");
    const txt = document.getElementById("ws-status-text");
    if (ind) ind.className = "status-dot";
    if (txt) txt.innerText = "RECONNECTING";
    reconnectTimer = setTimeout(setupWebSocket, 3000);
  };

  ws.onerror = () => ws.close();
}

async function fetchKPIs() {
  try {
    const res = await fetch("/api/v1/status");
    if (res.ok) {
      const status = await res.json();
      document.getElementById("kpi-total-devices").innerText = status.total_devices;
      document.getElementById("kpi-health-pct").innerText = `${Math.round((status.healthy_devices / Math.max(status.total_devices, 1)) * 100)}%`;
      document.getElementById("kpi-healthy-count").innerText = `${status.healthy_devices} / ${status.total_devices} Operational`;
      document.getElementById("kpi-active-incidents").innerText = status.active_incidents_count;
      document.getElementById("kpi-recoveries-count").innerText = status.total_recoveries_executed;
      document.getElementById("kpi-patch-compliance").innerText = `${status.patch_compliance_pct}%`;
    }
  } catch (err) {
    console.warn("KPI fetch error", err);
  }
}

function initDataTables() {
  // 1. Devices Table (Server-side paginated & filtered)
  window.devicesTable = new DataTableComponent({
    containerId: "devices-table-container",
    endpoint: "/api/v1/devices",
    title: "Device Telemetry & 5-Trigger Fault Hysteresis Matrix",
    badgeText: "Enterprise Fleet Telemetry",
    badgeClass: "badge-info",
    defaultPageSize: 10,
    searchPlaceholder: "Search devices by name, IP, MAC...",
    customFilters: [
      {
        param: "vlan_id",
        label: "All VLANs",
        options: [
          { value: "1", label: "VLAN 1 (Real Wi-Fi)" },
          { value: "10", label: "VLAN 10 (Engineering)" },
          { value: "20", label: "VLAN 20 (Operations)" },
          { value: "30", label: "VLAN 30 (Guest/Lab)" }
        ]
      },
      {
        param: "state",
        label: "All States",
        options: [
          { value: "HEALTHY", label: "Healthy Only" },
          { value: "SUSPECT", label: "Suspect Only" },
          { value: "CONFIRMED", label: "Confirmed Only" },
          { value: "RESOLVED", label: "Resolved Only" }
        ]
      }
    ],
    columns: [
      {
        key: "name",
        label: "Device / Host",
        sortable: true,
        render: (row) => {
          const isReal = row.mode === "REAL_HOST";
          const modeBadge = isReal ? '<span class="badge badge-purple">REAL HOST</span>' : `<span class="badge badge-info">VLAN ${row.vlan_id}</span>`;
          return `<strong>${row.name}</strong> ${modeBadge}`;
        }
      },
      { key: "ip_address", label: "IP Address", sortable: true, render: (r) => `<span class="font-mono">${r.ip_address}</span>` },
      { key: "role", label: "Role", sortable: true },
      {
        key: "overall_state",
        label: "Overall State",
        sortable: true,
        render: (r) => `<span class="badge state-${r.overall_state}">${r.overall_state}</span>`
      },
      {
        key: "PHYSICAL_LINK",
        label: "Physical Link",
        render: (r) => {
          const t = r.triggers?.PHYSICAL_LINK;
          return t ? BadgeComponent.formatTriggerState(t.state, t.consecutive_failures, t.consecutive_healthy, t.detail) : "-";
        }
      },
      {
        key: "DEFAULT_GATEWAY",
        label: "Default GW",
        render: (r) => {
          const t = r.triggers?.DEFAULT_GATEWAY;
          return t ? BadgeComponent.formatTriggerState(t.state, t.consecutive_failures, t.consecutive_healthy, t.detail) : "-";
        }
      },
      {
        key: "UPSTREAM_WAN",
        label: "Upstream WAN",
        render: (r) => {
          const t = r.triggers?.UPSTREAM_WAN;
          return t ? BadgeComponent.formatTriggerState(t.state, t.consecutive_failures, t.consecutive_healthy, t.detail) : "-";
        }
      },
      {
        key: "DHCP_LEASE",
        label: "DHCP Lease",
        render: (r) => {
          const t = r.triggers?.DHCP_LEASE;
          return t ? BadgeComponent.formatTriggerState(t.state, t.consecutive_failures, t.consecutive_healthy, t.detail) : "-";
        }
      },
      {
        key: "DNS_RESOLUTION",
        label: "DNS Lookup",
        render: (r) => {
          const t = r.triggers?.DNS_RESOLUTION;
          return t ? BadgeComponent.formatTriggerState(t.state, t.consecutive_failures, t.consecutive_healthy, t.detail) : "-";
        }
      }
    ]
  });
  window.devicesTable.init();

  // 2. Incidents Table (Server-side paginated & filtered)
  window.incidentsTable = new DataTableComponent({
    containerId: "incidents-table-container",
    endpoint: "/api/v1/incidents",
    title: "Correlated Incidents & Root Causes",
    badgeText: "0 OPEN",
    badgeClass: "badge-danger",
    defaultPageSize: 10,
    searchPlaceholder: "Search root causes & incidents...",
    customFilters: [
      {
        param: "scope",
        label: "All Scopes",
        options: [
          { value: "HOST", label: "Host Scope" },
          { value: "VLAN", label: "VLAN Scope" },
          { value: "ISP_UPSTREAM", label: "ISP/Upstream Scope" }
        ]
      },
      {
        param: "status",
        label: "All Statuses",
        options: [
          { value: "OPEN", label: "Open Incidents" },
          { value: "RESOLVED", label: "Resolved Incidents" },
          { value: "ESCALATED", label: "Escalated Incidents" }
        ]
      }
    ],
    columns: [
      { key: "id", label: "ID", render: (r) => `<strong class="font-mono">${r.id}</strong>` },
      { key: "scope", label: "Scope", render: (r) => BadgeComponent.formatScope(r.scope) },
      { key: "root_cause", label: "Correlated Root Cause", render: (r) => `<strong>${r.root_cause}</strong>` },
      { key: "trigger_type", label: "Trigger", render: (r) => `<span class="badge badge-info">${r.trigger_type}</span>` },
      { key: "affected_device_ids", label: "Affected Devices", render: (r) => r.affected_device_ids ? r.affected_device_ids.join(", ") : "-" },
      {
        key: "assigned_to",
        label: "Assigned On-Call",
        render: (r) => r.assigned_to
          ? `<strong>${escapeHtml(r.assigned_to)}</strong><div style="font-size: 10px; color: var(--text-muted);">${escapeHtml(r.assigned_email || '')}</div>`
          : '<span class="text-muted">-</span>'
      },
      {
        key: "status",
        label: "Status",
        render: (r) => `<span class="badge ${r.status === 'OPEN' ? 'badge-danger' : r.status === 'ESCALATED' ? 'badge-danger' : 'badge-success'}">${r.status}</span>`
      },
      {
        key: "resolution_notes",
        label: "Resolution Notes",
        render: (r) => r.resolution_notes ? `<span class="text-muted" style="font-size: 11px; max-width: 240px; display: inline-block;">${escapeHtml(r.resolution_notes)}</span>` : '<span class="text-muted">-</span>'
      }
    ]
  });
  window.incidentsTable.init();

  // 3. Recovery Table (Server-side paginated)
  window.recoveryTable = new DataTableComponent({
    containerId: "recovery-table-container",
    endpoint: "/api/v1/recovery/history",
    title: "Self-Healing Recovery & Cooldown Guard",
    badgeText: "Policy Bounded",
    badgeClass: "badge-success",
    defaultPageSize: 10,
    searchPlaceholder: "Filter by device ID...",
    columns: [
      { key: "id", label: "Attempt ID", render: (r) => `<span class="font-mono">${r.id}</span>` },
      { key: "device_id", label: "Target Device", render: (r) => `<strong class="font-mono">${r.device_id}</strong>` },
      { key: "action_name", label: "Action Policy", render: (r) => `<code>${r.action_name}</code>` },
      { key: "attempt_number", label: "Attempt", render: (r) => `${r.attempt_number} / ${r.max_retries}` },
      {
        key: "status",
        label: "Status",
        render: (r) => {
          if (r.status === "SKIPPED_COOLDOWN") return '<span class="badge badge-warning">COOLDOWN</span>';
          if (r.status === "ESCALATED") return '<span class="badge badge-danger">ESCALATED</span>';
          return `<span class="badge badge-success">${r.status}</span>`;
        }
      },
      { key: "output_message", label: "Execution Sandbox Details", render: (r) => `<div class="text-muted" style="max-width: 280px; font-size: 11px;">${r.output_message}</div>` }
    ]
  });
  window.recoveryTable.init();

  // 4. Patches Table (Server-side paginated)
  window.patchesTable = new DataTableComponent({
    containerId: "patches-table-container",
    endpoint: "/api/v1/patches",
    title: "Integrated Patch Management & Version Audit",
    badgeText: "Simulation Controlled",
    badgeClass: "badge-warning",
    defaultPageSize: 10,
    searchPlaceholder: "Search device in patch inventory...",
    customFilters: [
      {
        param: "risk_level",
        label: "All Risk Levels",
        options: [
          { value: "CRITICAL", label: "Critical" },
          { value: "HIGH", label: "High" },
          { value: "MEDIUM", label: "Medium" },
          { value: "LOW", label: "Low" }
        ]
      },
      {
        param: "status",
        label: "All Statuses",
        options: [
          { value: "COMPLIANT", label: "Compliant" },
          { value: "OUTDATED", label: "Outdated" },
          { value: "SCHEDULED", label: "Scheduled" },
          { value: "VERIFIED_HEALTHY", label: "Verified Healthy" },
          { value: "ROLLED_BACK", label: "Rolled Back" },
          { value: "DEGRADED", label: "Degraded" }
        ]
      }
    ],
    columns: [
      { key: "device_id", label: "Device ID", render: (r) => `<strong>${escapeHtml(r.device_id)}</strong>` },
      {
        key: "installed",
        label: "Installed OS, Firmware & Driver",
        render: (r) => `
          <div style="font-size: 11px;"><strong>OS:</strong> ${escapeHtml(r.installed?.os || '-')}</div>
          <div style="font-size: 11px; color: var(--text-muted);"><strong>FW:</strong> ${escapeHtml(r.installed?.firmware || '-')}</div>
          <div style="font-size: 11px; color: var(--text-muted);"><strong>DRV:</strong> ${escapeHtml(r.installed?.network_driver || '-')}</div>
        `
      },
      {
        key: "diff_summary",
        label: "Baseline Diff & Notes",
        render: (r) => {
          const diffs = Array.isArray(r.diff_summary) && r.diff_summary.length > 0
            ? r.diff_summary.map(d => `<div style="font-size: 10.5px; color: var(--color-warning);">&bull; ${escapeHtml(d)}</div>`).join("")
            : `<div style="font-size: 10.5px; color: var(--color-success);">Matches approved baseline</div>`;
          const note = r.notes ? `<div class="text-muted" style="font-size: 10.5px; margin-top: 2px;">${escapeHtml(r.notes)}</div>` : "";
          const win = r.scheduled_window ? `<div class="font-mono" style="font-size: 10px; color: var(--color-info); margin-top: 2px;">Window: ${escapeHtml(r.scheduled_window)}</div>` : "";
          return `${diffs}${win}${note}`;
        }
      },
      {
        key: "risk_level",
        label: "Risk Ranking",
        render: (r) => BadgeComponent.formatPatchRisk(r.risk_level, r.risk_score)
      },
      {
        key: "health_score_post_patch",
        label: "Health Gate",
        render: (r) => {
          const score = Number(r.health_score_post_patch ?? 100);
          const cls = score < 70 ? "badge-danger" : (score >= 95 ? "badge-success" : "badge-warning");
          return `<span class="badge ${cls}">${score.toFixed(1)}%</span>`;
        }
      },
      {
        key: "status",
        label: "Compliance Status",
        render: (r) => BadgeComponent.formatPatchStatus(r.status)
      },
      {
        key: "actions",
        label: "Lifecycle Actions",
        render: (r) => {
          const disabledAttr = isAdminUser() ? "" : 'disabled style="opacity: 0.45; cursor: not-allowed;" title="NOC_ADMIN privileges required"';
          return `
            <div style="display: flex; gap: 4px; flex-wrap: wrap;">
              <button class="btn btn-outline btn-sm" ${disabledAttr} onclick="schedulePatch('${escapeHtml(r.device_id)}')">Schedule</button>
              <button class="btn btn-primary btn-sm" ${disabledAttr} onclick="deployPatch('${escapeHtml(r.device_id)}', false)">Deploy</button>
              <button class="btn btn-warning btn-sm" ${disabledAttr} title="Simulate post-patch health drop to 40% (<70% gate)" onclick="deployPatch('${escapeHtml(r.device_id)}', true)">Test Drop (40%)</button>
              <button class="btn btn-danger btn-sm" ${disabledAttr} onclick="rollbackPatch('${escapeHtml(r.device_id)}')">Rollback</button>
            </div>
          `;
        }
      }
    ]
  });
  window.patchesTable.init();

  // 5. Alerts Table (Server-side paginated)
  window.alertsTable = new DataTableComponent({
    containerId: "alerts-table-container",
    endpoint: "/api/v1/alerts",
    title: "On-Call Alerts & Escalations (Asynchronous Multi-Transport)",
    badgeText: "Non-blocking Sink",
    badgeClass: "badge-info",
    defaultPageSize: 10,
    searchPlaceholder: "Search alert subject...",
    customFilters: [
      {
        param: "is_escalation",
        label: "All Alert Types",
        options: [
          { value: "true", label: "Escalations Only" },
          { value: "false", label: "Incidents / Resolved / Test" }
        ]
      }
    ],
    columns: [
      { key: "id", label: "Alert ID", render: (r) => `<span class="font-mono">${escapeHtml(r.id)}</span>` },
      { key: "recipient", label: "Recipient(s)", render: (r) => `<span style="font-size: 11px;">${escapeHtml(r.recipient)}</span>` },
      { key: "subject", label: "Subject", render: (r) => `<strong>${escapeHtml(r.subject)}</strong>` },
      {
        key: "is_escalation",
        label: "Type",
        render: (r) => r.is_escalation ? '<span class="badge badge-danger">ESCALATION</span>' : '<span class="badge badge-info">INCIDENT</span>'
      },
      {
        key: "delivery_status",
        label: "Delivery Status",
        render: (r) => {
          const st = r.delivery_status || "DELIVERED";
          const cls = st.includes("FAILED") ? "badge-danger" : (st.startsWith("SENT_") || st === "DELIVERED" ? "badge-success" : "badge-warning");
          return `<span class="badge ${cls}">${escapeHtml(st)}</span>`;
        }
      },
      {
        key: "dispatched_at",
        label: "Dispatched (UTC)",
        render: (r) => `<span class="font-mono text-muted" style="font-size: 11px;">${escapeHtml((r.dispatched_at || '').slice(11, 19))}</span>`
      }
    ]
  });
  window.alertsTable.init();

  // 6. Historical Telemetry Logs Table (Server-side paginated deep audit trail)
  window.telemetryTable = new DataTableComponent({
    containerId: "telemetry-table-container",
    endpoint: "/api/v1/telemetry/logs",
    title: "Historical Telemetry Probe Samples & Raw Observations",
    badgeText: "Audit Trail",
    badgeClass: "badge-info",
    defaultPageSize: 25,
    searchPlaceholder: "Filter by device ID...",
    customFilters: [
      {
        param: "trigger_type",
        label: "All Probe Triggers",
        options: [
          { value: "PHYSICAL_LINK", label: "Physical Link" },
          { value: "DEFAULT_GATEWAY", label: "Default Gateway" },
          { value: "UPSTREAM_WAN", label: "Upstream WAN" },
          { value: "DHCP_LEASE", label: "DHCP Lease" },
          { value: "DNS_RESOLUTION", label: "DNS Resolution" }
        ]
      }
    ],
    columns: [
      { key: "device_id", label: "Device ID", render: (r) => `<strong class="font-mono">${r.device_id}</strong>` },
      { key: "trigger_type", label: "Probe Trigger", render: (r) => `<span class="badge badge-info">${r.trigger_type}</span>` },
      {
        key: "is_healthy",
        label: "Observation",
        render: (r) => r.is_healthy ? '<span class="badge badge-success">HEALTHY</span>' : '<span class="badge badge-danger">FAILED</span>'
      },
      { key: "latency_ms", label: "Latency", render: (r) => `<span class="font-mono">${r.latency_ms} ms</span>` },
      { key: "message", label: "Diagnostic Detail", render: (r) => `<span style="font-size: 11px;">${r.message}</span>` },
      { key: "timestamp", label: "Timestamp", render: (r) => `<span class="font-mono text-muted" style="font-size: 11px;">${(r.timestamp || '').slice(11, 19)}</span>` }
    ]
  });
  window.telemetryTable.init();

  // 7. Access & RBAC Audit Table (NOC_ADMIN only)
  if (isAdminUser()) {
    window.auditTable = new DataTableComponent({
      containerId: "audit-table-container",
      endpoint: "/api/v1/auth/audit",
      title: "Authentication & RBAC Security Audit Log",
      badgeText: "NOC_ADMIN Only",
      badgeClass: "badge-purple",
      defaultPageSize: 10,
      showSearch: false,
      columns: [
        { key: "id", label: "Event ID", render: (r) => `<span class="font-mono">#${r.id}</span>` },
        { key: "username", label: "Operator", render: (r) => `<strong class="font-mono">${r.username}</strong>` },
        { key: "role", label: "Role", render: (r) => r.role ? `<span class="badge ${r.role === 'NOC_ADMIN' ? 'badge-purple' : 'badge-info'}">${r.role}</span>` : "-" },
        {
          key: "event_type",
          label: "Event",
          render: (r) => {
            const cls = r.event_type === "LOGIN_SUCCESS" ? "badge-success"
              : (r.event_type === "LOGOUT" ? "badge-info" : "badge-danger");
            return `<span class="badge ${cls}">${r.event_type}</span>`;
          }
        },
        { key: "detail", label: "Detail", render: (r) => `<span style="font-size: 11px;">${r.detail}</span>` },
        { key: "timestamp", label: "Timestamp (UTC)", render: (r) => `<span class="font-mono text-muted" style="font-size: 11px;">${(r.timestamp || '').slice(0, 19).replace('T', ' ')}</span>` }
      ]
    });
    window.auditTable.init();
  }
  // 8. Persistent Action Documentation Table (Server-side paginated)
  window.docsTable = new DataTableComponent({
    containerId: "docs-table-container",
    endpoint: "/api/v1/documentation/actions",
    title: "Complete Action & Incident Resolution Ledger",
    badgeText: "SQLite Persisted",
    badgeClass: "badge-success",
    defaultPageSize: 15,
    searchPlaceholder: "Search action summary, device, or incident...",
    customFilters: [
      {
        param: "action_type",
        label: "All Action Types",
        options: [
          { value: "DEVICE_REGISTERED", label: "Device Registered" },
          { value: "DEVICE_RENAMED", label: "Device Renamed" },
          { value: "DEVICE_REMOVED", label: "Device Removed" },
          { value: "DEVICE_IP_UPDATED", label: "DHCP IP Updated" },
          { value: "HOST_NETWORK_CHANGED", label: "Host Network Changed" },
          { value: "AUTO_DISCOVERY_TOGGLED", label: "Auto-Discovery Toggled" },
          { value: "LAN_DISCOVERY", label: "Wi-Fi Discovery" },
          { value: "STATE_TRANSITION", label: "State Transition" },
          { value: "INCIDENT_CREATED", label: "Incident Created" },
          { value: "RECOVERY_ATTEMPT", label: "Recovery Attempt" },
          { value: "INCIDENT_RESOLVED", label: "Incident Auto-Closed" },
          { value: "INCIDENT_ESCALATED", label: "Escalated to On-Call" },
          { value: "ALERT_SENT", label: "Incident Alert Dispatched" },
          { value: "EMAIL_DISPATCHED", label: "On-Call Email Sent" },
          { value: "SMTP_CONFIG_UPDATED", label: "Email Config Updated" },
          { value: "TEST_EMAIL_SENT", label: "Test Email Sent" },
          { value: "PATCH_SCHEDULED", label: "Patch Scheduled" },
          { value: "PATCH_DEPLOYED", label: "Patch Deployed" },
          { value: "PATCH_ROLLED_BACK", label: "Patch Rolled Back" }
        ]
      }
    ],
    columns: [
      { key: "id", label: "Log #", render: (r) => `<span class="font-mono">#${r.id}</span>` },
      {
        key: "timestamp",
        label: "Timestamp (UTC)",
        render: (r) => `<span class="font-mono text-muted" style="font-size: 11px;">${escapeHtml((r.timestamp || '').slice(0, 19).replace('T', ' '))}</span>`
      },
      { key: "action_type", label: "Action", render: (r) => `<span class="badge badge-info">${escapeHtml(r.action_type)}</span>` },
      {
        key: "status",
        label: "Status",
        render: (r) => {
          const st = r.status || "INFO";
          const cls = (st === "ESCALATED" || st === "CONFIRMED" || st === "FAILED")
            ? "badge-danger"
            : (st === "RESOLVED" || st === "SUCCESS" || st === "SENT" || st === "HEALTHY")
              ? "badge-success"
              : "badge-warning";
          return `<span class="badge ${cls}">${escapeHtml(st)}</span>`;
        }
      },
      {
        key: "incident_id",
        label: "Incident / Device",
        render: (r) => `<span class="font-mono" style="font-size: 11px;">${escapeHtml(r.incident_id || '-')} / ${escapeHtml(r.device_id || '-')}</span>`
      },
      {
        key: "summary",
        label: "Documented Summary & Details",
        render: (r) => `
          <div><strong>${escapeHtml(r.summary)}</strong></div>
          ${r.details ? `<div class="text-muted" style="font-size: 11px; max-width: 420px; word-break: break-word;">${escapeHtml(r.details)}</div>` : ''}
        `
      }
    ]
  });
  window.docsTable.init();
}

// User Actions
function navigateToSection(tabId, elementId) {
  if (window.navComponent && tabId) {
    window.navComponent.showTab(tabId);
  }
  setTimeout(() => {
    const target = elementId ? document.getElementById(elementId) : null;
    if (!target) return;
    target.scrollIntoView({ behavior: "smooth", block: "center" });
    target.classList.add("section-highlight-flash");
    setTimeout(() => target.classList.remove("section-highlight-flash"), 1800);
  }, 60);
}

async function refreshAllViews() {
  await fetchKPIs();
  if (window.topologyMap) window.topologyMap.reload();
  if (window.devicesTable) window.devicesTable.reload();
  if (window.incidentsTable) window.incidentsTable.reload();
  if (window.recoveryTable) window.recoveryTable.reload();
  if (window.alertsTable) window.alertsTable.reload();
  if (window.telemetryTable) window.telemetryTable.reload();
  if (window.docsTable) window.docsTable.reload();
  if (window.auditTable) window.auditTable.reload();
  if (window.navComponent?.activeTab === "tab-wifi") refreshLanRegisteredList();
}

async function forceTick() {
  const res = await apiPostJson("/api/v1/monitor/tick");
  if (!res) return;
  Toast.show("Manual monitoring cycle triggered", "info");
  await refreshAllViews();
}

async function schedulePatch(deviceId) {
  const win = window.prompt(`Enter maintenance window for ${deviceId}:`, "Window-Today-02:00");
  if (!win || !win.trim()) return;
  const res = await apiPostJson(`/api/v1/patches/schedule/${encodeURIComponent(deviceId)}`, {
    maintenance_window: win.trim()
  });
  if (!res || !res.ok) return;
  Toast.show(`Patch scheduled for ${deviceId} (${win.trim()})`, "info");
  if (window.patchesTable) window.patchesTable.reload();
  if (window.docsTable) window.docsTable.reload();
}

async function deployPatch(deviceId, simulateDrop) {
  const res = await apiPostJson(`/api/v1/patches/deploy/${encodeURIComponent(deviceId)}`, { simulate_health_drop: simulateDrop });
  if (!res || !res.ok) return;
  const data = await res.json().catch(() => ({}));
  Toast.show(
    simulateDrop
      ? `Patch on ${deviceId}: ${data.status || "ROLLED_BACK"} (health drop simulated)`
      : `Patch on ${deviceId}: ${data.status || "VERIFIED_HEALTHY"}`,
    simulateDrop ? "warning" : "success"
  );
  await fetchKPIs();
  if (window.patchesTable) window.patchesTable.reload();
  if (window.docsTable) window.docsTable.reload();
}

async function rollbackPatch(deviceId) {
  const res = await apiPostJson(`/api/v1/patches/rollback/${encodeURIComponent(deviceId)}`);
  if (!res || !res.ok) return;
  Toast.show(`Rollback completed for ${deviceId}`, "warning");
  await fetchKPIs();
  if (window.patchesTable) window.patchesTable.reload();
  if (window.docsTable) window.docsTable.reload();
}

// Multi-System Outage & Autonomic Recovery Pipeline + Fault Injection Console
function _setWorkflowStepUi(activeNum, completedNums = [], badgeText = "MONITORING", badgeCls = "badge-purple") {
  const badge = document.getElementById("workflow-phase-badge");
  if (badge) {
    badge.innerText = badgeText;
    badge.className = `badge ${badgeCls}`;
  }
  [1, 2, 3, 4].forEach(n => {
    const el = document.getElementById(`wf-step-${n}`);
    if (!el) return;
    el.classList.remove("active", "completed");
    if (completedNums.includes(n)) el.classList.add("completed");
    else if (activeNum === n) el.classList.add("active");
  });
}

async function runWorkflowStage(stage) {
  const box = document.getElementById("workflow-output-box");
  const res = await apiPostJson(`/api/v1/workflow/multi-node/${encodeURIComponent(stage)}`);
  if (!res) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = data.detail || `Workflow stage ${stage} failed`;
    if (box) box.innerHTML = `<span style="color: var(--color-danger);">${escapeHtml(msg)}</span>`;
    Toast.show(msg, "warning");
    return null;
  }
  if (stage === "stage1_outage") {
    _setWorkflowStepUi(1, [], "STAGE 1: OUTAGE CONFIRMED", "badge-danger");
    if (box) {
      box.innerHTML = `<div><strong>${escapeHtml(data.stage)}</strong> — Incident <code>${escapeHtml(data.incident?.id || '-')}</code> (${escapeHtml(data.incident?.scope || '-')})</div>` +
        `<div class="text-muted" style="margin-top:4px;">${(data.cycle_progression || []).map(escapeHtml).join(" &bull; ")}</div>`;
    }
  } else if (stage === "stage2_diagnose") {
    _setWorkflowStepUi(2, [1], "STAGE 2: ROOT CAUSE ISOLATED", "badge-warning");
    if (box) {
      box.innerHTML = `<div><strong>${escapeHtml(data.root_cause || '')}</strong></div>` +
        `<div class="text-muted" style="margin-top:4px;">${escapeHtml(data.alarm_consolidation || '')} — ${escapeHtml(data.diagnosis_reasoning || '')}</div>`;
    }
  } else if (stage === "stage3_heal") {
    _setWorkflowStepUi(3, [1, 2], "STAGE 3: SELF-HEALING", "badge-info");
    if (box) {
      box.innerHTML = `<div><strong>${escapeHtml(data.message || 'Recovery executed')}</strong></div>` +
        `<div class="text-muted" style="margin-top:4px;">Attempts executed: ${(data.attempts_executed || []).length}</div>`;
    }
  } else if (stage === "stage4_close") {
    _setWorkflowStepUi(null, [1, 2, 3, 4], "RESOLVED + ALERT EMITTED", "badge-success");
    if (box) {
      box.innerHTML = `<div><strong>Closed Incident:</strong> <code>${escapeHtml(data.closed_incident?.id || '-')}</code> (${escapeHtml(data.closed_incident?.status || 'RESOLVED')})</div>` +
        `<div class="text-muted" style="margin-top:4px;">${escapeHtml(data.resolution_alert?.subject || 'Incident closed after healthy verification')}</div>`;
    }
  }
  await refreshAllViews();
  return data;
}

async function runFullWorkflowLifecycle() {
  for (const s of ["stage1_outage", "stage2_diagnose", "stage3_heal", "stage4_close"]) {
    const ok = await runWorkflowStage(s);
    if (!ok) return;
  }
  Toast.show("Full 5-host outage → self-healing → closure lifecycle completed!", "success");
}

async function resetWorkflowPipeline() {
  const res = await apiPostJson("/api/v1/workflow/multi-node/reset");
  if (!res || !res.ok) return;
  _setWorkflowStepUi(null, [], "MONITORING", "badge-purple");
  const box = document.getElementById("workflow-output-box");
  if (box) box.innerHTML = `<span class="text-muted">Pipeline reset complete. Monitoring resumed.</span>`;
  Toast.show("Workflow pipeline reset", "info");
  await refreshAllViews();
}

async function injectScenarioFault(payload, label) {
  const res = await apiPostJson("/api/v1/simulate/fault", payload);
  if (!res || !res.ok) return;
  Toast.show(`Injected ${label}. Running monitoring cycles...`, "warning");
  const ticks = Math.max(1, Math.min(3, payload.cycles || 3));
  for (let i = 0; i < ticks; i++) {
    await apiPostJson("/api/v1/monitor/tick");
  }
  await refreshAllViews();
}

async function clearScenarioFaults() {
  const res = await apiPostJson("/api/v1/simulate/clear");
  if (!res || !res.ok) return;
  Toast.show("Fault injections cleared; monitoring resumed", "success");
  await refreshAllViews();
}

function escapeHtml(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// =========================================================================
// HOME WI-FI DISCOVERY, GMAIL ON-CALL SETUP & ACTION DOCUMENTATION
// =========================================================================
let lastDiscoveredWifiDevices = [];

async function loadHomeWifiAndSmtpTab() {
  await Promise.all([refreshLanRegisteredList(), loadLanAutoDiscoverState(), loadSmtpConfig()]);
}
window.loadHomeWifiAndSmtpTab = loadHomeWifiAndSmtpTab;

async function loadLanAutoDiscoverState() {
  const chk = document.getElementById("lan-auto-discover-toggle");
  const badge = document.getElementById("lan-auto-discover-badge");
  if (!chk) return;
  try {
    const res = await fetch("/api/v1/lan/auto-discover");
    if (!res.ok) return;
    const cfg = await res.json();
    chk.checked = Boolean(cfg.enabled);
    if (badge) {
      badge.innerText = cfg.enabled ? "AUTO SYNC ON (30s)" : "MANUAL SCAN";
      badge.className = cfg.enabled ? "badge badge-success" : "badge badge-info";
    }
  } catch (e) {
    console.warn("Failed loading auto-discover state", e);
  }
}

async function toggleLanAutoDiscover(enabled) {
  const chk = document.getElementById("lan-auto-discover-toggle");
  const badge = document.getElementById("lan-auto-discover-badge");
  Toast.show(enabled ? "Enabling automatic Home Wi-Fi device discovery..." : "Disabling automatic discovery...", "info");
  const res = await apiPostJson("/api/v1/lan/auto-discover", { enabled: Boolean(enabled), run_now: true });
  if (!res || !res.ok) {
    if (chk) chk.checked = !enabled;
    return;
  }
  const data = await res.json();
  if (badge) {
    badge.innerText = data.enabled ? "AUTO SYNC ON (30s)" : "MANUAL SCAN";
    badge.className = data.enabled ? "badge badge-success" : "badge badge-info";
  }
  if (data.enabled) {
    const addedCount = data.sync?.added?.length || 0;
    Toast.show(`Auto-discovery ON (${addedCount} new device(s) added to topology)`, "success");
    await refreshAllViews();
    await refreshLanRegisteredList();
  } else {
    Toast.show("Auto-discovery switched to manual scan mode", "info");
  }
}

let renamingLanDeviceId = null;

function startRenameLanDevice(deviceId) {
  renamingLanDeviceId = deviceId;
  refreshLanRegisteredList(true);
}

function cancelRenameLanDevice() {
  renamingLanDeviceId = null;
  refreshLanRegisteredList(true);
}

async function submitRenameLanDevice(deviceId) {
  const inp = document.getElementById(`lan-rename-input-${deviceId}`);
  const newName = (inp?.value || "").trim();
  if (!newName) {
    Toast.show("Device name cannot be empty", "warning");
    return;
  }
  const res = await fetch(`/api/v1/lan/devices/${encodeURIComponent(deviceId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: newName })
  });
  if (res.status === 403) {
    Toast.show("NOC_ADMIN privileges required", "warning");
    return;
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    Toast.show(err.detail || "Failed renaming device", "danger");
    return;
  }
  renamingLanDeviceId = null;
  Toast.show(`Device renamed to "${newName}"`, "success");
  await refreshAllViews();
  await refreshLanRegisteredList(true);
}

async function refreshLanRegisteredList(forceRender = false) {
  const listEl = document.getElementById("wifi-registered-list");
  const badgeEl = document.getElementById("lan-device-count-badge");
  if (!listEl) return;
  if (renamingLanDeviceId && !forceRender) return;

  try {
    const res = await fetch("/api/v1/lan/devices");
    if (!res.ok) return;
    const data = await res.json();
    const items = data.items || [];
    if (badgeEl) badgeEl.innerText = `${items.length} REAL DEVICE${items.length === 1 ? "" : "S"}`;

    if (items.length === 0) {
      listEl.innerHTML = `<div class="text-muted" style="font-size: 12px;">No custom Home Wi-Fi devices registered yet. Scan your Wi-Fi or add a device IP above.</div>`;
      return;
    }

    const admin = isAdminUser();
    const disabledAttr = admin ? "" : 'disabled style="opacity:0.45;cursor:not-allowed;"';
    listEl.innerHTML = items.map(d => {
      const stateCls = !d.is_enabled ? "badge-info" : (d.is_up ? "badge-success" : "badge-danger");
      const stateTxt = !d.is_enabled ? "INACTIVE" : (d.is_up ? `UP (${d.overall_state})` : `DOWN (${d.overall_state})`);
      const isEditing = renamingLanDeviceId === d.id;
      return `
        <div class="wifi-device-row">
          <div class="wifi-device-meta" style="flex: 1; min-width: 0;">
            ${isEditing ? `
              <div style="display: flex; gap: 6px; align-items: center; flex-wrap: wrap;">
                <input id="lan-rename-input-${escapeHtml(d.id)}" class="table-search-input" style="min-width: 170px;" type="text" value="${escapeHtml(d.name)}" onkeydown="if(event.key==='Enter'){event.preventDefault();submitRenameLanDevice('${escapeHtml(d.id)}');}else if(event.key==='Escape'){cancelRenameLanDevice();}" />
                <button class="btn btn-primary btn-sm" onclick="submitRenameLanDevice('${escapeHtml(d.id)}')">Save</button>
                <button class="btn btn-outline btn-sm" onclick="cancelRenameLanDevice()">Cancel</button>
              </div>
            ` : `
              <div><strong>${escapeHtml(d.name)}</strong> <span class="badge badge-info">${escapeHtml(d.role)}</span></div>
            `}
            <div class="font-mono text-muted" style="font-size: 11px;">IP: ${escapeHtml(d.ip_address)} • MAC: ${escapeHtml(d.mac_address)}</div>
          </div>
          <div style="display: flex; gap: 6px; align-items: center; flex-shrink: 0;">
            <span class="badge ${stateCls}">${escapeHtml(stateTxt)}</span>
            ${isEditing ? "" : `<button class="btn btn-outline btn-sm" ${disabledAttr} onclick="startRenameLanDevice('${escapeHtml(d.id)}')">Edit Name</button>`}
            <button class="btn btn-danger btn-sm" ${disabledAttr} onclick="removeLanDevice('${escapeHtml(d.id)}')">Remove</button>
          </div>
        </div>
      `;
    }).join("");

    if (renamingLanDeviceId) {
      const inp = document.getElementById(`lan-rename-input-${renamingLanDeviceId}`);
      if (inp) {
        inp.focus();
        inp.select();
      }
    }
  } catch (e) {
    console.warn("Failed loading LAN devices", e);
  }
}

async function scanHomeWifiDevices(quickSweep = true) {
  const statusEl = document.getElementById("wifi-scan-status");
  const listEl = document.getElementById("wifi-discovered-list");
  const btn = document.getElementById("btn-scan-wifi");
  const fullBtn = document.getElementById("btn-scan-wifi-full");

  if (btn) btn.disabled = true;
  if (fullBtn) fullBtn.disabled = true;
  if (statusEl) statusEl.innerText = quickSweep ? "Scanning local Wi-Fi subnet..." : "Running full /24 ICMP + ARP sweep...";

  try {
    const res = await apiPostJson("/api/v1/lan/discover", { quick_sweep: quickSweep });
    if (!res) return;
    const data = await res.json();
    lastDiscoveredWifiDevices = data.discovered || [];
    if (statusEl) {
      statusEl.innerText = `Host ${data.host_ip} • Router ${data.gateway_ip} • Found ${data.count} reachable host(s)`;
    }
    if (!listEl) return;

    if (lastDiscoveredWifiDevices.length === 0) {
      listEl.innerHTML = `<div class="text-muted" style="font-size: 12px;">No neighboring devices responded to ARP/ICMP probe on this subnet. You can still add an IP manually below.</div>`;
      return;
    }

    listEl.innerHTML = lastDiscoveredWifiDevices.map((d, idx) => `
      <div class="wifi-device-row">
        <div class="wifi-device-meta">
          <div>
            <strong>${escapeHtml(d.hostname)}</strong>
            ${d.is_gateway ? '<span class="badge badge-purple">GATEWAY</span>' : '<span class="badge badge-info">LAN HOST</span>'}
          </div>
          <div class="font-mono text-muted" style="font-size: 11px;">
            ${escapeHtml(d.ip_address)} • MAC ${escapeHtml(d.mac_address)} • ${escapeHtml(d.latency_ms)} ms
          </div>
        </div>
        <div>
          ${d.already_registered
            ? '<span class="badge badge-success">MONITORED</span>'
            : `<button class="btn btn-primary btn-sm" onclick="quickAddDiscoveredDevice(${idx})">+ Monitor</button>`}
        </div>
      </div>
    `).join("");
  } finally {
    if (btn) btn.disabled = !isAdminUser();
    if (fullBtn) fullBtn.disabled = !isAdminUser();
  }
}

async function quickAddDiscoveredDevice(idx) {
  const item = lastDiscoveredWifiDevices[idx];
  if (!item) return;
  const res = await apiPostJson("/api/v1/lan/devices", {
    name: item.hostname,
    ip_address: item.ip_address,
    mac_address: item.mac_address,
    role: item.role || "HOST"
  });
  if (!res || !res.ok) {
    Toast.show("Failed registering discovered device", "danger");
    return;
  }
  item.already_registered = true;
  Toast.show(`Added ${item.hostname} (${item.ip_address}) to real-time monitoring`, "success");
  await refreshLanRegisteredList();
  if (window.topologyMap) window.topologyMap.reload();
  if (window.devicesTable) window.devicesTable.reload();
}

async function registerManualLanDevice(e) {
  e.preventDefault();
  const name = document.getElementById("lan-dev-name")?.value.trim();
  const ip_address = document.getElementById("lan-dev-ip")?.value.trim();
  const mac_address = document.getElementById("lan-dev-mac")?.value.trim() || "00:00:00:00:00:00";
  const role = document.getElementById("lan-dev-role")?.value || "HOST";
  const portVal = document.getElementById("lan-dev-port")?.value.trim();
  const port = portVal ? parseInt(portVal, 10) : null;

  const res = await apiPostJson("/api/v1/lan/devices", {
    name,
    ip_address,
    mac_address,
    role,
    port
  });
  if (!res || !res.ok) {
    const err = res ? await res.json().catch(() => ({})) : {};
    Toast.show(err.detail || "Failed adding device", "danger");
    return;
  }
  Toast.show(`Registered ${name} (${ip_address}) for 5s live monitoring`, "success");
  document.getElementById("manual-lan-form")?.reset();
  await refreshAllViews();
  await refreshLanRegisteredList();
}

async function removeLanDevice(deviceId) {
  const res = await fetch(`/api/v1/lan/devices/${encodeURIComponent(deviceId)}`, { method: "DELETE" });
  if (res.status === 403) {
    Toast.show("NOC_ADMIN privileges required", "warning");
    return;
  }
  if (res.ok) {
    Toast.show(`Removed ${deviceId} from monitoring`, "info");
    await refreshAllViews();
    await refreshLanRegisteredList();
  }
}

let lastSmtpConfigSnapshot = null;

const APPS_SCRIPT_SNIPPET = `function doPost(e) {
  try {
    var data = JSON.parse(e.postData.contents);
    MailApp.sendEmail(data.to, data.subject, data.body);
    return ContentService.createTextOutput(JSON.stringify({ ok: true }))
      .setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService.createTextOutput(JSON.stringify({ ok: false, error: err.toString() }))
      .setMimeType(ContentService.MimeType.JSON);
  }
}`;

function copyAppsScriptSnippet() {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(APPS_SCRIPT_SNIPPET)
      .then(() => Toast.show("Google Apps Script code copied to clipboard!", "success"))
      .catch(() => Toast.show("Select and copy the script text manually", "info"));
  }
}

function toggleDeliveryModeFields(mode) {
  const m = (mode || "GOOGLE_APPS_SCRIPT").toUpperCase();
  const isApps = m === "GOOGLE_APPS_SCRIPT";
  const isBrevo = m === "BREVO_API";
  const isSmtp = m === "GMAIL_SMTP";

  const appsField = document.getElementById("apps-script-field");
  const senderField = document.getElementById("sender-email-field");
  const brevoField = document.getElementById("brevo-key-field");
  if (appsField) appsField.style.display = isApps ? "flex" : "none";
  if (senderField) senderField.style.display = isApps ? "none" : "flex";
  if (brevoField) brevoField.style.display = isBrevo ? "flex" : "none";
  document.querySelectorAll(".gmail-only-field").forEach(el => {
    el.style.display = isSmtp ? "flex" : "none";
  });

  const guide = document.getElementById("email-setup-guide");
  if (guide) {
    if (isApps) {
      guide.innerHTML = `
        <div><strong>Google Apps Script Setup (100% Free, No 2FA Needed):</strong></div>
        <div>1. Open <a href="https://script.google.com/" target="_blank" rel="noopener">script.google.com</a> (signed into your Gmail) &rarr; <strong>New Project</strong>.</div>
        <div>2. Replace the code with the snippet below, then click <strong>Deploy &rarr; New deployment &rarr; Web app</strong> (<em>Execute as: Me</em>, <em>Who has access: Anyone</em>), authorize once, and paste the <code>/exec</code> URL above.</div>
        <div style="margin-top: 8px; display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; flex-wrap: wrap; max-width: 100%; min-width: 0;">
          <pre style="margin: 0; padding: 10px; background: var(--bg-main); border: 1px solid var(--border-color); border-radius: 4px; font-size: 10.5px; overflow-x: auto; flex: 1 1 260px; min-width: 0; max-width: 100%; color: var(--text-main);">${escapeHtml(APPS_SCRIPT_SNIPPET)}</pre>
          <button type="button" class="btn btn-outline btn-sm" style="flex-shrink: 0;" onclick="copyAppsScriptSnippet()">Copy Code</button>
        </div>
      `;
    } else if (isBrevo) {
      guide.innerHTML = `<strong>Brevo Setup:</strong> Sign up at <code>brevo.com</code> &rarr; verify your Sender Email once under <em>Senders</em> &rarr; create a transactional API Key (<code>xkeysib-...</code>) &rarr; paste it above, check Enable, and click <strong>Send Test Email</strong>.`;
    } else {
      guide.innerHTML = `<strong>Gmail SMTP Setup Guide:</strong> Requires 2-Step Verification enabled on Google Account &rarr; Security &rarr; <em>App passwords</em> to generate a <strong>16-character</strong> password (regular Gmail login passwords are rejected).`;
    }
  }
  const pwState = document.getElementById("smtp-pw-state");
  if (pwState && lastSmtpConfigSnapshot) {
    if (isApps) {
      pwState.innerText = lastSmtpConfigSnapshot.apps_script_url_configured ? "Web App URL: Configured" : "Web App URL: Not Set";
    } else if (isBrevo) {
      pwState.innerText = lastSmtpConfigSnapshot.brevo_api_key_configured ? "Brevo API Key: Configured" : "Brevo API Key: Not Set";
    } else {
      pwState.innerText = lastSmtpConfigSnapshot.smtp_password_configured ? "App Password: Configured" : "App Password: Not Set";
    }
  }
}

async function loadSmtpConfig() {
  const badge = document.getElementById("smtp-status-badge");
  const pwState = document.getElementById("smtp-pw-state");
  if (!isAdminUser()) {
    if (badge) badge.innerText = "ADMIN ONLY";
    return;
  }
  try {
    const res = await fetch("/api/v1/config/smtp");
    if (!res.ok) return;
    const cfg = await res.json();
    lastSmtpConfigSnapshot = cfg;

    // Default UI dropdown to GOOGLE_APPS_SCRIPT unless user already configured working SMTP or Brevo
    let mode = (cfg.delivery_mode || "GOOGLE_APPS_SCRIPT").toUpperCase();
    if (mode === "GMAIL_SMTP" && !cfg.smtp_app_password_valid && !cfg.smtp_enabled) {
      mode = cfg.brevo_api_key_configured ? "BREVO_API" : "GOOGLE_APPS_SCRIPT";
    }

    const modeEl = document.getElementById("email-delivery-mode");
    if (modeEl) modeEl.value = mode;
    const en = document.getElementById("smtp-enabled");
    if (en) en.checked = Boolean(cfg.smtp_enabled);
    if (document.getElementById("smtp-host")) document.getElementById("smtp-host").value = cfg.smtp_host || "smtp.gmail.com";
    if (document.getElementById("smtp-port")) document.getElementById("smtp-port").value = cfg.smtp_port || 587;
    if (document.getElementById("smtp-user")) document.getElementById("smtp-user").value = cfg.sender_email || cfg.smtp_user || "";
    if (document.getElementById("smtp-password")) document.getElementById("smtp-password").value = "";
    if (document.getElementById("brevo-api-key")) document.getElementById("brevo-api-key").value = "";
    if (document.getElementById("apps-script-url")) document.getElementById("apps-script-url").value = "";
    if (document.getElementById("oncall-name")) document.getElementById("oncall-name").value = cfg.oncall_name || "";
    if (document.getElementById("oncall-email")) document.getElementById("oncall-email").value = cfg.oncall_email || "";

    toggleDeliveryModeFields(mode);

    if (badge) {
      if (cfg.smtp_enabled) {
        badge.innerText = mode === "GOOGLE_APPS_SCRIPT" ? "APPS SCRIPT LIVE" : (mode === "BREVO_API" ? "BREVO API LIVE" : "GMAIL SMTP LIVE");
        badge.className = "badge badge-success";
      } else {
        badge.innerText = "LOCAL LOG MODE";
        badge.className = "badge badge-info";
      }
    }
    if (pwState) {
      if (mode === "GOOGLE_APPS_SCRIPT") {
        pwState.innerText = cfg.apps_script_url_configured ? "Web App URL: Configured" : "Web App URL: Not Set";
      } else if (mode === "BREVO_API") {
        pwState.innerText = cfg.brevo_api_key_configured ? "Brevo API Key: Configured" : "Brevo API Key: Not Set";
      } else {
        pwState.innerText = cfg.smtp_password_configured ? "App Password: Configured" : "App Password: Not Set";
      }
    }

    const hasChannelConfigured = (mode === "GOOGLE_APPS_SCRIPT" && cfg.apps_script_url_configured)
      || (mode === "BREVO_API" && cfg.brevo_api_key_configured)
      || (mode === "GMAIL_SMTP" && cfg.smtp_app_password_valid);
    if (hasChannelConfigured && !cfg.smtp_enabled) {
      setSmtpFeedback(
        "Email channel is configured, but automatic downtime emails are paused because 'Enable Real Email Delivery' is UNCHECKED. Check that box and click 'Save Email Config' to receive automatic alerts when any device goes DOWN.",
        true
      );
    }
  } catch (e) {
    console.warn("Failed loading SMTP config", e);
  }
}

function setSmtpFeedback(message, isError = false) {
  const fb = document.getElementById("smtp-test-feedback");
  if (!fb) return;
  if (!message) {
    fb.style.display = "none";
    fb.innerText = "";
    return;
  }
  fb.style.display = "block";
  fb.style.background = isError ? "rgba(239, 68, 68, 0.14)" : "rgba(16, 185, 129, 0.14)";
  fb.style.border = isError ? "1px solid rgba(239, 68, 68, 0.45)" : "1px solid rgba(16, 185, 129, 0.45)";
  fb.style.color = isError ? "#fca5a5" : "#6ee7b7";
  fb.innerText = message;
}

async function saveSmtpConfig(e, silent = false) {
  if (e && typeof e.preventDefault === "function") e.preventDefault();
  const mode = document.getElementById("email-delivery-mode")?.value || "GOOGLE_APPS_SCRIPT";
  const sender = document.getElementById("smtp-user")?.value.trim();
  const payload = {
    smtp_enabled: Boolean(document.getElementById("smtp-enabled")?.checked),
    delivery_mode: mode,
    smtp_host: document.getElementById("smtp-host")?.value.trim() || "smtp.gmail.com",
    smtp_port: parseInt(document.getElementById("smtp-port")?.value || "587", 10),
    smtp_use_tls: true,
    smtp_user: sender,
    sender_email: sender,
    oncall_name: document.getElementById("oncall-name")?.value.trim(),
    oncall_email: document.getElementById("oncall-email")?.value.trim()
  };
  const pw = (document.getElementById("smtp-password")?.value || "").replace(/\s+/g, "");
  if (pw) {
    payload.smtp_password = pw;
  }
  const brevoKey = (document.getElementById("brevo-api-key")?.value || "").trim();
  if (brevoKey) {
    payload.brevo_api_key = brevoKey;
  }
  const scriptUrl = (document.getElementById("apps-script-url")?.value || "").trim();
  if (scriptUrl) {
    payload.apps_script_url = scriptUrl;
  }

  const res = await apiPostJson("/api/v1/config/smtp", payload);
  if (!res || !res.ok) {
    if (!silent) Toast.show("Failed saving email configuration", "danger");
    return false;
  }
  if (!silent) {
    Toast.show("Email & On-Call Engineer configuration saved!", "success");
    setSmtpFeedback("Configuration saved. Click 'Send Test Email' to verify delivery.", false);
  }
  await loadSmtpConfig();
  return true;
}

async function sendSmtpTestEmail() {
  const mode = document.getElementById("email-delivery-mode")?.value || "GOOGLE_APPS_SCRIPT";
  const email = document.getElementById("oncall-email")?.value.trim();
  const sender = document.getElementById("smtp-user")?.value.trim();
  const gmailPw = (document.getElementById("smtp-password")?.value || "").replace(/\s+/g, "");
  const brevoKey = (document.getElementById("brevo-api-key")?.value || "").trim();
  const scriptUrl = (document.getElementById("apps-script-url")?.value || "").trim();

  // Save any form fields currently typed before dispatching test email
  if (sender || gmailPw || brevoKey || scriptUrl || email || mode) {
    await saveSmtpConfig(null, true);
  }

  const label = mode === "GOOGLE_APPS_SCRIPT" ? "Google Apps Script" : (mode === "BREVO_API" ? "Brevo API" : "Gmail SMTP");
  Toast.show(`Sending test email via ${label}...`, "info");
  setSmtpFeedback(`Dispatching test email via ${label}...`, false);

  const res = await apiPostJson("/api/v1/alerts/test-email", { recipient_email: email || null });
  if (!res) return;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = data.detail || "Test email failed";
    Toast.show(msg, "danger");
    setSmtpFeedback(msg, true);
    return;
  }
  if (["SENT_APPS_SCRIPT", "SENT_BREVO", "SENT_SMTP", "SENT"].includes(data.delivery_status)) {
    const okMsg = `Test email SENT (${data.delivery_status}) to ${data.recipient}! Check your Gmail Inbox.`;
    Toast.show(okMsg, "success");
    setSmtpFeedback(okMsg, false);
  } else if (["APPS_SCRIPT_FAILED", "BREVO_FAILED", "SMTP_FAILED"].includes(data.delivery_status)) {
    const errMsg = `Email Error: ${data.error || "Check your configuration and try again."}`;
    Toast.show(errMsg, "danger");
    setSmtpFeedback(errMsg, true);
  } else {
    const warnMsg = `Delivery status: ${data.delivery_status}`;
    Toast.show(warnMsg, "warning");
    setSmtpFeedback(warnMsg, true);
  }
  if (window.alertsTable) window.alertsTable.reload();
  if (window.docsTable) window.docsTable.reload();
}

async function exportActionDocumentation() {
  const res = await fetch("/api/v1/documentation/export");
  if (res.status === 401) {
    window.location.href = "/login";
    return;
  }
  if (res.status === 403) {
    Toast.show("NOC_ADMIN privileges required to export audit reports", "warning");
    return;
  }
  if (!res.ok) {
    Toast.show("Failed exporting action documentation report", "danger");
    return;
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "noc_action_documentation.md";
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  Toast.show("Audit report exported (noc_action_documentation.md)", "success");
}

// Start application on DOM ready
document.addEventListener("DOMContentLoaded", initApplication);
