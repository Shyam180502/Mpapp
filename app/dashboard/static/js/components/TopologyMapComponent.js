/**
 * TopologyMapComponent.js
 * Dynamic Live Connected Network Device Topology Map:
 *   - Automatically centers on the active Home Router / Gateway hub and arranges
 *     all live host and Wi-Fi / LAN devices cleanly with zero hardcoded fake nodes.
 *   - Supports drag-and-drop node positioning, hover tooltips, inline renaming, and activation.
 */
class TopologyMapComponent {
  constructor(containerId, opts = {}) {
    this.container = document.getElementById(containerId);
    this.onDataUpdated = typeof opts.onDataUpdated === "function" ? opts.onDataUpdated : null;
    this.isAdminFn = typeof opts.isAdminFn === "function" ? opts.isAdminFn : () => false;
    this.onMutation = typeof opts.onMutation === "function" ? opts.onMutation : null;

    this.panel = null;
    this.vlanFilter = "";
    this.searchQuery = "";
    this.selectedDeviceId = "real-host-wifi";
    this.lastTopology = null;

    this.vlanDropdown = null;
    this.searchInput = null;

    this.LAYOUT_STORAGE_KEY = "noc_live_topology_positions_v1";
    this.customPositions = this._loadSavedPositions();
    this._dragState = null;

    if (this.container) {
      this._initPanel();
    }
  }

  _initPanel() {
    this.panel = new CollapsiblePanelComponent({
      container: this.container,
      title: "Connected Network Device Topology Map (Live UP / DOWN Status)",
      badgeText: "Drag Devices to Move • Click to Activate",
      badgeClass: "badge-info",
      expandable: true
    });

    const body = this.panel.getBodyElement();
    body.innerHTML = `
      <!-- Toolbar & Legend -->
      <div class="topology-toolbar">
        <div class="topology-toolbar-controls">
          <div id="topology-vlan-filter"></div>
          <div id="topology-search-input"></div>
          <button type="button" class="btn btn-outline btn-sm" id="btn-reset-topology-layout" title="Restore default node positions">Reset Layout</button>
        </div>
        <div class="topology-legend">
          <span class="legend-item"><i class="legend-swatch swatch-up"></i> Up / Healthy</span>
          <span class="legend-item"><i class="legend-swatch swatch-down"></i> Down / Confirmed</span>
          <span class="legend-item"><i class="legend-swatch swatch-suspect"></i> Suspect</span>
          <span class="legend-item"><i class="legend-swatch swatch-core"></i> Router / Switch</span>
          <span class="legend-item"><i class="legend-swatch swatch-inactive"></i> Inactive</span>
          <span class="legend-item"><span class="legend-line-solid"></span> Cat6 Wired</span>
          <span class="legend-item"><span class="legend-line-dashed"></span> Wi-Fi / Sharing</span>
        </div>
      </div>

      <!-- Interactive Physical & Logical Topology Map -->
      <div class="topology-canvas-wrap">
        <svg id="topology-svg" viewBox="0 0 980 370" class="topology-svg" role="img" aria-label="Connected Network Device Topology Map"></svg>
        <div id="topology-hover-tooltip" class="topology-tooltip" style="display: none;" role="tooltip"></div>
      </div>

      <!-- Selected & Activated System Inspector -->
      <div id="topology-selected-inspector" class="topology-inspector"></div>
    `;

    const resetLayoutBtn = document.getElementById("btn-reset-topology-layout");
    if (resetLayoutBtn) {
      resetLayoutBtn.addEventListener("click", () => this.resetLayout());
    }

    if (window.DropdownComponent) {
      this.vlanDropdown = new DropdownComponent({
        container: "topology-vlan-filter",
        label: "All Live Devices",
        options: [
          { value: "1", label: "Home Wi-Fi / LAN (VLAN 1)" }
        ],
        onChange: (val) => {
          this.vlanFilter = val;
          this.reload();
        }
      });
    }

    if (window.SearchInputComponent) {
      this.searchInput = new SearchInputComponent({
        container: "topology-search-input",
        placeholder: "Find device by name, port, or IP...",
        debounceMs: 150,
        onSearch: (q) => {
          this.searchQuery = q.toLowerCase();
          this._renderGraph();
        }
      });
    }
  }

