/**
 * FormControls.js
 * Reusable, composable UI control primitives (DropdownComponent, SearchInputComponent, FilterBarComponent).
 * Single implementation shared across DataTableComponent and any standalone toolbar/filter views.
 */

class DropdownComponent {
  /**
   * @param {Object} opts
   * @param {HTMLElement|string} opts.container - Target mount element or ID
   * @param {string} [opts.label] - Default option label when includeAllOption is true
   * @param {Array<{value: string|number, label: string}>} [opts.options]
   * @param {string|number} [opts.value]
   * @param {boolean} [opts.includeAllOption=true]
   * @param {string} [opts.className="table-control-select"]
   * @param {string} [opts.ariaLabel]
   * @param {Function} [opts.onChange]
   */
  constructor(opts) {
    this.container = typeof opts.container === "string"
      ? document.getElementById(opts.container)
      : opts.container;
    this.label = opts.label || "All";
    this.options = opts.options || [];
    this.value = opts.value !== undefined && opts.value !== null ? String(opts.value) : "";
    this.includeAllOption = opts.includeAllOption !== false;
    this.className = opts.className || "table-control-select";
    this.ariaLabel = opts.ariaLabel || this.label;
    this.onChange = typeof opts.onChange === "function" ? opts.onChange : null;
    this.selectEl = null;

    if (this.container) {
      this.render();
    }
  }

  render() {
    if (!this.container) return;
    this.container.innerHTML = "";

    const select = document.createElement("select");
    select.className = this.className;
    select.setAttribute("aria-label", this.ariaLabel);

    this._populateOptions(select);
    select.value = this.value;

    select.addEventListener("change", (e) => {
      this.value = e.target.value;
      if (this.onChange) this.onChange(this.value);
    });

    this.selectEl = select;
    this.container.appendChild(select);
  }

  _populateOptions(select) {
    select.innerHTML = "";
    if (this.includeAllOption) {
      const allOpt = document.createElement("option");
      allOpt.value = "";
      allOpt.textContent = this.label;
      select.appendChild(allOpt);
    }
    for (const opt of this.options) {
      const el = document.createElement("option");
      el.value = String(opt.value);
      el.textContent = opt.label;
      select.appendChild(el);
    }
  }

  getValue() {
    return this.selectEl ? this.selectEl.value : this.value;
  }

  setValue(val, emit = false) {
    this.value = val !== undefined && val !== null ? String(val) : "";
    if (this.selectEl) {
      this.selectEl.value = this.value;
    }
    if (emit && this.onChange) {
      this.onChange(this.value);
    }
  }

  setOptions(options) {
    this.options = options || [];
    if (this.selectEl) {
      this._populateOptions(this.selectEl);
      this.selectEl.value = this.value;
    }
  }

  setDisabled(disabled) {
    if (this.selectEl) {
      this.selectEl.disabled = Boolean(disabled);
    }
  }
}


class SearchInputComponent {
  /**
   * @param {Object} opts
   * @param {HTMLElement|string} opts.container
   * @param {string} [opts.placeholder="Search..."]
   * @param {string} [opts.value=""]
   * @param {number} [opts.debounceMs=300]
   * @param {boolean} [opts.clearable=true]
   * @param {string} [opts.className="table-search-input"]
   * @param {string} [opts.ariaLabel]
   * @param {Function} [opts.onSearch]
   */
  constructor(opts) {
    this.container = typeof opts.container === "string"
      ? document.getElementById(opts.container)
      : opts.container;
    this.placeholder = opts.placeholder || "Search...";
    this.value = opts.value || "";
    this.debounceMs = opts.debounceMs !== undefined ? opts.debounceMs : 300;
    this.clearable = opts.clearable !== false;
    this.className = opts.className || "table-search-input";
    this.ariaLabel = opts.ariaLabel || this.placeholder;
    this.onSearch = typeof opts.onSearch === "function" ? opts.onSearch : null;

    this._timer = null;
    this.inputEl = null;
    this.clearBtn = null;

    if (this.container) {
      this.render();
    }
  }

