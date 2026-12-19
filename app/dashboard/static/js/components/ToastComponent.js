/**
 * ToastComponent.js
 * Non-blocking enterprise toast notifications.
 */
class ToastComponent {
  constructor() {
    this.container = null;
    this._ensureContainer();
  }

  _ensureContainer() {
    if (!document.getElementById("toast-container")) {
      const div = document.createElement("div");
      div.id = "toast-container";
      div.style.cssText = "position: fixed; bottom: 20px; right: 20px; z-index: 9999; display: flex; flex-direction: column; gap: 8px;";
      document.body.appendChild(div);
      this.container = div;
    } else {
      this.container = document.getElementById("toast-container");
    }
  }

  show(message, type = "info", duration = 3500) {
    this._ensureContainer();
    const toast = document.createElement("div");
    let bg = "var(--color-primary)";
    if (type === "success") bg = "var(--color-success)";
    if (type === "warning") bg = "var(--color-warning)";
    if (type === "danger") bg = "var(--color-danger)";

    toast.style.cssText = `
      background: ${bg};
      color: var(--text-inverse);
      padding: 10px 16px;
      border-radius: var(--border-radius-sm);
      font-size: 13px;
      font-weight: 500;
      box-shadow: var(--shadow-toast);
      display: flex;
      align-items: center;
      gap: 10px;
      opacity: 0;
      transform: translateY(10px);
      transition: all 0.2s ease-out;
    `;
    toast.innerHTML = `<span>${message}</span>`;
    this.container.appendChild(toast);

    requestAnimationFrame(() => {
      toast.style.opacity = "1";
      toast.style.transform = "translateY(0)";
    });

    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateY(10px)";
      setTimeout(() => toast.remove(), 250);
    }, duration);
  }
}

window.Toast = new ToastComponent();