  async reload() {
    try {
      const url = new URL("/api/v1/topology", window.location.origin);
      if (this.vlanFilter !== "") {
        url.searchParams.set("vlan_id", this.vlanFilter);
      }
      const res = await fetch(url.toString(), { cache: "no-store" });
      if (res.status === 401) {
        window.location.href = "/login";
        return;
      }
      if (!res.ok) return;
      this.lastTopology = await res.json();

      if (this.lastTopology.nodes.length > 0 && !this.lastTopology.nodes.some(n => n.id === this.selectedDeviceId)) {
        const hub = this.lastTopology.nodes.find(n => n.role === "GATEWAY") || this.lastTopology.nodes[0];
        this.selectedDeviceId = hub.id;
      }

      this._renderGraph();
      this._renderInspector();

      if (this.onDataUpdated && this.lastTopology.analytics) {
        this.onDataUpdated(this.lastTopology.analytics);
      }
    } catch (err) {
      console.warn("Topology fetch error", err);
    }
  }

  _getMeta(node) {
    let portTag = `VLAN ${node.vlan_id}`;
    if (node.mode === "REAL_HOST") portTag = "Local Wi-Fi Host";
    else if (node.mode === "REAL_LAN") portTag = node.role === "GATEWAY" ? "Home Wi-Fi Router" : "Home Wi-Fi IP";

    let kind = node.role || "HOST";
    if (node.role === "GATEWAY" || node.role === "ISP_ROUTER") kind = "ROUTER";
    else if (node.role === "SWITCH") kind = "SWITCH";
    else if (node.mode === "REAL_HOST" || node.mode === "REAL_LAN") kind = "WIFI";

    return {
      displayName: node.name,
      portTag,
      kind
    };
  }

  _loadSavedPositions() {
    try {
      const raw = localStorage.getItem(this.LAYOUT_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object") return parsed;
      }
    } catch (_) { /* ignore storage errors */ }
    return {};
  }

  _savePositions() {
    try {
      localStorage.setItem(this.LAYOUT_STORAGE_KEY, JSON.stringify(this.customPositions));
    } catch (_) { /* ignore storage errors */ }
  }

  resetLayout() {
    this.customPositions = {};
    try {
      localStorage.removeItem(this.LAYOUT_STORAGE_KEY);
    } catch (_) { /* ignore */ }
    this._renderGraph();
    if (window.Toast) Toast.show("Topology device positions reset to default layout", "info");
  }

  _getHubNodeId(nodes = []) {
    const gw = nodes.find(n => n.role === "GATEWAY");
    if (gw) return gw.id;
    const host = nodes.find(n => n.mode === "REAL_HOST");
    return host ? host.id : (nodes[0]?.id || null);
  }

  _getPosition(node, index = 0) {
    if (this.customPositions[node.id]) {
      return this.customPositions[node.id];
    }
    const nodes = this.lastTopology?.nodes || [];
    const hubId = this._getHubNodeId(nodes);
    if (node.id === hubId) {
      return { x: 490, y: 175 };
    }
    const spokes = nodes.filter(n => n.id !== hubId);
    const spokeIdx = Math.max(0, spokes.findIndex(n => n.id === node.id));
    const total = Math.max(1, spokes.length);
    if (total === 1) return { x: 490, y: 65 };
    if (total === 2) return spokeIdx === 0 ? { x: 240, y: 175 } : { x: 740, y: 175 };

    const angle = -Math.PI * 0.72 + (2 * Math.PI * spokeIdx) / total;
    const rx = total > 8 ? 375 : 310;
    const ry = total > 8 ? 130 : 116;
    return {
      x: Math.round(Math.max(82, Math.min(898, 490 + rx * Math.cos(angle)))),
      y: Math.round(Math.max(42, Math.min(308, 175 + ry * Math.sin(angle))))
    };
  }

  _clientToSvgPoint(svg, clientX, clientY) {
    const ctm = svg.getScreenCTM();
    if (!ctm) return { x: 490, y: 185 };
    const pt = svg.createSVGPoint();
    pt.x = clientX;
    pt.y = clientY;
    const transformed = pt.matrixTransform(ctm.inverse());
    return {
      x: Math.round(Math.max(66, Math.min(914, transformed.x))),
      y: Math.round(Math.max(32, Math.min(314, transformed.y)))
    };
  }

