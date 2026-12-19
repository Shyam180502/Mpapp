/**
 * ThemeTokens.js
 * Runtime bridge between CSS design tokens (tokens.css) and JS/Canvas components.
 * Ensures JS visualizations (e.g., network topology canvas, theme pickers) read
 * from the exact same CSS custom properties as stylesheets.
 */
class ThemeTokens {
  static get(tokenName, fallback = "") {
    const val = getComputedStyle(document.documentElement).getPropertyValue(tokenName).trim();
    return val || fallback;
  }

  static hexToRgbTuple(hex) {
    if (!hex) return null;
    let clean = hex.replace("#", "").trim();
    if (clean.length === 3) {
      clean = clean.split("").map(c => c + c).join("");
    }
    if (clean.length !== 6) return null;
    const num = parseInt(clean, 16);
    if (Number.isNaN(num)) return null;
    return `${(num >> 16) & 255}, ${(num >> 8) & 255}, ${num & 255}`;
  }

  static rgba(rgbTokenName, alpha, fallbackRgb = "59, 130, 246") {
    const rgb = this.get(rgbTokenName, fallbackRgb);
    return `rgba(${rgb}, ${alpha})`;
  }

  static setColorToken(cssVar, hexValue, rgbVar = null) {
    if (!hexValue) return;
    const root = document.documentElement;
    root.style.setProperty(cssVar, hexValue);
    if (rgbVar) {
      const tuple = this.hexToRgbTuple(hexValue);
      if (tuple) root.style.setProperty(rgbVar, tuple);
    }
  }

  static getPalette() {
    return {
      bgMain: this.get("--bg-main", "#0B0F19"),
      bgCard: this.get("--bg-card", "#131B2E"),
      border: this.get("--border-color", "#232E4A"),
      textMain: this.get("--text-main", "#E2E8F0"),
      textMuted: this.get("--text-muted", "#8E9BB2"),
      primary: this.get("--color-primary", "#3B82F6"),
      success: this.get("--color-success", "#10B981"),
      warning: this.get("--color-warning", "#F59E0B"),
      danger: this.get("--color-danger", "#EF4444"),
      info: this.get("--color-info", "#06B6D4"),
      purple: this.get("--color-purple", "#8B5CF6"),
      packet: this.get("--color-packet", "#38BDF8")
    };
  }
}

window.ThemeTokens = ThemeTokens;

