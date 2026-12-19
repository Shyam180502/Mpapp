/**
 * NavigationComponent.js
 * Modular view switcher between NOC Operations, Patch Lifecycle, Audit Telemetry, Alert Logs, and Theme Settings.
 */
class NavigationComponent {
  constructor() {
    this.activeTab = "tab-ops";
  }

  init() {
    this.bindEvents();
    this.showTab("tab-ops");
  }

  bindEvents() {
    document.querySelectorAll(".nav-tab-btn").forEach(btn => {
      btn.addEventListener("click", (e) => {
        const target = e.currentTarget.getAttribute("data-tab");
        if (target) this.showTab(target);
      });
    });
  }

  showTab(tabId) {
    this.activeTab = tabId;

    // Update active tab button style
    document.querySelectorAll(".nav-tab-btn").forEach(btn => {
      if (btn.getAttribute("data-tab") === tabId) {
        btn.classList.add("active");
      } else {
        btn.classList.remove("active");
      }
    });

    // Update visibility of view containers
    document.querySelectorAll(".tab-view-content").forEach(view => {
      if (view.id === tabId) {
        view.style.display = "block";
      } else {
        view.style.display = "none";
      }
    });

    // If theme tab, ensure theme configuration view is rendered
    if (tabId === "tab-settings" && window.themeComponent) {
      window.themeComponent.renderConfigurationPage("theme-config-container");
    }

    // Refresh tables associated with active tab
    if (tabId === "tab-ops") {
      if (window.topologyMap) window.topologyMap.reload();
      if (window.devicesTable) window.devicesTable.reload();
      if (window.incidentsTable) window.incidentsTable.reload();
      if (window.recoveryTable) window.recoveryTable.reload();
    } else if (tabId === "tab-patching") {
      if (window.patchesTable) window.patchesTable.reload();
    } else if (tabId === "tab-telemetry") {
      if (window.telemetryTable) window.telemetryTable.reload();
    } else if (tabId === "tab-alerts") {
      if (window.alertsTable) window.alertsTable.reload();
    } else if (tabId === "tab-wifi") {
      if (typeof window.loadHomeWifiAndSmtpTab === "function") window.loadHomeWifiAndSmtpTab();
    } else if (tabId === "tab-docs") {
      if (window.docsTable) window.docsTable.reload();
    } else if (tabId === "tab-audit") {
      if (window.auditTable) window.auditTable.reload();
    }
  }
}

window.navComponent = new NavigationComponent();