  _updateConnectedGeometryInPlace(svg, posMap) {
    // Update Wi-Fi Router hub range rings
    const hubId = this._getHubNodeId(this.lastTopology?.nodes || []);
    const routerPos = hubId ? posMap[hubId] : null;
    const ringsGroup = svg.querySelector("#wifi-rings-group");
    if (ringsGroup && routerPos) {
      ringsGroup.querySelectorAll("circle").forEach(c => {
        c.setAttribute("cx", routerPos.x);
        c.setAttribute("cy", routerPos.y);
      });
    }

    // Update all edge lines/paths and edge labels
    svg.querySelectorAll("[data-link-source]").forEach(el => {
      const src = el.getAttribute("data-link-source");
      const dst = el.getAttribute("data-link-target");
      const lType = el.getAttribute("data-link-type");
      const isLabel = el.tagName.toLowerCase() === "text";
      const a = posMap[src];
      const b = posMap[dst];
      if (!a || !b) return;

      if (lType === "dashed") {
        const mx = (a.x + b.x) / 2;
        const my = (a.y + b.y) / 2 - 20;
        if (isLabel) {
          el.setAttribute("x", mx);
          el.setAttribute("y", my + 8);
        } else {
          el.setAttribute("d", `M ${a.x} ${a.y} Q ${mx} ${my} ${b.x} ${b.y}`);
        }
      } else {
        if (isLabel) {
          el.setAttribute("x", (a.x + b.x) / 2);
          el.setAttribute("y", (a.y + b.y) / 2 - 7);
        } else {
          el.setAttribute("x1", a.x);
          el.setAttribute("y1", a.y);
          el.setAttribute("x2", b.x);
          el.setAttribute("y2", b.y);
        }
      }
    });
  }

  _getNodeTileColor(node, palette) {
    if (!node.is_enabled || node.overall_state === "INACTIVE") return palette.textMuted || "#8E9BB2";
    if (node.overall_state === "CONFIRMED") return palette.danger || "#EF4444";
    if (node.overall_state === "SUSPECT") return palette.warning || "#F59E0B";
    if (node.overall_state === "RESOLVED") return palette.purple || "#8B5CF6";
    if (node.role === "ISP_ROUTER" || node.role === "GATEWAY") return "#EAB308";
    return palette.success || "#10B981";
  }

  _getDeviceIconSvg(node) {
    const meta = this._getMeta(node);
    if (meta.kind === "ISP" || meta.kind === "ROUTER") {
      return `
        <g transform="translate(-10,-10)" fill="none" stroke-linecap="round">
          <circle cx="10" cy="10" r="8" fill="rgba(255,255,255,0.88)"/>
          <path d="M5 10h10M10 5v10M6.5 6.5l7 7M13.5 6.5l-7 7" stroke="#1E293B" stroke-width="1.5"/>
        </g>
      `;
    }
    if (meta.kind === "MODEM" || meta.kind === "SWITCH") {
      return `
        <g transform="translate(-11,-11)">
          <rect x="2" y="4" width="18" height="14" rx="2" fill="#F8FAFC" stroke="#1E293B" stroke-width="1.4"/>
          <line x1="5" y1="9" x2="17" y2="9" stroke="#334155" stroke-width="1.4"/>
          <circle cx="6.5" cy="14" r="1.4" fill="#10B981"/>
          <circle cx="11" cy="14" r="1.4" fill="#10B981"/>
          <circle cx="15.5" cy="14" r="1.4" fill="#3B82F6"/>
        </g>
      `;
    }
    if (meta.kind === "PRINTER") {
      return `
        <g transform="translate(-11,-11)">
          <rect x="5" y="2" width="12" height="5" fill="#E2E8F0" stroke="#1E293B" stroke-width="1.2"/>
          <rect x="2" y="7" width="18" height="9" rx="1.5" fill="#FFFFFF" stroke="#1E293B" stroke-width="1.3"/>
          <rect x="5" y="13" width="12" height="6" fill="#E2E8F0" stroke="#1E293B" stroke-width="1.2"/>
        </g>
      `;
    }
    if (meta.kind === "WIFI") {
      return `
        <g transform="translate(-11,-11)" fill="none" stroke-linecap="round">
          <rect x="6" y="4" width="10" height="15" rx="2" fill="#FFFFFF" stroke="#1E293B" stroke-width="1.3"/>
          <circle cx="11" cy="16" r="1" fill="#1E293B"/>
          <path d="M8 9.5a4.5 4.5 0 0 1 6 0M9.5 12a2.2 2.2 0 0 1 3 0" stroke="#2563EB" stroke-width="1.4"/>
        </g>
      `;
    }
    return `
      <g transform="translate(-12,-11)">
        <rect x="1" y="2" width="6" height="17" rx="1" fill="#E2E8F0" stroke="#1E293B" stroke-width="1.2"/>
        <rect x="9" y="4" width="14" height="11" rx="1.5" fill="#FFFFFF" stroke="#1E293B" stroke-width="1.3"/>
        <rect x="11" y="6" width="10" height="7" fill="#38BDF8" opacity="0.85"/>
        <path d="M13 18h6M16 15v3" stroke="#E2E8F0" stroke-width="1.6"/>
      </g>
    `;
  }

