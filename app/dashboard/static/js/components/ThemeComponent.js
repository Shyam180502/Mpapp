/**
 * ThemeComponent.js
 * Modular Enterprise Theme Management Component.
 * Supports server-side persistence, real-time color picking, and enterprise palette presets.
 */
class ThemeComponent {
  constructor() {
    this.currentTheme = null;
    this.presets = {
      "navy": {
        name: "Navy NOC (Default)",
        mode: "dark",
        primary_color: "#3B82F6",
        accent_color: "#8B5CF6",
        bg_color: "#0B0F19",
        card_color: "#131B2E",
        border_color: "#232E4A",
        text_color: "#E2E8F0"
      },
      "emerald": {
        name: "Emerald Ops",
        mode: "dark",
        primary_color: "#10B981",
        accent_color: "#06B6D4",
        bg_color: "#0A1410",
        card_color: "#11221B",
        border_color: "#1E3B30",
        text_color: "#E6F4EA"
      },
      "crimson": {
        name: "Crimson Incident",
        mode: "dark",
        primary_color: "#EF4444",
        accent_color: "#F59E0B",
        bg_color: "#140A0C",
        card_color: "#221216",
        border_color: "#3F1E24",
        text_color: "#FDE8E8"
      },
      "slate": {
        name: "Slate Enterprise",
        mode: "dark",
        primary_color: "#6366F1",
        accent_color: "#38BDF8",
        bg_color: "#0F172A",
        card_color: "#1E293B",
        border_color: "#334155",
        text_color: "#F8FAFC"
      },
      "amber": {
        name: "Amber Cyber",
        mode: "dark",
        primary_color: "#F59E0B",
        accent_color: "#EC4899",
        bg_color: "#120E06",
        card_color: "#1E170A",
        border_color: "#3D2E14",
        text_color: "#FEF3C7"
      },
      "light": {
        name: "Clean Light Enterprise",
        mode: "light",
        primary_color: "#2563EB",
        accent_color: "#7C3AED",
        bg_color: "#F8FAFC",
        card_color: "#FFFFFF",
        border_color: "#E2E8F0",
        text_color: "#0F172A"
      }
    };
  }

  async init() {
    await this.fetchServerTheme();
  }

  async fetchServerTheme() {
    try {
      const res = await fetch("/api/v1/config/theme");
      if (res.ok) {
        const theme = await res.json();
        this.applyTheme(theme);
      }
    } catch (e) {
      console.warn("Could not load server theme, using default", e);
      this.applyTheme(this.presets.navy);
    }
  }

  applyTheme(theme) {
    this.currentTheme = { ...theme };
    if (window.ThemeTokens) {
      ThemeTokens.setColorToken("--color-primary", theme.primary_color || "#3B82F6", "--color-primary-rgb");
      ThemeTokens.setColorToken("--color-purple", theme.accent_color || "#8B5CF6", "--color-purple-rgb");
      ThemeTokens.setColorToken("--bg-main", theme.bg_color || "#0B0F19");
      ThemeTokens.setColorToken("--bg-card", theme.card_color || "#131B2E");
      ThemeTokens.setColorToken("--border-color", theme.border_color || "#232E4A", "--border-color-rgb");
      ThemeTokens.setColorToken("--text-main", theme.text_color || "#E2E8F0");
    } else {
      const root = document.documentElement;
      root.style.setProperty("--color-primary", theme.primary_color || "#3B82F6");
      root.style.setProperty("--color-purple", theme.accent_color || "#8B5CF6");
      root.style.setProperty("--bg-main", theme.bg_color || "#0B0F19");
      root.style.setProperty("--bg-card", theme.card_color || "#131B2E");
      root.style.setProperty("--border-color", theme.border_color || "#232E4A");
      root.style.setProperty("--text-main", theme.text_color || "#E2E8F0");
    }

    const root = document.documentElement;
    if (theme.border_radius) {
      root.style.setProperty("--border-radius", theme.border_radius);
    }

    // Set card hover brightness based on card color
    root.style.setProperty("--bg-card-hover", this._adjustBrightness(theme.card_color || "#131B2E", 15));

    // Update form controls if present in DOM
    this.updateControls();
  }

  _adjustBrightness(hex, percent) {
    hex = hex.replace("#", "");
    if (hex.length === 3) hex = hex.split("").map(c => c + c).join("");
    const num = parseInt(hex, 16);
    let r = (num >> 16) + Math.round(255 * (percent / 100));
    let g = ((num >> 8) & 0x00FF) + Math.round(255 * (percent / 100));
    let b = (num & 0x0000FF) + Math.round(255 * (percent / 100));
    r = Math.min(255, Math.max(0, r));
    g = Math.min(255, Math.max(0, g));
    b = Math.min(255, Math.max(0, b));
    return `#${((1 << 24) + (r << 16) + (g << 8) + b).toString(16).slice(1)}`;
  }

