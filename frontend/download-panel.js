// HA supplies an authenticated connection. The URL only identifies a request.
class BatteryManagerDownload extends HTMLElement {
  set hass(value) {
    if (!value || this._hass?.connection !== value.connection)
      this.clearSession();
    this._hass = value;
    this.showRequest();
  }

  clearSession() {
    this._identity = null;
    this.replaceChildren();
  }

  disconnectedCallback() {
    this.clearSession();
  }

  connectedCallback() {
    this.showRequest();
  }

  set route(value) {
    this._route = value;
    this.showRequest();
  }

  showRequest() {
    const hass = this._hass;
    if (!hass) return;
    const key = (this._route?.path ?? window.location.pathname)
      .split("/")
      .at(-1);
    const identity = [hass.user.id, key, hass.language].join("/");
    if (this._identity === identity) return;
    this._identity = identity;
    const de = hass.language?.startsWith("de");
    const panel = document.createElement("main");
    panel.style.cssText = "padding:24px;color:var(--primary-text-color)";
    const heading = document.createElement("h1");
    heading.textContent = "Battery Manager";
    const button = document.createElement("button");
    button.textContent = de ? "Export herunterladen" : "Download export";
    button.style.cssText = "font:inherit;padding:12px 20px;cursor:pointer";
    const status = document.createElement("p");
    status.setAttribute("role", "status");
    button.onclick = async () => {
      button.disabled = true;
      status.textContent = "";
      try {
        const { name, content } = await hass.callWS({
          type: "battery_manager/download",
          key,
        });
        // An identical URL and user may refer to a new login. Only the
        // original request button survives uninterrupted sessions.
        if (!button.isConnected || !this.contains(button)) return;
        const link = document.createElement("a");
        link.href = URL.createObjectURL(
          new Blob([content], { type: "application/octet-stream" }),
        );
        link.download = name;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
        status.textContent = de ? "Download gestartet." : "Download started.";
      } catch (error) {
        if (error?.code !== "not_found") {
          status.textContent = de
            ? "Download fehlgeschlagen. Bitte erneut versuchen."
            : "Download failed. Please try again.";
          return;
        }
        status.textContent = de
          ? "Der Link ist abgelaufen oder gehört zu einem anderen Konto."
          : "This link has expired or belongs to another account.";
      } finally {
        button.disabled = false;
      }
    };
    panel.append(heading, button, status);
    this.replaceChildren(panel);
  }
}
if (!customElements.get("battery-manager-download")) {
  customElements.define("battery-manager-download", BatteryManagerDownload);
}
