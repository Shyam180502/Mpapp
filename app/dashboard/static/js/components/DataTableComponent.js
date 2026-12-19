/**
 * DataTableComponent.js
 * Enterprise Server-Side Paginated, Searchable, and Sortable Data Table Component.
 * Supports handling datasets of 100,000+ records seamlessly through server pagination.
 */
class DataTableComponent {
  constructor(options) {
    this.containerId = options.containerId;
    this.endpoint = options.endpoint;
    this.columns = options.columns || [];
    this.title = options.title || "Data Table";
    this.badgeText = options.badgeText || null;
    this.badgeClass = options.badgeClass || "badge-info";
    this.defaultPageSize = options.defaultPageSize || 10;
    this.searchPlaceholder = options.searchPlaceholder || "Search records...";
    this.emptyMessage = options.emptyMessage || "No records found.";
    this.showSearch = options.showSearch !== false;
    this.showPageSize = options.showPageSize !== false;
    this.customFilters = options.customFilters || null;
    this.onRowClick = options.onRowClick || null;

    // Server-side State
    this.page = 1;
    this.pageSize = this.defaultPageSize;
    this.searchQuery = "";
    this.sortBy = options.defaultSortBy || "";
    this.sortOrder = options.defaultSortOrder || "asc";
    this.filterParams = {};

    this.isLoading = false;
    this.lastResponse = null;
    this.filterBar = null;
  }

  async init() {
    this.renderSkeleton();
    await this.fetchData();
  }

  setFilter(key, value) {
    if (value === null || value === undefined || value === "") {
      delete this.filterParams[key];
    } else {
      this.filterParams[key] = value;
    }
    this.page = 1;
    return this.fetchData();
  }

  async fetchData() {
    this.isLoading = true;
    this.updateLoadingState(true);

    try {
      const url = new URL(this.endpoint, window.location.origin);
      url.searchParams.set("page", this.page);
      url.searchParams.set("page_size", this.pageSize);
      if (this.searchQuery) url.searchParams.set("search", this.searchQuery);
      if (this.sortBy) {
        url.searchParams.set("sort_by", this.sortBy);
        url.searchParams.set("sort_order", this.sortOrder);
      }
      for (const [k, v] of Object.entries(this.filterParams)) {
        if (v !== null && v !== undefined && v !== "") {
          url.searchParams.set(k, v);
        }
      }

      const res = await fetch(url.toString());
      if (res.ok) {
        this.lastResponse = await res.json();
        this.renderTableContent();
      } else {
        console.error("Failed to fetch table data", res.status);
      }
    } catch (err) {
      console.error("Data table fetch error", err);
    } finally {
      this.isLoading = false;
      this.updateLoadingState(false);
    }
  }

  renderSkeleton() {
    const container = document.getElementById(this.containerId);
    if (!container) return;

    container.innerHTML = `
      <div class="panel">
        <div class="panel-header">
          <div style="display: flex; align-items: center; gap: 10px;">
            <h2>${this.title}</h2>
            ${this.badgeText ? `<span class="badge ${this.badgeClass}" id="${this.containerId}-badge">${this.badgeText}</span>` : ""}
          </div>
          <div id="${this.containerId}-filterbar"></div>
        </div>

        <div class="table-responsive">
          <table class="data-table">
            <thead>
              <tr>
                ${this.columns.map(col => `
                  <th style="${col.width ? `width: ${col.width};` : ''} ${col.sortable ? 'cursor: pointer;' : ''}" 
                      ${col.sortable ? `onclick="window['${this.containerId}_instance'].onHeaderSort('${col.key}')"` : ''}>
                    ${col.label} ${col.sortable ? '<span class="sort-icon">↕</span>' : ''}
                  </th>
                `).join("")}
              </tr>
            </thead>
            <tbody id="${this.containerId}-tbody">
              <tr><td colspan="${this.columns.length}" class="text-center text-muted">Loading server-side dataset...</td></tr>
            </tbody>
          </table>
        </div>

        <!-- Server-side Pagination Footer -->
        <div class="table-pagination-footer" id="${this.containerId}-footer" style="padding: 10px 16px; border-top: 1px solid var(--border-color); display: flex; justify-content: space-between; align-items: center; font-size: 12px;">
          <div class="text-muted" id="${this.containerId}-summary">Showing 0 of 0 records</div>
          <div class="pagination-buttons" id="${this.containerId}-pages" style="display: flex; gap: 6px;"></div>
        </div>
      </div>
    `;

    // Compose shared FilterBarComponent (DropdownComponent + SearchInputComponent)
    this.filterBar = new FilterBarComponent({
      container: `${this.containerId}-filterbar`,
      filters: this.customFilters || [],
      search: this.showSearch ? { placeholder: this.searchPlaceholder, value: this.searchQuery, debounceMs: 300 } : null,
      pageSize: this.showPageSize ? { options: [10, 25, 50, 100], value: this.pageSize } : null,
      actions: [
        { label: "↻", title: "Refresh dataset", onClick: () => this.fetchData() }
      ],
      onFilterChange: (param, val) => this.setFilter(param, val),
      onSearch: (query) => {
        this.searchQuery = query;
        this.page = 1;
        this.fetchData();
      },
      onPageSizeChange: (newSize) => {
        this.pageSize = newSize;
        this.page = 1;
        this.fetchData();
      }
    });

    // Expose instance on window for table sort & pagination click handlers
    window[`${this.containerId}_instance`] = this;

    if (window.CollapsiblePanelComponent) {
      CollapsiblePanelComponent.enhance(container.querySelector(".panel"), { expandable: true });
    }
  }