  _renderGraph() {
    const svg = document.getElementById("topology-svg");
    if (!svg || !this.lastTopology || this._dragState) return;

    const palette = window.ThemeTokens ? ThemeTokens.getPalette() : {};
    const nodes = this.lastTopology.nodes || [];
    const links = this.lastTopology.links || [];
    const posMap = {};

    nodes.forEach((n, idx) => {
      posMap[n.id] = this._getPosition(n, idx);
    });

    const activeStroke = palette.info || "#06B6D4";
    const downStroke = palette.danger || "#EF4444";

    const hubId = this._getHubNodeId(nodes);
    const routerPos = hubId ? posMap[hubId] : null;
    const wifiRingsHtml = routerPos ? `
      <g id="wifi-rings-group" opacity="0.22" pointer-events="none">
        <circle cx="${routerPos.x}" cy="${routerPos.y}" r="54" fill="none" stroke="${activeStroke}" stroke-dasharray="3,4"/>
        <circle cx="${routerPos.x}" cy="${routerPos.y}" r="88" fill="none" stroke="${activeStroke}" stroke-dasharray="3,5"/>
      </g>
    ` : "";

    // 1. Render Edges with link lines
    const edgesHtml = links.map(lnk => {
      const a = posMap[lnk.source];
      const b = posMap[lnk.target];
      if (!a || !b) return "";

      const isSelectedLink = lnk.source === this.selectedDeviceId || lnk.target === this.selectedDeviceId;
      const srcNode = nodes.find(n => n.id === lnk.source);
      const dstNode = nodes.find(n => n.id === lnk.target);
      const isDownLink = (srcNode && srcNode.overall_state === "CONFIRMED") || (dstNode && dstNode.overall_state === "CONFIRMED");

      const stroke = isDownLink ? downStroke : (isSelectedLink ? activeStroke : (palette.textMuted || "#64748B"));
      const strokeOpacity = isSelectedLink || isDownLink ? "0.95" : "0.58";
      const strokeWidth = isSelectedLink ? "2.5" : "1.5";
      const dashAttr = lnk.link_type === "dashed" ? 'stroke-dasharray="5,4"' : "";

      const edgeLabel = "";
      const linkAttrs = `data-link-source="${lnk.source}" data-link-target="${lnk.target}" data-link-type="${lnk.link_type}"`;

      if (lnk.link_type === "dashed") {
        const mx = (a.x + b.x) / 2;
        const my = (a.y + b.y) / 2 - 20;
        return `
          <path ${linkAttrs} d="M ${a.x} ${a.y} Q ${mx} ${my} ${b.x} ${b.y}" fill="none" stroke="${stroke}" stroke-opacity="${strokeOpacity}" stroke-width="${strokeWidth}" ${dashAttr}/>
          ${edgeLabel ? `<text ${linkAttrs} x="${mx}" y="${my + 8}" text-anchor="middle" font-size="8.5" fill="var(--text-muted)" font-family="var(--font-mono)">${edgeLabel}</text>` : ""}
        `;
      }
      const lx = (a.x + b.x) / 2;
      const ly = (a.y + b.y) / 2 - 7;
      return `
        <line ${linkAttrs} x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" stroke="${stroke}" stroke-opacity="${strokeOpacity}" stroke-width="${strokeWidth}"/>
        ${edgeLabel ? `<text ${linkAttrs} x="${lx}" y="${ly}" text-anchor="middle" font-size="8.5" fill="var(--text-muted)" font-family="var(--font-mono)">${edgeLabel}</text>` : ""}
      `;
    }).join("");

    // 2. Render Node Tiles & Label Pills
    const nodesHtml = nodes.map(node => {
      const p = posMap[node.id];
      const meta = this._getMeta(node);
      const tileColor = this._getNodeTileColor(node, palette);
      const isSelected = node.id === this.selectedDeviceId;

      const matchesSearch = !this.searchQuery ||
        meta.displayName.toLowerCase().includes(this.searchQuery) ||
        meta.portTag.toLowerCase().includes(this.searchQuery) ||
        node.name.toLowerCase().includes(this.searchQuery) ||
        node.ip_address.toLowerCase().includes(this.searchQuery) ||
        node.id.toLowerCase().includes(this.searchQuery);

      const opacity = !matchesSearch ? "0.24" : "1";
      const statusText = !node.is_enabled ? "PAUSED" : (node.overall_state === "CONFIRMED" ? "DOWN" : (node.overall_state === "SUSPECT" ? "SUSPECT" : "UP"));

      return `
        <g class="topology-node-group ${isSelected ? 'is-selected' : ''}" data-device-id="${node.id}"
           transform="translate(${p.x},${p.y})" style="opacity: ${opacity};">
          ${isSelected ? `<rect x="-26" y="-26" width="52" height="52" rx="9" fill="none" stroke="${activeStroke}" stroke-width="2.5" stroke-dasharray="4,2"/>` : ""}
          <rect x="-20" y="-20" width="40" height="40" rx="6" fill="${tileColor}" stroke="${isSelected ? '#FFFFFF' : 'rgba(15,23,42,0.75)'}" stroke-width="${isSelected ? '2' : '1.4'}"/>
          ${this._getDeviceIconSvg(node)}
          <!-- Live UP/DOWN pill -->
          <rect x="8" y="-25" width="36" height="13" rx="3" fill="var(--bg-main)" stroke="${tileColor}" stroke-width="1"/>
          <text x="26" y="-15.5" text-anchor="middle" font-size="8" font-weight="700" fill="${tileColor}" font-family="var(--font-mono)">${statusText}</text>
          <!-- Display Name & Port/Role bar below tile -->
          <rect x="-64" y="23" width="128" height="27" rx="4" fill="rgba(15, 23, 42, 0.9)" stroke="${isSelected ? activeStroke : 'var(--border-color)'}" stroke-width="1"/>
          <text x="0" y="34" text-anchor="middle" font-size="9" font-weight="600" fill="var(--text-main)" font-family="var(--font-mono)">${meta.displayName}</text>
          <text x="0" y="45" text-anchor="middle" font-size="8" fill="var(--text-muted)" font-family="var(--font-mono)">${meta.portTag}</text>
        </g>
      `;
    }).join("");

    svg.innerHTML = `${wifiRingsHtml}<g>${edgesHtml}</g><g>${nodesHtml}</g>`;

    // Bind pointer drag-and-drop, hover tooltip & click-to-activate on every node tile
    svg.querySelectorAll(".topology-node-group").forEach(el => {
      const devId = el.getAttribute("data-device-id");
      const nodeObj = nodes.find(n => n.id === devId);

      el.addEventListener("pointerenter", (e) => {
        if (this._dragState || !nodeObj) return;
        this._showTooltip(nodeObj, e.clientX, e.clientY);
      });

      el.addEventListener("pointermove", (e) => {
        if (this._dragState) {
          if (this._dragState.dragged) this._hideTooltip();
          return;
        }
        if (nodeObj) this._moveTooltip(e.clientX, e.clientY);
      });

      el.addEventListener("pointerleave", () => {
        this._hideTooltip();
      });

      el.addEventListener("pointerdown", (e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        this._hideTooltip();
        if (!devId) return;

        el.setPointerCapture(e.pointerId);
        el.classList.add("is-dragging");
        svg.classList.add("is-dragging-node");

        const startPt = this._clientToSvgPoint(svg, e.clientX, e.clientY);
        const origPos = posMap[devId] || { x: 490, y: 185 };

        this._dragState = {
          devId,
          el,
          pointerId: e.pointerId,
          startClientX: e.clientX,
          startClientY: e.clientY,
          offsetX: origPos.x - startPt.x,
          offsetY: origPos.y - startPt.y,
          dragged: false
        };
      });

      el.addEventListener("pointermove", (e) => {
        if (!this._dragState || this._dragState.devId !== devId) return;
        const moveDist = Math.hypot(e.clientX - this._dragState.startClientX, e.clientY - this._dragState.startClientY);
        if (moveDist >= 5) {
          this._dragState.dragged = true;
          this._hideTooltip();
        }
        if (!this._dragState.dragged) return;

        const pt = this._clientToSvgPoint(svg, e.clientX, e.clientY);
        const nx = Math.round(Math.max(66, Math.min(914, pt.x + this._dragState.offsetX)));
        const ny = Math.round(Math.max(32, Math.min(314, pt.y + this._dragState.offsetY)));

        const nextPos = { x: nx, y: ny };
        this.customPositions[this._dragState.devId] = nextPos;
        posMap[this._dragState.devId] = nextPos;

        el.setAttribute("transform", `translate(${nx},${ny})`);
        this._updateConnectedGeometryInPlace(svg, posMap);
      });

      const finishPointer = (e) => {
        if (!this._dragState || this._dragState.devId !== devId) return;
        const wasDragged = this._dragState.dragged;
        this._dragState = null;

        el.classList.remove("is-dragging");
        svg.classList.remove("is-dragging-node");
        try { el.releasePointerCapture(e.pointerId); } catch (_) { /* ignore */ }

        if (wasDragged) {
          this._savePositions();
        } else {
          this.selectAndActivateDevice(devId);
        }
      };

      el.addEventListener("pointerup", finishPointer);
      el.addEventListener("pointercancel", finishPointer);
    });
  }