  async saveTheme(themeUpdates) {
    try {
      const res = await fetch("/api/v1/config/theme", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(themeUpdates)
      });
      if (res.ok) {
        const saved = await res.json();
        this.applyTheme(saved);
        if (window.Toast) {
          Toast.show("Theme configuration persisted to server", "success");
        }
        return saved;
      } else if (res.status === 403 && window.Toast) {
        Toast.show("NOC_ADMIN privileges required to persist theme changes", "warning");
      }
    } catch (e) {
      console.error("Save theme error", e);
      if (window.Toast) {
        Toast.show("Failed to persist theme to server", "danger");
      }
    }
  }

  applyPreset(presetKey) {
    const preset = this.presets[presetKey];
    if (preset) {
      this.applyTheme(preset);
      this.saveTheme(preset);
    }
  }

  updateControls() {
    if (!this.currentTheme) return;
    const setVal = (id, val) => {
      const el = document.getElementById(id);
      if (el) el.value = val;
    };
    setVal("theme-picker-primary", this.currentTheme.primary_color);
    setVal("theme-picker-accent", this.currentTheme.accent_color);
    setVal("theme-picker-bg", this.currentTheme.bg_color);
    setVal("theme-picker-card", this.currentTheme.card_color);
    setVal("theme-picker-border", this.currentTheme.border_color);
    setVal("theme-picker-text", this.currentTheme.text_color);
  }

  renderConfigurationPage(containerId) {
    const container = document.getElementById(containerId);
    if (!container) return;

    container.innerHTML = `
      <div class="panel">
        <div class="panel-header">
          <h2>Enterprise UI Theme & Color Configuration</h2>
          <span class="badge badge-info">Persistent Design System</span>
        </div>
        <div class="panel-body" style="padding: 20px;">
          <p class="text-muted" style="margin-bottom: 20px;">
            Customize the Network Operations Center color palette, surface densities, and accent themes. Changes are immediately applied live and persisted server-side.
          </p>

          <h3 style="font-size: 14px; margin-bottom: 12px; color: var(--color-primary);">1. Quick Enterprise Palette Presets</h3>
          <div class="theme-presets-grid" style="display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; margin-bottom: 24px;">
            ${Object.entries(this.presets).map(([key, preset]) => `
              <button class="btn btn-outline" style="justify-content: flex-start; gap: 8px;" onclick="themeComponent.applyPreset('${key}')">
                <span style="width: 14px; height: 14px; border-radius: 50%; background: ${preset.primary_color};"></span> ${preset.name}
              </button>
            `).join("")}
          </div>

          <h3 style="font-size: 14px; margin-bottom: 12px; color: var(--color-primary);">2. Custom Color Picker & Fine-Tuning</h3>
          <div class="color-picker-grid" style="display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px; margin-bottom: 24px;">
            ${this._getColorFieldSpecs().map(f => {
              const val = this.currentTheme?.[f.key] || f.fallback;
              return `
                <div class="color-control-card" style="background: var(--bg-main); padding: 12px; border-radius: var(--border-radius-sm); border: 1px solid var(--border-color);">
                  <label style="display: block; font-size: 12px; margin-bottom: 6px; font-weight: 600;">${f.label}</label>
                  <div style="display: flex; align-items: center; gap: 10px;">
                    <input type="color" id="${f.inputId}" value="${val}" style="width: 38px; height: 38px; cursor: pointer; border: none; background: transparent;" onchange="themeComponent.onLiveColorChange('${f.key}', this.value)">
                    <span class="font-mono text-muted" id="${f.hexId}" style="font-size: 12px;">${val}</span>
                  </div>
                </div>
              `;
            }).join("")}
          </div>

          <div style="display: flex; justify-content: flex-end; gap: 10px;">
            <button class="btn btn-outline" onclick="themeComponent.applyPreset('navy')">Reset to Default</button>
            <button class="btn btn-primary" onclick="themeComponent.saveCustomColors()">Save & Persist Configuration</button>
          </div>
        </div>
      </div>
    `;
  }

  _getColorFieldSpecs() {
    const palette = window.ThemeTokens ? ThemeTokens.getPalette() : {};
    return [
      { key: "primary_color", label: "Primary Accent Color", inputId: "theme-picker-primary", hexId: "primary-hex-val", fallback: palette.primary || "#3B82F6" },
      { key: "accent_color", label: "Secondary Accent Color", inputId: "theme-picker-accent", hexId: "accent-hex-val", fallback: palette.purple || "#8B5CF6" },
      { key: "bg_color", label: "Background Canvas", inputId: "theme-picker-bg", hexId: "bg-hex-val", fallback: palette.bgMain || "#0B0F19" },
      { key: "card_color", label: "Card / Panel Surface", inputId: "theme-picker-card", hexId: "card-hex-val", fallback: palette.bgCard || "#131B2E" },
      { key: "border_color", label: "Borders & Dividers", inputId: "theme-picker-border", hexId: "border-hex-val", fallback: palette.border || "#232E4A" },
      { key: "text_color", label: "Text / Foreground", inputId: "theme-picker-text", hexId: "text-hex-val", fallback: palette.textMain || "#E2E8F0" }
    ];
  }

  onLiveColorChange(key, value) {
    if (!this.currentTheme) this.currentTheme = {};
    this.currentTheme[key] = value;
    this.applyTheme(this.currentTheme);

    const valEl = document.getElementById(`${key.replace('_color', '').replace('_', '-')}-hex-val`);
    if (valEl) valEl.innerText = value.toUpperCase();
  }

  async saveCustomColors() {
    const customConfig = { preset_name: "Custom Enterprise" };
    for (const f of this._getColorFieldSpecs()) {
      customConfig[f.key] = document.getElementById(f.inputId)?.value || f.fallback;
    }
    await this.saveTheme(customConfig);
  }
}

// Global instance
window.themeComponent = new ThemeComponent();