  render() {
    if (!this.container) return;
    this.container.innerHTML = "";

    const wrapper = document.createElement("div");
    wrapper.className = "search-box-wrapper";

    const input = document.createElement("input");
    input.type = "text";
    input.className = this.className;
    input.placeholder = this.placeholder;
    input.value = this.value;
    input.setAttribute("aria-label", this.ariaLabel);

    input.addEventListener("input", () => {
      this._syncClearButton();
      this._scheduleSearch(input.value.trim());
    });

    input.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && input.value) {
        e.preventDefault();
        this.clear(true);
      }
    });

    wrapper.appendChild(input);
    this.inputEl = input;

    if (this.clearable) {
      const clearBtn = document.createElement("button");
      clearBtn.type = "button";
      clearBtn.className = "search-clear-btn";
      clearBtn.title = "Clear search";
      clearBtn.setAttribute("aria-label", "Clear search");
      clearBtn.textContent = "×";
      clearBtn.style.display = this.value ? "inline-flex" : "none";
      clearBtn.addEventListener("click", () => this.clear(true));
      wrapper.appendChild(clearBtn);
      this.clearBtn = clearBtn;
    }

    this.container.appendChild(wrapper);
  }

  _syncClearButton() {
    if (this.clearBtn && this.inputEl) {
      this.clearBtn.style.display = this.inputEl.value ? "inline-flex" : "none";
    }
  }

  _scheduleSearch(trimmedVal) {
    clearTimeout(this._timer);
    this._timer = setTimeout(() => {
      this.value = trimmedVal;
      if (this.onSearch) this.onSearch(this.value);
    }, this.debounceMs);
  }

  getValue() {
    return this.inputEl ? this.inputEl.value.trim() : this.value;
  }

  setValue(val, emit = false) {
    this.value = val ? String(val).trim() : "";
    if (this.inputEl) {
      this.inputEl.value = this.value;
      this._syncClearButton();
    }
    if (emit && this.onSearch) {
      clearTimeout(this._timer);
      this.onSearch(this.value);
    }
  }

  clear(emit = true) {
    clearTimeout(this._timer);
    this.value = "";
    if (this.inputEl) {
      this.inputEl.value = "";
      this._syncClearButton();
      this.inputEl.focus();
    }
    if (emit && this.onSearch) {
      this.onSearch("");
    }
  }
}


class FilterBarComponent {
  /**
   * Composes SearchInputComponent + DropdownComponent filters + optional pageSize & action buttons.
   * @param {Object} opts
   * @param {HTMLElement|string} opts.container
   * @param {Array<{param: string, label: string, options: Array, value?: string}>} [opts.filters]
   * @param {Object|null} [opts.search] - { placeholder, value, debounceMs }
   * @param {Object|null} [opts.pageSize] - { options, value }
   * @param {Array<{label: string, title?: string, className?: string, onClick: Function}>} [opts.actions]
   * @param {Function} [opts.onFilterChange] - (param, value) => void
   * @param {Function} [opts.onSearch] - (query) => void
   * @param {Function} [opts.onPageSizeChange] - (pageSizeNum) => void
   * @param {Function} [opts.onReset] - () => void
   * @param {boolean} [opts.showReset=false]
   */
  constructor(opts) {
    this.container = typeof opts.container === "string"
      ? document.getElementById(opts.container)
      : opts.container;
    this.filters = opts.filters || [];
    this.searchConfig = opts.search || null;
    this.pageSizeConfig = opts.pageSize || null;
    this.actions = opts.actions || [];
    this.showReset = Boolean(opts.showReset);

    this.onFilterChange = typeof opts.onFilterChange === "function" ? opts.onFilterChange : null;
    this.onSearch = typeof opts.onSearch === "function" ? opts.onSearch : null;
    this.onPageSizeChange = typeof opts.onPageSizeChange === "function" ? opts.onPageSizeChange : null;
    this.onReset = typeof opts.onReset === "function" ? opts.onReset : null;

    this.dropdowns = new Map();
    this.searchInput = null;
    this.pageSizeDropdown = null;

    if (this.container) {
      this.render();
    }
  }