  _showTooltip(node, clientX, clientY) {
    const tip = document.getElementById("topology-hover-tooltip");
    if (!tip || !node) return;

    const meta = this._getMeta(node);
    const dnsTrig = node.triggers?.DNS_RESOLUTION?.state || "HEALTHY";
    const gwTrig = node.triggers?.DEFAULT_GATEWAY?.state || "HEALTHY";
    const statusBadgeClass = !node.is_enabled ? "badge-info"
      : (node.overall_state === "CONFIRMED" ? "badge-danger"
      : (node.overall_state === "SUSPECT" ? "badge-warning" : "badge-success"));
    const deviceStatusText = !node.is_enabled
      ? "PAUSED (INACTIVE)"
      : (node.overall_state === "CONFIRMED" ? "DOWN (CONFIRMED)" : `UP (${node.overall_state})`);

    tip.innerHTML = `
      <div class="tooltip-header">
        <strong>${meta.displayName}</strong>
        <span class="badge ${statusBadgeClass}">${deviceStatusText}</span>
      </div>
      <div class="tooltip-grid">
        <span class="tooltip-k">Asset Code</span><span class="tooltip-v">${node.asset_code || '-'}</span>
        <span class="tooltip-k">IP Address</span><span class="tooltip-v">${node.ip_address}</span>
        <span class="tooltip-k">MAC Address</span><span class="tooltip-v">${node.mac_address}</span>
        <span class="tooltip-k">Gateway</span><span class="tooltip-v">${node.gateway_ip || '-'} (${gwTrig})</span>
        <span class="tooltip-k">DNS</span><span class="tooltip-v">${node.dns_server || '8.8.8.8'} (${dnsTrig})</span>
        <span class="tooltip-k">Device Status</span><span class="tooltip-v">${deviceStatusText}</span>
      </div>
    `;
    tip.style.display = "block";
    this._moveTooltip(clientX, clientY);
  }

