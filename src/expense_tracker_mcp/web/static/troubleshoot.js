(function () {
  "use strict";

  var summary = document.getElementById("status-summary");
  var list = document.getElementById("status-list");
  var refresh = document.getElementById("status-refresh");

  function formatUptime(seconds) {
    if (typeof seconds !== "number" || !isFinite(seconds)) return "—";
    var total = Math.max(0, Math.floor(seconds));
    var hours = Math.floor(total / 3600);
    var minutes = Math.floor((total % 3600) / 60);
    var secs = total % 60;
    if (hours > 0) return hours + "h " + minutes + "m";
    if (minutes > 0) return minutes + "m " + secs + "s";
    return secs + "s";
  }

  function clearList() {
    while (list.firstChild) list.removeChild(list.firstChild);
  }

  function addRow(label, value, ok) {
    var row = document.createElement("div");
    row.className = "status-row";
    var dt = document.createElement("dt");
    dt.textContent = label;
    var dd = document.createElement("dd");
    if (typeof ok === "boolean") {
      var pill = document.createElement("span");
      pill.className = "status-pill " + (ok ? "status-ok" : "status-bad");
      pill.textContent = value;
      dd.appendChild(pill);
    } else {
      dd.textContent = value;
    }
    row.appendChild(dt);
    row.appendChild(dd);
    list.appendChild(row);
  }

  function setSummary(text, kind) {
    summary.textContent = text;
    summary.className = "status-summary" + (kind ? " " + kind : "");
  }

  function loadStatus() {
    clearList();
    setSummary("Checking service status…", "");
    fetch("/api/status", { cache: "no-store" })
      .then(function (response) {
        if (!response.ok) throw new Error("status HTTP " + response.status);
        return response.json();
      })
      .then(function (data) {
        setSummary(
          "Expense Tracker MCP is online and responding.",
          "status-ok"
        );
        addRow("API", "Online", true);
        addRow("Version", data.version || "unknown", null);
        addRow("Uptime", formatUptime(data.uptime_seconds), null);
        addRow("Connector URL", data.connector_url || "—", null);
        addRow(
          "Requests handled",
          String(
            data.metrics && typeof data.metrics.requests_total === "number"
              ? data.metrics.requests_total
              : "—"
          ),
          null
        );
        addRow(
          "Auth failures",
          String(
            data.metrics && typeof data.metrics.auth_failures_total === "number"
              ? data.metrics.auth_failures_total
              : "—"
          ),
          null
        );
        addRow(
          "Tool errors",
          String(
            data.metrics && typeof data.metrics.tool_errors_total === "number"
              ? data.metrics.tool_errors_total
              : "—"
          ),
          null
        );
        return fetch("/healthz", { cache: "no-store" });
      })
      .then(function (response) {
        return response
          .json()
          .catch(function () { return {}; })
          .then(function (body) {
            if (response.ok) {
              addRow("Database readiness", "Ready", true);
            } else {
              addRow(
                "Database readiness",
                "Unavailable — " + (body.hint || "retry in a few seconds"),
                false
              );
            }
          });
      })
      .catch(function (error) {
        setSummary(
          "Could not reach the service status endpoint. Check your network or try again shortly. (" +
            error.message + ")",
          "status-bad"
        );
        addRow("API", "Unreachable", false);
      });
  }

  function copyConnectorUrl() {
    var el = document.getElementById("connector-url");
    var text = el ? el.textContent.trim() : "";
    if (!text) return;
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(function () {
        var btn = document.getElementById("copy-connector");
        if (btn) btn.textContent = "Copied";
      });
    }
  }

  if (refresh) refresh.addEventListener("click", loadStatus);
  var copyBtn = document.getElementById("copy-connector");
  if (copyBtn) copyBtn.addEventListener("click", copyConnectorUrl);
  loadStatus();
})();
