/**
 * CollapsiblePanelComponent.js
 * Reusable collapsible & expandable panel wrapper shared across Topology Map,
 * 4 Analytics Widgets, Lifecycle Pipeline, Fault Console, and DataTables.
 */
class CollapsiblePanelComponent {
  /**
   * @param {Object} opts
   * @param {HTMLElement|string} opts.container
   * @param {string} opts.title
   * @param {string} [opts.badgeText]
   * @param {string} [opts.badgeClass="badge-info"]
   * @param {boolean} [opts.expandable=true]
   * @param {boolean} [opts.defaultCollapsed=false]
   * @param {string} [opts.bodyId]
   */
  constructor(opts) {
    this.container = typeof opts.container === "string"
      ? document.getElementById(opts.container)
      : opts.container;
    this.title = opts.title || "Panel";
    this.badgeText = opts.badgeText || null;
    this.badgeClass = opts.badgeClass || "badge-info";
    this.expandable = opts.expandable !== false;
    this.collapsed = Boolean(opts.defaultCollapsed);
    this.expanded = false;
    this.bodyId = opts.bodyId || `collapsible-body-${Math.random().toString(36).slice(2, 8)}`;

    this.panelEl = null;
    this.bodyEl = null;
    this.toggleBtn = null;
    this.expandBtn = null;

    if (this.container) {
      this.render();
    }
  }

  render() {
    if (!this.container) return;
    this.container.innerHTML = "";

    const panel = document.createElement("section");
    panel.className = "panel collapsible-panel";
    if (this.collapsed) panel.classList.add("is-collapsed");

    const header = document.createElement("div");
    header.className = "panel-header collapsible-header";

    const left = document.createElement("div");
    left.className = "collapsible-title-group";

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "panel-icon-btn panel-collapse-btn";
    toggleBtn.setAttribute("aria-expanded", String(!this.collapsed));
    toggleBtn.title = this.collapsed ? "Expand section" : "Collapse section";
    toggleBtn.innerHTML = this.collapsed ? "&#9656;" : "&#9662;";
    toggleBtn.addEventListener("click", () => this.toggleCollapse());

    const h2 = document.createElement("h2");
    h2.textContent = this.title;
    h2.style.cursor = "pointer";
    h2.addEventListener("click", () => this.toggleCollapse());

    left.appendChild(toggleBtn);
    left.appendChild(h2);

    if (this.badgeText) {
      const badge = document.createElement("span");
      badge.className = `badge ${this.badgeClass}`;
      badge.textContent = this.badgeText;
      left.appendChild(badge);
    }

    const right = document.createElement("div");
    right.className = "collapsible-actions";

    if (this.expandable) {
      const expandBtn = document.createElement("button");
      expandBtn.type = "button";
      expandBtn.className = "panel-icon-btn panel-expand-btn";
      expandBtn.title = "Expand / Restore widget";
      expandBtn.innerHTML = "&#x2922;";
      expandBtn.addEventListener("click", () => this.toggleExpand());
      right.appendChild(expandBtn);
      this.expandBtn = expandBtn;
    }

    header.appendChild(left);
    header.appendChild(right);

    const body = document.createElement("div");
    body.className = "collapsible-body";
    body.id = this.bodyId;
    if (this.collapsed) body.style.display = "none";

    panel.appendChild(header);
    panel.appendChild(body);
    this.container.appendChild(panel);

    this.panelEl = panel;
    this.bodyEl = body;
    this.toggleBtn = toggleBtn;
  }

  getBodyElement() {
    return this.bodyEl;
  }

  setContent(html) {
    if (this.bodyEl) {
      this.bodyEl.innerHTML = html;
    }
  }

  toggleCollapse() {
    this.collapsed = !this.collapsed;
    if (this.panelEl) this.panelEl.classList.toggle("is-collapsed", this.collapsed);
    if (this.bodyEl) this.bodyEl.style.display = this.collapsed ? "none" : "";
    if (this.toggleBtn) {
      this.toggleBtn.innerHTML = this.collapsed ? "&#9656;" : "&#9662;";
      this.toggleBtn.setAttribute("aria-expanded", String(!this.collapsed));
      this.toggleBtn.title = this.collapsed ? "Expand section" : "Collapse section";
    }
  }