  render() {
    if (!this.container) return;
    this.container.innerHTML = "";
    this.container.className = "table-header-controls filter-bar";
    this.dropdowns.clear();

    // 1. Custom Dropdown Filters
    for (const f of this.filters) {
      const mount = document.createElement("div");
      mount.className = "filter-bar-item";
      this.container.appendChild(mount);

      const dd = new DropdownComponent({
        container: mount,
        label: f.label,
        options: f.options || [],
        value: f.value !== undefined ? f.value : "",
        includeAllOption: f.includeAllOption !== false,
        onChange: (val) => {
          if (this.onFilterChange) this.onFilterChange(f.param, val);
        }
      });
      this.dropdowns.set(f.param, dd);
    }

    // 2. Debounced Search Input
    if (this.searchConfig) {
      const mount = document.createElement("div");
      mount.className = "filter-bar-item";
      this.container.appendChild(mount);

      this.searchInput = new SearchInputComponent({
        container: mount,
        placeholder: this.searchConfig.placeholder || "Search records...",
        value: this.searchConfig.value || "",
        debounceMs: this.searchConfig.debounceMs ?? 300,
        onSearch: (q) => {
          if (this.onSearch) this.onSearch(q);
        }
      });
    }

    // 3. Page Size Dropdown
    if (this.pageSizeConfig) {
      const mount = document.createElement("div");
      mount.className = "filter-bar-item";
      this.container.appendChild(mount);

      const sizes = this.pageSizeConfig.options || [10, 25, 50, 100];
      this.pageSizeDropdown = new DropdownComponent({
        container: mount,
        label: "Page size",
        includeAllOption: false,
        value: String(this.pageSizeConfig.value || 10),
        options: sizes.map(s => ({ value: String(s), label: `${s} / page` })),
        ariaLabel: "Rows per page",
        onChange: (val) => {
          if (this.onPageSizeChange) this.onPageSizeChange(parseInt(val, 10));
        }
      });
    }

    // 4. Optional Reset Button
    if (this.showReset && (this.filters.length > 0 || this.searchConfig)) {
      const resetBtn = document.createElement("button");
      resetBtn.type = "button";
      resetBtn.className = "btn btn-outline btn-sm";
      resetBtn.title = "Clear all filters and search";
      resetBtn.textContent = "Clear";
      resetBtn.addEventListener("click", () => this.reset(true));
      this.container.appendChild(resetBtn);
    }

    // 5. Additional Action Buttons (e.g. Refresh)
    for (const act of this.actions) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = act.className || "btn btn-outline btn-sm";
      if (act.title) btn.title = act.title;
      btn.textContent = act.label;
      btn.addEventListener("click", () => act.onClick && act.onClick());
      this.container.appendChild(btn);
    }
  }

  getState() {
    const filters = {};
    for (const [param, dd] of this.dropdowns.entries()) {
      const val = dd.getValue();
      if (val !== "") filters[param] = val;
    }
    return {
      search: this.searchInput ? this.searchInput.getValue() : "",
      filters,
      pageSize: this.pageSizeDropdown ? parseInt(this.pageSizeDropdown.getValue(), 10) : null
    };
  }

  setFilter(param, val, emit = false) {
    const dd = this.dropdowns.get(param);
    if (dd) dd.setValue(val, emit);
  }

  reset(emit = true) {
    for (const dd of this.dropdowns.values()) {
      dd.setValue("", false);
    }
    if (this.searchInput) {
      this.searchInput.setValue("", false);
    }
    if (emit && this.onReset) {
      this.onReset();
    }
  }
}

window.DropdownComponent = DropdownComponent;
window.SearchInputComponent = SearchInputComponent;
window.FilterBarComponent = FilterBarComponent;