  renderTableContent() {
    const tbody = document.getElementById(`${this.containerId}-tbody`);
    const summary = document.getElementById(`${this.containerId}-summary`);
    const pagesContainer = document.getElementById(`${this.containerId}-pages`);

    if (!this.lastResponse || !tbody) return;

    const items = this.lastResponse.items || [];
    const total = this.lastResponse.total || 0;
    const page = this.lastResponse.page || 1;
    const pageSize = this.lastResponse.page_size || this.pageSize;
    const totalPages = this.lastResponse.total_pages || 1;

    // Update badge if present
    const badge = document.getElementById(`${this.containerId}-badge`);
    if (badge && this.lastResponse.active_count !== undefined) {
      badge.innerText = `${this.lastResponse.active_count} OPEN`;
    }

    if (items.length === 0) {
      tbody.innerHTML = `<tr><td colspan="${this.columns.length}" class="text-center text-muted" style="padding: 24px;">${this.emptyMessage}</td></tr>`;
      if (summary) summary.innerText = `Showing 0 of 0 records`;
      if (pagesContainer) pagesContainer.innerHTML = "";
      return;
    }

    // Render Rows
    tbody.innerHTML = items.map((row, idx) => `
      <tr ${this.onRowClick ? `style="cursor: pointer;" onclick="window['${this.containerId}_instance'].onRowClick(${idx})"` : ""}>
        ${this.columns.map(col => {
          let cellHtml = "";
          if (typeof col.render === "function") {
            cellHtml = col.render(row, idx);
          } else {
            cellHtml = row[col.key] !== undefined ? row[col.key] : "-";
          }
          return `<td style="${col.align ? `text-align: ${col.align};` : ''}">${cellHtml}</td>`;
        }).join("")}
      </tr>
    `).join("");

    // Render Pagination Summary
    const startRecord = Math.min((page - 1) * pageSize + 1, total);
    const endRecord = Math.min(page * pageSize, total);
    if (summary) {
      summary.innerText = `Showing ${startRecord}–${endRecord} of ${total} records (Page ${page}/${totalPages})`;
    }

    // Render Page Nav Buttons
    if (pagesContainer) {
      let btnsHtml = "";

      // Previous button
      btnsHtml += `
        <button class="btn btn-outline btn-sm" ${page <= 1 ? "disabled style='opacity: 0.5; cursor: not-allowed;'" : ""} 
                onclick="window['${this.containerId}_instance'].goToPage(${page - 1})">‹ Prev</button>
      `;

      // Page numbers (smart window)
      const maxButtons = 5;
      let startP = Math.max(1, page - 2);
      let endP = Math.min(totalPages, startP + maxButtons - 1);
      if (endP - startP < maxButtons - 1) {
        startP = Math.max(1, endP - maxButtons + 1);
      }

      for (let p = startP; p <= endP; p++) {
        const isActive = (p === page);
        btnsHtml += `
          <button class="btn btn-sm ${isActive ? "btn-primary" : "btn-outline"}" 
                  onclick="window['${this.containerId}_instance'].goToPage(${p})">${p}</button>
        `;
      }

      // Next button
      btnsHtml += `
        <button class="btn btn-outline btn-sm" ${page >= totalPages ? "disabled style='opacity: 0.5; cursor: not-allowed;'" : ""} 
                onclick="window['${this.containerId}_instance'].goToPage(${page + 1})">Next ›</button>
      `;

      pagesContainer.innerHTML = btnsHtml;
    }
  }

  updateLoadingState(isLoading) {
    const tbody = document.getElementById(`${this.containerId}-tbody`);
    if (isLoading && tbody && (!this.lastResponse || !this.lastResponse.items.length)) {
      tbody.innerHTML = `<tr><td colspan="${this.columns.length}" class="text-center text-muted" style="padding: 20px;">Fetching server-side page ${this.page}...</td></tr>`;
    }
  }

  onHeaderSort(columnKey) {
    if (this.sortBy === columnKey) {
      this.sortOrder = (this.sortOrder === "asc") ? "desc" : "asc";
    } else {
      this.sortBy = columnKey;
      this.sortOrder = "asc";
    }
    this.page = 1;
    this.fetchData();
  }

  goToPage(p) {
    if (p < 1 || (this.lastResponse && p > this.lastResponse.total_pages)) return;
    this.page = p;
    this.fetchData();
  }

  reload() {
    return this.fetchData();
  }
}

window.DataTableComponent = DataTableComponent;