  toggleExpand() {
    this.expanded = !this.expanded;
    if (this.panelEl) this.panelEl.classList.toggle("is-maximized", this.expanded);
    if (this.collapsed && this.expanded) this.toggleCollapse();
    if (this.expandBtn) {
      this.expandBtn.innerHTML = this.expanded ? "&#x2715;" : "&#x2922;";
      this.expandBtn.title = this.expanded ? "Restore size" : "Expand widget";
    }
  }

  /**
   * Enhances any existing `.panel` DOM element to become collapsible & optionally expandable
   * without duplicating markup.
   */
  static enhance(panelEl, { expandable = true, defaultCollapsed = false } = {}) {
    if (!panelEl || panelEl.dataset.collapsibleBound === "1") return;
    const header = panelEl.querySelector(":scope > .panel-header");
    if (!header) return;

    panelEl.dataset.collapsibleBound = "1";
    panelEl.classList.add("collapsible-panel");

    // Wrap everything after .panel-header into .collapsible-body
    const bodyChildren = Array.from(panelEl.children).filter(el => el !== header);
    const bodyWrap = document.createElement("div");
    bodyWrap.className = "collapsible-body";
    bodyChildren.forEach(child => bodyWrap.appendChild(child));
    panelEl.appendChild(bodyWrap);

    let collapsed = Boolean(defaultCollapsed);
    let expanded = false;

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "panel-icon-btn panel-collapse-btn";
    toggleBtn.innerHTML = collapsed ? "&#9656;" : "&#9662;";
    toggleBtn.title = collapsed ? "Expand section" : "Collapse section";

    const firstChild = header.firstElementChild;
    if (firstChild && !firstChild.classList.contains("collapsible-title-group")) {
      const titleGroup = document.createElement("div");
      titleGroup.className = "collapsible-title-group";
      header.insertBefore(titleGroup, firstChild);
      titleGroup.appendChild(toggleBtn);
      titleGroup.appendChild(firstChild);
    } else {
      header.prepend(toggleBtn);
    }

    const syncCollapse = () => {
      panelEl.classList.toggle("is-collapsed", collapsed);
      bodyWrap.style.display = collapsed ? "none" : "";
      toggleBtn.innerHTML = collapsed ? "&#9656;" : "&#9662;";
      toggleBtn.setAttribute("aria-expanded", String(!collapsed));
      toggleBtn.title = collapsed ? "Expand section" : "Collapse section";
    };

    toggleBtn.addEventListener("click", () => {
      collapsed = !collapsed;
      syncCollapse();
    });

    if (expandable) {
      const expandBtn = document.createElement("button");
      expandBtn.type = "button";
      expandBtn.className = "panel-icon-btn panel-expand-btn";
      expandBtn.innerHTML = "&#x2922;";
      expandBtn.title = "Expand / Restore panel";
      expandBtn.addEventListener("click", () => {
        expanded = !expanded;
        panelEl.classList.toggle("is-maximized", expanded);
        if (collapsed && expanded) {
          collapsed = false;
          syncCollapse();
        }
        expandBtn.innerHTML = expanded ? "&#x2715;" : "&#x2922;";
        expandBtn.title = expanded ? "Restore size" : "Expand / Restore panel";
      });
      header.appendChild(expandBtn);
    }

    if (collapsed) syncCollapse();
  }

  static enhanceAll(selector = ".panel[data-collapsible]") {
    document.querySelectorAll(selector).forEach(el => {
      const defaultCollapsed = el.getAttribute("data-collapsed") === "true";
      const expandable = el.getAttribute("data-expandable") !== "false";
      CollapsiblePanelComponent.enhance(el, { expandable, defaultCollapsed });
    });
  }
}

window.CollapsiblePanelComponent = CollapsiblePanelComponent;

