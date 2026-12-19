/**
 * AnalyticsWidgetsComponent.js
 * Renders 4 collapsible network observability widgets (Current Device States,
 * Enabled Active Monitors, Device Role Composition, Network Coverage) using
 * CollapsiblePanelComponent and centralized ThemeTokens.
 */
class AnalyticsWidgetsComponent {
  constructor(containerId) {
    this.container = document.getElementById(containerId);
    this.panels = {};
    if (this.container) {
      this._initPanels();
    }
  }

  _initPanels() {
    this.container.innerHTML = `
      <div class="analytics-widgets-grid">
        <div id="widget-device-states"></div>
        <div id="widget-active-monitors"></div>
        <div id="widget-role-composition"></div>
        <div id="widget-network-coverage"></div>
      </div>
    `;

    this.panels.states = new CollapsiblePanelComponent({
      container: "widget-device-states",
      title: "Current Device States",
      expandable: true
    });
    this.panels.monitors = new CollapsiblePanelComponent({
      container: "widget-active-monitors",
      title: "Enabled Active Monitors",
      expandable: true
    });
    this.panels.roles = new CollapsiblePanelComponent({
      container: "widget-role-composition",
      title: "Device Role Composition",
      expandable: true
    });
    this.panels.coverage = new CollapsiblePanelComponent({
      container: "widget-network-coverage",
      title: "Network Coverage",
      expandable: true
    });
  }

  update(analytics) {
    if (!analytics || !this.container) return;
    this._renderStatesWidget(analytics.device_states || {});
    this._renderMonitorsWidget(analytics.active_monitors || {});
    this._renderRolesWidget(analytics.role_composition || {});
    this._renderCoverageWidget(analytics.network_coverage || {});
  }

  _renderStatesWidget(states) {
    const up = states.up ?? 0;
    const down = states.down ?? 0;
    const suspect = states.suspect ?? 0;
    const inactive = states.inactive ?? 0;

    this.panels.states.setContent(`
      <div class="state-tiles-grid">
        <div class="state-tile state-tile-up">
          <div class="state-tile-num">${up}</div>
          <div class="state-tile-label">Up</div>
        </div>
        <div class="state-tile state-tile-down">
          <div class="state-tile-num">${down}</div>
          <div class="state-tile-label">Down</div>
        </div>
        <div class="state-tile state-tile-suspect">
          <div class="state-tile-num">${suspect}</div>
          <div class="state-tile-label">Suspect</div>
        </div>
        <div class="state-tile state-tile-inactive">
          <div class="state-tile-num">${inactive}</div>
          <div class="state-tile-label">Inactive</div>
        </div>
      </div>
    `);
  }

  _renderMonitorsWidget(monitors) {
    const up = monitors.up ?? 0;
    const down = monitors.down ?? 0;
    const maxVal = Math.max(up, down, 10);
    const axisMax = Math.ceil(maxVal / 20) * 20;
    const palette = window.ThemeTokens ? ThemeTokens.getPalette() : {};

    const chartH = 120;
    const upH = Math.round((up / axisMax) * chartH);
    const downH = Math.round((down / axisMax) * chartH);
    const upColor = palette.success || "#10B981";
    const downColor = palette.danger || "#EF4444";
    const gridColor = ThemeTokens ? ThemeTokens.rgba("--border-color-rgb", 0.5, "35, 46, 74") : "#232E4A";
    const textMuted = palette.textMuted || "#8E9BB2";
    const textMain = palette.textMain || "#E2E8F0";

    this.panels.monitors.setContent(`
      <div class="monitor-chart-wrap">
        <svg viewBox="0 0 360 175" class="monitor-bar-svg" role="img" aria-label="Enabled Active Monitors Up vs Down">
          <!-- Grid lines -->
          <line x1="42" y1="20" x2="340" y2="20" stroke="${gridColor}" stroke-width="1"/>
          <line x1="42" y1="80" x2="340" y2="80" stroke="${gridColor}" stroke-width="1"/>
          <line x1="42" y1="140" x2="340" y2="140" stroke="${gridColor}" stroke-width="1.2"/>

          <text x="34" y="24" text-anchor="end" font-size="10" fill="${textMuted}" font-family="var(--font-mono)">${axisMax}</text>
          <text x="34" y="84" text-anchor="end" font-size="10" fill="${textMuted}" font-family="var(--font-mono)">${Math.round(axisMax / 2)}</text>
          <text x="34" y="144" text-anchor="end" font-size="10" fill="${textMuted}" font-family="var(--font-mono)">0</text>

          <!-- Up Bar -->
          <rect x="95" y="${140 - upH}" width="64" height="${Math.max(upH, 2)}" rx="4" fill="${upColor}"/>
          <text x="127" y="${134 - upH}" text-anchor="middle" font-size="12" font-weight="700" fill="${textMain}" font-family="var(--font-mono)">${up}</text>

          <!-- Down Bar -->
          <rect x="215" y="${140 - downH}" width="64" height="${Math.max(downH, 2)}" rx="4" fill="${downColor}"/>
          <text x="247" y="${134 - downH}" text-anchor="middle" font-size="12" font-weight="700" fill="${textMain}" font-family="var(--font-mono)">${down}</text>
        </svg>
        <div class="widget-legend-pill">
          <span><i class="legend-dot" style="background: var(--color-success);"></i> Up (${up})</span>
          <span><i class="legend-dot" style="background: var(--color-danger);"></i> Down (${down})</span>
        </div>
      </div>
    `);
  }

