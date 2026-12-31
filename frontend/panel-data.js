// One authenticated request and invalidation subscription per HA session, shared
// by the panel and cards. Never carry cached permissions across connections.
const sessions = new WeakMap();

// HA may retain the last state in memory after access was revoked. In
// particular, entity IDs in aggregate plan attributes are not permissions.
export function authorizedHass(hass, inventory) {
  const states = Object.create(null);
  for (const device of inventory?.devices ?? []) {
    for (const id of Object.values(device.entities ?? {})) {
      if (hass.states?.[id]) states[id] = hass.states[id];
    }
  }
  return Object.create(hass, {
    states: { value: states, enumerable: true },
    batteryManagerInventory: { value: inventory },
  });
}

export function navigate(path) {
  history.pushState(null, "", path);
  window.dispatchEvent(
    new CustomEvent("location-changed", { detail: { replace: false } }),
  );
}

export function subscribeInventory(hass, callback, onInvalidate) {
  const connection = hass.connection ?? hass;
  const user = JSON.stringify([hass.user?.id, hass.user?.is_admin]);
  let session = sessions.get(connection);
  if (!session || session.user !== user) {
    session?.close();
    session = inventorySession(hass, connection, user);
    sessions.set(connection, session);
  }
  session.clients.set(callback, onInvalidate);
  if (session.result) {
    queueMicrotask(() => {
      if (session.clients.has(callback) && session.result)
        callback(...session.result);
    });
  }
  return () => {
    session.clients.delete(callback);
    if (!session.clients.size && sessions.get(connection) === session) {
      session.close();
      sessions.delete(connection);
    }
  };
}

export function refreshInventory(hass) {
  return sessions.get(hass.connection ?? hass)?.refresh();
}

function inventorySession(hass, connection, user) {
  let generation = 0;
  let unsubscribe;
  let closed = false;
  const clients = new Map();
  const session = {
    clients,
    user,
    refresh,
    close() {
      closed = true;
      clients.clear();
      unsubscribe?.();
      connection.removeEventListener?.("ready", refresh);
      connection.removeEventListener?.("disconnected", offline);
    },
  };
  function publish(value, error) {
    if (closed) return;
    session.result = [value, error];
    for (const listener of clients.keys()) listener(value, error);
  }
  function offline() {
    generation++;
    publish(null, "offline");
  }
  async function refresh() {
    if (closed) return;
    const token = ++generation;
    if (session.result) {
      session.result = null;
      for (const invalidate of clients.values()) invalidate?.();
    }
    let value;
    try {
      value = await hass.callWS({ type: "battery_manager/inventory" });
      if (!value?.entry_id || !Array.isArray(value.devices)) throw new Error();
    } catch (error) {
      if (token === generation) publish(null, error?.code ?? "unavailable");
      return;
    }
    if (token === generation) publish(value, null);
  }
  async function start() {
    if (connection.subscribeMessage) {
      try {
        unsubscribe = await connection.subscribeMessage(refresh, {
          type: "battery_manager/inventory_changed",
        });
        if (closed) unsubscribe();
      } catch {
        // A server being upgraded can temporarily lack this command.
        // Reading the current inventory still gives a useful error or view.
      }
    }
    await refresh();
  }
  connection.addEventListener?.("ready", refresh);
  connection.addEventListener?.("disconnected", offline);
  void start();
  return session;
}

// HA's state stream omits repeated reports of the same value. Refresh only
// the timestamps of authorized meters while the overview is open. The
// underlying readings and all quality gates stay in the regular state path.
export class PowerReports {
  watch(hass, inventory, render) {
    if (this.inventory !== inventory) {
      this.stop();
      if (inventory) {
        this.inventory = inventory;
        const request = async () => {
          let result;
          try {
            result = await hass.callWS({
              type: "battery_manager/inventory",
              power_reports: true,
            });
          } catch {
            // Keep the original expiry if the optional timestamp read fails.
          }
          if (this.request !== request) return;
          this.timer = setTimeout(request, 15000);
          if (result?.entry_id === inventory.entry_id && result.power_reports) {
            this.reports = result.power_reports;
            render();
          }
        };
        this.request = request;
        void request();
      }
    }
    return this.reports;
  }
  stop() {
    clearTimeout(this.timer);
    this.inventory = undefined;
    this.reports = undefined;
    this.request = undefined;
  }
}
