(function () {
  "use strict";

  var toastTimer = null;
  function toast(message) {
    var el = document.getElementById("toast");
    if (!el) return;
    el.textContent = message;
    el.classList.add("show");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      el.classList.remove("show");
    }, 2200);
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      try {
        document.execCommand("copy");
        resolve();
      } catch (err) {
        reject(err);
      } finally {
        document.body.removeChild(area);
      }
    });
  }

  function connectorUrl() {
    var el = document.getElementById("connector-url");
    return el ? el.textContent.trim() : "";
  }

  document.addEventListener("click", function (event) {
    var copyBtn = event.target.closest("[data-copy-url]");
    if (copyBtn) {
      event.preventDefault();
      copyText(connectorUrl()).then(
        function () { toast("MCP URL copied — paste it into Claude"); },
        function () { toast("Could not copy automatically — copy the URL box manually"); }
      );
      return;
    }
    var promptBtn = event.target.closest("[data-copy]");
    if (promptBtn) {
      var text = promptBtn.getAttribute("data-copy") || "";
      copyText(text).then(
        function () { toast("Prompt copied — paste it in Claude"); },
        function () { toast("Could not copy prompt"); }
      );
      return;
    }
    var toggle = event.target.closest(".nav-toggle");
    if (toggle) {
      var links = document.getElementById("nav-links");
      var open = links.classList.toggle("open");
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
      return;
    }
    if (event.target.closest(".nav-links a")) {
      var menu = document.getElementById("nav-links");
      if (menu) menu.classList.remove("open");
      var btn = document.querySelector(".nav-toggle");
      if (btn) btn.setAttribute("aria-expanded", "false");
    }
  });

  var params = new URLSearchParams(window.location.search);
  var notice = document.getElementById("auth-notice");
  if (notice) {
    var text = "";
    if (params.get("signin") === "required") {
      text = "Sign in with GitHub to open your dashboard — first login creates your account automatically.";
    } else if (params.get("logged_out") === "1") {
      text = "You have been logged out. See you again soon!";
    }
    if (text) {
      notice.textContent = text;
      notice.hidden = false;
    }
  }

  var yearEl = document.getElementById("year");
  if (yearEl) yearEl.textContent = String(new Date().getFullYear());
})();