  _renderRolesWidget(roleCounts) {
    const entries = Object.entries(roleCounts);
    const total = entries.reduce((acc, [, c]) => acc + c, 0);
    const palette = window.ThemeTokens ? ThemeTokens.getPalette() : {};
    const sliceColors = [
      palette.info || "#06B6D4",
      palette.purple || "#8B5CF6",
      palette.primary || "#3B82F6",
      palette.success || "#10B981",
      palette.warning || "#F59E0B"
    ];

    const roleLabelMap = {
      HOST: "Endpoint",
      GATEWAY: "Gateway",
      ISP_ROUTER: "ISP Router",
      REAL_HOST: "Wi-Fi Host",
      SWITCH: "Switch"
    };

    const cx = 85;
    const cy = 85;
    const r = 64;
    let startAngle = -Math.PI / 2;

    const paths = [];
    const legendItems = [];

    entries.forEach(([role, count], idx) => {
      const pct = total > 0 ? (count / total) : 0;
      const angle = pct * Math.PI * 2;
      const endAngle = startAngle + angle;
      const color = sliceColors[idx % sliceColors.length];
      const largeArc = angle > Math.PI ? 1 : 0;

      if (entries.length === 1) {
        paths.push(`<circle cx="${cx}" cy="${cy}" r="${r}" fill="${color}"/>`);
      } else if (count > 0) {
        const x1 = cx + r * Math.cos(startAngle);
        const y1 = cy + r * Math.sin(startAngle);
        const x2 = cx + r * Math.cos(endAngle);
        const y2 = cy + r * Math.sin(endAngle);
        paths.push(`
          <path d="M ${cx} ${cy} L ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r} ${r} 0 ${largeArc} 1 ${x2.toFixed(2)} ${y2.toFixed(2)} Z"
                fill="${color}" stroke="var(--bg-card)" stroke-width="2"/>
        `);
      }
      startAngle = endAngle;

      const label = roleLabelMap[role] || role;
      const pctLabel = Math.round(pct * 100);
      legendItems.push(`
        <div class="role-legend-row">
          <span class="role-legend-left">
            <i class="legend-dot" style="background: ${color};"></i>
            <span>${label}</span>
          </span>
          <span class="font-mono">${count} (${pctLabel}%)</span>
        </div>
      `);
    });

    this.panels.roles.setContent(`
      <div class="role-composition-wrap">
        <div class="role-chart-box">
          <div class="role-total-header">Total Devices: <strong class="font-mono">${total}</strong></div>
          <svg viewBox="0 0 170 170" class="role-pie-svg" role="img" aria-label="Device Role Composition">
            ${paths.join("")}
            <circle cx="${cx}" cy="${cy}" r="28" fill="var(--bg-card)"/>
            <text x="${cx}" y="${cy + 4}" text-anchor="middle" font-size="14" font-weight="700" fill="var(--text-main)" font-family="var(--font-mono)">${total}</text>
          </svg>
        </div>
        <div class="role-legend-list">
          ${legendItems.join("")}
        </div>
      </div>
    `);
  }

  _renderCoverageWidget(cov) {
    const total = cov.total_discovered ?? 0;
    const monitored = cov.monitored ?? 0;
    const unmonitored = cov.unmonitored ?? 0;
    const pct = cov.coverage_pct ?? 0;

    const palette = window.ThemeTokens ? ThemeTokens.getPalette() : {};
    const arcBg = ThemeTokens ? ThemeTokens.rgba("--border-color-rgb", 0.7, "35, 46, 74") : "#232E4A";
    const arcColor = pct >= 90 ? (palette.primary || "#3B82F6") : (palette.warning || "#F59E0B");

    const r = 74;
    const circ = Math.PI * r; // Half-circle arc length
    const dashFilled = (Math.max(0, Math.min(100, pct)) / 100) * circ;

    this.panels.coverage.setContent(`
      <div class="coverage-gauge-wrap">
        <svg viewBox="0 0 220 130" class="coverage-gauge-svg" role="img" aria-label="Network Coverage Gauge">
          <path d="M 36 112 A ${r} ${r} 0 0 1 184 112"
                fill="none" stroke="${arcBg}" stroke-width="18" stroke-linecap="butt"/>
          <path d="M 36 112 A ${r} ${r} 0 0 1 184 112"
                fill="none" stroke="${arcColor}" stroke-width="18" stroke-linecap="butt"
                stroke-dasharray="${dashFilled.toFixed(1)} ${circ.toFixed(1)}"/>
          <text x="110" y="96" text-anchor="middle" font-size="24" font-weight="700" fill="var(--text-main)" font-family="var(--font-mono)">${pct}%</text>
          <text x="110" y="114" text-anchor="middle" font-size="11" fill="var(--text-muted)">Monitored</text>
        </svg>
        <div class="coverage-stats-row">
          <div><span class="text-muted">Total Discovered:</span> <strong class="font-mono">${total}</strong></div>
          <div><span class="text-muted">Monitored:</span> <strong class="font-mono" style="color: var(--color-success);">${monitored}</strong></div>
          <div><span class="text-muted">Unmonitored:</span> <strong class="font-mono" style="color: var(--color-warning);">${unmonitored}</strong></div>
        </div>
      </div>
    `);
  }
}

window.AnalyticsWidgetsComponent = AnalyticsWidgetsComponent;