  _moveTooltip(clientX, clientY) {
    const tip = document.getElementById("topology-hover-tooltip");
    if (!tip || tip.style.display === "none") return;

    const pad = 14;
    const rect = tip.getBoundingClientRect();
    let left = clientX + pad;
    let top = clientY + pad;

    if (left + rect.width > window.innerWidth - 12) {
      left = Math.max(12, clientX - rect.width - pad);
    }
    if (top + rect.height > window.innerHeight - 12) {
      top = Math.max(12, clientY - rect.height - pad);
    }

    tip.style.left = `${left}px`;
    tip.style.top = `${top}px`;
  }

  _hideTooltip() {
    const tip = document.getElementById("topology-hover-tooltip");
    if (tip) tip.style.display = "none";
  }

  async selectAndActivateDevice(deviceId) {
    this.selectedDeviceId = deviceId;
    const node = this.lastTopology?.nodes?.find(n => n.id === deviceId);
    const meta = node ? this._getMeta(node) : { displayName: deviceId };

    if (node && !node.is_enabled && this.isAdminFn()) {
      await this.setDeviceActivation(deviceId, true);
      if (window.Toast) Toast.show(`System ${meta.displayName} selected and activated for live monitoring`, "success");
    } else {
      this._renderGraph();
      this._renderInspector();
      if (window.Toast && node) {
        Toast.show(`Selected: ${meta.displayName} (${node.is_up ? "UP" : "DOWN"})`, node.is_up ? "info" : "warning");
      }
    }
  }

  async setDeviceActivation(deviceId, enable) {
    const res = await fetch(`/api/v1/devices/${deviceId}/activate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ is_enabled: enable })
    });
    if (res.status === 403) {
      if (window.Toast) Toast.show("NOC_ADMIN privileges required to activate or pause systems", "warning");
      return;
    }
    if (res.ok) {
      await this.reload();
      if (this.onMutation) this.onMutation();
    }
  }

  async triggerDeviceStateTest(deviceId, makeDown) {
    if (makeDown) {
      await fetch("/api/v1/simulate/fault", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          target_device_id: deviceId,
          trigger_type: "PHYSICAL_LINK",
          cycles: 6,
          message: `Manual Cat6/link fault test on ${deviceId}`
        })
      });
      for (let i = 0; i < 3; i++) {
        await fetch("/api/v1/monitor/tick", { method: "POST" });
      }
      if (window.Toast) Toast.show(`${deviceId} transitioned to DOWN (CONFIRMED)`, "warning");
    } else {
      await fetch("/api/v1/simulate/clear", { method: "POST" });
      for (let i = 0; i < 3; i++) {
        await fetch("/api/v1/monitor/tick", { method: "POST" });
      }
      if (window.Toast) Toast.show(`Faults cleared; ${deviceId} restored to UP`, "success");
    }
    await this.reload();
    if (this.onMutation) this.onMutation();
  }

  async removeLanDevice(deviceId) {
    const res = await fetch(`/api/v1/lan/devices/${encodeURIComponent(deviceId)}`, { method: "DELETE" });
    if (res.status === 403) {
      if (window.Toast) Toast.show("NOC_ADMIN privileges required to remove devices", "warning");
      return;
    }
    if (res.ok) {
      if (window.Toast) Toast.show(`Removed real Home Wi-Fi device ${deviceId}`, "info");
      this.selectedDeviceId = "gw-vlan-20";
      await this.reload();
      if (this.onMutation) this.onMutation();
    }
  }

  startInspectorRename(deviceId) {
    this._renamingInspectorId = deviceId;
    this._renderInspector();
    const inp = document.getElementById("inspector-rename-input");
    if (inp) {
      inp.focus();
      inp.select();
    }
  }

  cancelInspectorRename() {
    this._renamingInspectorId = null;
    this._renderInspector();
  }

  async submitInspectorRename(deviceId) {
    const inp = document.getElementById("inspector-rename-input");
    const newName = (inp?.value || "").trim();
    if (!newName) {
      if (window.Toast) Toast.show("Device name cannot be empty", "warning");
      return;
    }
    const res = await fetch(`/api/v1/devices/${encodeURIComponent(deviceId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: newName })
    });
    if (res.status === 403) {
      if (window.Toast) Toast.show("NOC_ADMIN privileges required to rename devices", "warning");
      return;
    }
    if (res.ok) {
      this._renamingInspectorId = null;
      if (window.Toast) Toast.show(`Renamed device to "${newName}"`, "success");
      await this.reload();
      if (this.onMutation) this.onMutation();
    }
  }

  _renderInspector() {
    const box = document.getElementById("topology-selected-inspector");
    if (!box || !this.lastTopology) return;

    const node = this.lastTopology.nodes.find(n => n.id === this.selectedDeviceId);
    if (!node) {
      box.innerHTML = `<div class="text-muted">Click any device tile on the topology map to activate and inspect live telemetry.</div>`;
      return;
    }

    const meta = this._getMeta(node);
    const admin = this.isAdminFn();
    const disabledAttr = admin ? "" : 'disabled style="opacity: 0.45; cursor: not-allowed;" title="NOC_ADMIN privileges required"';
    const stateBadgeClass = !node.is_enabled ? "badge-info"
      : (node.overall_state === "CONFIRMED" ? "badge-danger"
      : (node.overall_state === "SUSPECT" ? "badge-warning" : "badge-success"));
    const statusLabel = !node.is_enabled ? "PAUSED" : (node.overall_state === "CONFIRMED" ? "DOWN (CONFIRMED)" : `${node.overall_state} (UP)`);

    const triggerBadges = Object.entries(node.triggers || {}).map(([tName, tVal]) =>
      `<span class="badge state-${tVal.state}" title="${tVal.detail || ''}">${tName.replace('_', ' ')}: ${tVal.state}</span>`
    ).join(" ");

    const removeBtnHtml = node.mode === "REAL_LAN"
      ? `<button class="btn btn-outline btn-sm" ${disabledAttr} onclick="window.topologyMap.removeLanDevice('${node.id}')">Remove Device</button>`
      : "";
    const modeBadgeHtml = node.mode === "REAL_LAN"
      ? `<span class="badge badge-success">HOME WI-FI (REAL)</span>`
      : `<span class="badge badge-purple">ACTIVE SYSTEM</span>`;

    const isRenaming = this._renamingInspectorId === node.id;
    const renameBarHtml = isRenaming
      ? `
        <div style="display: flex; gap: 6px; align-items: center; margin-top: 4px;">
          <input id="inspector-rename-input" class="table-search-input" style="min-width: 210px;" type="text" value="${(meta.displayName || node.name).replace(/"/g, '&quot;')}" onkeydown="if(event.key==='Enter'){event.preventDefault();window.topologyMap.submitInspectorRename('${node.id}');}else if(event.key==='Escape'){window.topologyMap.cancelInspectorRename();}" />
          <button class="btn btn-primary btn-sm" onclick="window.topologyMap.submitInspectorRename('${node.id}')">Save Name</button>
          <button class="btn btn-outline btn-sm" onclick="window.topologyMap.cancelInspectorRename()">Cancel</button>
        </div>
      `
      : "";

    const simButtonsHtml = node.mode === "SIMULATED"
      ? `
          <button class="btn btn-danger btn-sm" ${disabledAttr} onclick="window.topologyMap.triggerDeviceStateTest('${node.id}', true)">
            Mark Down (Test)
          </button>
          <button class="btn btn-primary btn-sm" ${disabledAttr} onclick="window.topologyMap.triggerDeviceStateTest('${node.id}', false)">
            Restore Up
          </button>
        `
      : "";

    box.innerHTML = `
      <div class="inspector-top">
        <div class="inspector-identity">
          ${modeBadgeHtml}
          <strong>${meta.displayName}</strong>
          <span class="badge badge-info">${meta.portTag}</span>
          <span class="font-mono text-muted">${node.ip_address}</span>
          <span class="badge ${stateBadgeClass}">${statusLabel}</span>
        </div>
        <div class="inspector-actions">
          <button class="btn btn-outline btn-sm" ${disabledAttr} onclick="window.topologyMap.startInspectorRename('${node.id}')">
            Rename
          </button>
          <button class="btn btn-outline btn-sm" ${disabledAttr} onclick="window.topologyMap.setDeviceActivation('${node.id}', ${!node.is_enabled})">
            ${node.is_enabled ? "Pause Monitoring" : "Activate Monitoring"}
          </button>
          ${simButtonsHtml}
          ${removeBtnHtml}
        </div>
      </div>
      ${renameBarHtml}
      <div class="inspector-triggers">
        ${triggerBadges}
      </div>
    `;
  }
}

window.TopologyMapComponent = TopologyMapComponent;
