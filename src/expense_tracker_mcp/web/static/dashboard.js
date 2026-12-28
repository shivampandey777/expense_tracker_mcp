(function () {
  "use strict";

  var csrfMeta = document.querySelector('meta[name="csrf-token"]');
  var connMeta = document.querySelector('meta[name="connector-url"]');
  var csrfToken = csrfMeta ? csrfMeta.content : "";
  var connectorUrl = connMeta ? connMeta.content : "";

  var state = {
    month: null,
    months: 6,
    currency: null,
    data: null,
    slice: "expense",
    kind: "expense",
    loaded: false
  };
  var PALETTE = ["#0d9488", "#f97316", "#6366f1", "#f59e0b", "#ec4899", "#14b8a6", "#8b5cf6", "#ef4444", "#0ea5e9", "#84cc16"];

  function $(id) { return document.getElementById(id); }
  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }
  function titleCase(value) {
    return String(value || "").split(" ").map(function (part) {
      return part ? part.charAt(0).toUpperCase() + part.slice(1) : "";
    }).join(" ");
  }
  function localeFor(currency) { return currency === "INR" ? "en-IN" : "en-US"; }
  var fmtCache = {};
  function currencyFmt(currency, opts) {
    var key = currency + ":" + JSON.stringify(opts || {});
    if (!fmtCache[key]) {
      try {
        fmtCache[key] = new Intl.NumberFormat(localeFor(currency), Object.assign({ style: "currency", currency: currency }, opts || {}));
      } catch (err) {
        fmtCache[key] = null;
      }
    }
    return fmtCache[key];
  }
  function fmtMoney(value, currency) {
    var num = Number(value) || 0;
    var fmt = currencyFmt(currency);
    if (fmt) return fmt.format(num);
    return currency + " " + num.toFixed(2);
  }
  function fmtCompact(value, currency) {
    var num = Number(value) || 0;
    var fmt = currencyFmt(currency, { notation: "compact", maximumFractionDigits: 1 });
    if (fmt) return fmt.format(num);
    return String(Math.round(num));
  }
  function fmtDate(iso) {
    if (!iso) return "";
    var parts = String(iso).split("-");
    if (parts.length !== 3) return iso;
    var d = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
    try {
      return new Intl.DateTimeFormat("en-US", { day: "numeric", month: "short", year: "numeric" }).format(d);
    } catch (err) {
      return iso;
    }
  }

  var toastTimer = null;
  function toast(message) {
    var el = $("toast");
    if (!el) return;
    el.textContent = message;
    el.classList.add("show");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () { el.classList.remove("show"); }, 2600);
  }
  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
    return new Promise(function (resolve, reject) {
      var area = document.createElement("textarea");
      area.value = text; area.setAttribute("readonly", ""); area.style.position = "fixed"; area.style.opacity = "0";
      document.body.appendChild(area); area.select();
      try { document.execCommand("copy"); resolve(); } catch (err) { reject(err); } finally { document.body.removeChild(area); }
    });
  }
  function showError(message) {
    var banner = $("error-banner");
    if (!banner) return;
    if (message) { banner.textContent = message; banner.hidden = false; }
    else { banner.hidden = true; banner.textContent = ""; }
  }

  async function api(path, options) {
    var opts = options || {};
    var headers = Object.assign({ Accept: "application/json" }, opts.headers || {});
    var response = await fetch(path, Object.assign({ credentials: "same-origin" }, opts, { headers: headers }));
    if (response.status === 401) {
      window.location.href = "/?signin=required";
      throw new Error("Signed out");
    }
    var payload = null;
    try { payload = await response.json(); } catch (err) { payload = null; }
    if (!response.ok) {
      var message = (payload && (payload.error || payload.detail || payload.message)) || "Something went wrong. Please try again.";
      throw new Error(message);
    }
    return payload;
  }

  function setText(id, value) {
    var el = $(id);
    if (el) el.textContent = value;
  }

  function renderHeader(data) {
    var profile = data.profile;
    setText("hello-login", profile.login);
    setText("user-login", profile.login);
    setText("user-avatar", (profile.login || "?").slice(0, 1).toUpperCase());
    setText("month-subtitle", profile.month_label + " · Amounts in " + data.selected_currency + " · " + profile.timezone);
    setText("trend-months-label", String(data.months));
    var labels = document.querySelectorAll(".ccy-label");
    for (var i = 0; i < labels.length; i++) labels[i].textContent = data.selected_currency;
    var exportLink = $("export-link");
    if (exportLink) {
      exportLink.href = "/api/dashboard/export.csv?month=" + encodeURIComponent(data.month) + "&currency=" + encodeURIComponent(data.selected_currency);
    }
  }

  function fillSelect(select, items, selected) {
    if (!select) return;
    select.innerHTML = items.map(function (item) {
      return '<option value="' + escapeHtml(item.value) + '">' + escapeHtml(item.label) + "</option>";
    }).join("");
    if (selected) select.value = selected;
  }

  function renderSelectors(data) {
    fillSelect($("month-select"), data.month_options.map(function (option) {
      return { value: option.value, label: option.label };
    }), data.month);
    fillSelect($("currency-select"), data.currencies.map(function (code) {
      return { value: code, label: code };
    }), data.selected_currency);
  }

  function renderSummary(data) {
    var s = data.summary;
    var c = data.selected_currency;
    var incomeEl = $("stat-income");
    var expenseEl = $("stat-expenses");
    var netEl = $("stat-net");
    setText("stat-income", fmtMoney(s.income_value, c));
    setText("stat-expenses", fmtMoney(s.expenses_value, c));
    setText("stat-net", fmtMoney(s.net_value, c));
    if (netEl) netEl.classList.toggle("negative", s.net_value < 0);
    setText("stat-income-meta", s.income_count + (s.income_count === 1 ? " entry" : " entries") + " this month");
    setText("stat-expenses-meta", s.expense_count + (s.expense_count === 1 ? " entry" : " entries") + " this month");
    setText("stat-net-meta", s.net_value < 0 ? "Spending exceeded income" : "Income minus expenses");
    if (s.savings_rate === null || s.savings_rate === undefined) {
      setText("stat-rate", "—");
      setText("stat-rate-meta", "Add income to calculate");
    } else {
      setText("stat-rate", s.savings_rate.toFixed(1) + "%");
      setText("stat-rate-meta", "of income kept this month");
    }
    if (incomeEl) incomeEl.setAttribute("title", s.income + " " + c);
    if (expenseEl) expenseEl.setAttribute("title", s.expenses + " " + c);
  }

  function renderTrend(data) {
    var wrap = $("trend-chart");
    var empty = $("trend-empty");
    if (!wrap) return;
    var currency = data.selected_currency;
    var points = data.trends || [];
    var maxValue = 0;
    points.forEach(function (p) {
      maxValue = Math.max(maxValue, p.expenses_value, p.income_value);
    });
    if (!points.length || maxValue <= 0) {
      wrap.innerHTML = "";
      if (empty) empty.hidden = false;
      return;
    }
    if (empty) empty.hidden = true;
    var W = 680, H = 270, left = 58, right = 14, top = 18, bottom = 36;
    var plotW = W - left - right, plotH = H - top - bottom;
    var baseline = top + plotH;
    var ticks = 4;
    var parts = [];
    parts.push('<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Monthly income and expenses bar chart">');
    parts.push('<defs><linearGradient id="incomeGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#34d399"/><stop offset="1" stop-color="#059669"/></linearGradient><linearGradient id="expenseGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fdba74"/><stop offset="1" stop-color="#f97316"/></linearGradient></defs>');
    for (var t = 0; t <= ticks; t++) {
      var val = maxValue * t / ticks;
      var y = baseline - (plotH * t / ticks);
      parts.push('<line class="grid-line" x1="' + left + '" y1="' + y.toFixed(1) + '" x2="' + (W - right) + '" y2="' + y.toFixed(1) + '"/>');
      parts.push('<text class="axis-label" x="' + (left - 8) + '" y="' + (y + 4).toFixed(1) + '" text-anchor="end">' + escapeHtml(fmtCompact(val, currency)) + "</text>");
    }
    var band = plotW / points.length;
    var barW = Math.max(8, Math.min(22, band / 3.2));
    points.forEach(function (point, index) {
      var center = left + band * index + band / 2;
      var incH = maxValue > 0 ? plotH * point.income_value / maxValue : 0;
      var expH = maxValue > 0 ? plotH * point.expenses_value / maxValue : 0;
      var incX = center - barW - 2;
      var expX = center + 2;
      if (point.income_value > 0) {
        parts.push('<rect class="bar-income" x="' + incX.toFixed(1) + '" y="' + (baseline - incH).toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + Math.max(2, incH).toFixed(1) + '" rx="4"><title>' + escapeHtml(point.label + " income: " + fmtMoney(point.income_value, currency)) + "</title></rect>");
      }
      if (point.expenses_value > 0) {
        parts.push('<rect class="bar-expense" x="' + expX.toFixed(1) + '" y="' + (baseline - expH).toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + Math.max(2, expH).toFixed(1) + '" rx="4"><title>' + escapeHtml(point.label + " expenses: " + fmtMoney(point.expenses_value, currency)) + "</title></rect>");
      }
      parts.push('<text class="axis-label" x="' + center.toFixed(1) + '" y="' + (baseline + 21) + '" text-anchor="middle">' + escapeHtml(point.label) + "</text>");
    });
    parts.push('<line x1="' + left + '" y1="' + baseline + '" x2="' + (W - right) + '" y2="' + baseline + '" stroke="#cbd5e1" stroke-width="1"/>');
    parts.push("</svg>");
    wrap.innerHTML = parts.join("");
  }

  function renderDonut(data) {
    var chart = $("donut-chart");
    var legend = $("donut-legend");
    if (!chart || !legend) return;
    var isExpense = state.slice === "expense";
    var slices = (isExpense ? data.expense_categories : data.income_categories) || [];
    var total = isExpense ? data.summary.expenses_value : data.summary.income_value;
    var currency = data.selected_currency;
    setText("donut-center-label", isExpense ? "Spent" : "Earned");
    setText("donut-center-value", fmtMoney(total, currency));
    if (!slices.length) {
      chart.innerHTML = '<svg viewBox="0 0 158 158" aria-hidden="true"><circle cx="79" cy="79" r="56" fill="none" stroke="#eef2f7" stroke-width="18"/></svg>';
      legend.innerHTML = '<p class="empty-note">No ' + (isExpense ? "spending" : "income") + " recorded for this month yet.</p>";
      return;
    }
    var radius = 56, cx = 79, cy = 79, circ = 2 * Math.PI * radius, offset = 0;
    var parts = ['<svg viewBox="0 0 158 158" role="img" aria-label="Category breakdown">'];
    parts.push('<circle cx="' + cx + '" cy="' + cy + '" r="' + radius + '" fill="none" stroke="#eef2f7" stroke-width="18"/>');
    slices.forEach(function (slice, index) {
      var fraction = total > 0 ? slice.value / total : 0;
      var length = Math.max(0.5, circ * fraction);
      var color = PALETTE[index % PALETTE.length];
      parts.push('<circle cx="' + cx + '" cy="' + cy + '" r="' + radius + '" fill="none" stroke="' + color + '" stroke-width="18" stroke-dasharray="' + length.toFixed(2) + " " + (circ - length).toFixed(2) + '" stroke-dashoffset="' + (-offset).toFixed(2) + '" transform="rotate(-90 ' + cx + " " + cy + ')" ><title>' + escapeHtml(slice.label + ": " + fmtMoney(slice.value, currency)) + "</title></circle>");
      offset += length;
    });
    parts.push("</svg>");
    chart.innerHTML = parts.join("");
    legend.innerHTML = slices.map(function (slice, index) {
      var color = PALETTE[index % PALETTE.length];
      return '<div class="legend-row"><span class="swatch" style="background:' + color + '"></span><span class="name">' + escapeHtml(slice.label) + '</span><span class="pct">' + slice.share.toFixed(0) + '%</span><span class="amt">' + escapeHtml(fmtMoney(slice.value, currency)) + "</span></div>";
    }).join("");
  }

  function renderBudgets(data) {
    var list = $("budget-list");
    var hint = $("budget-hint");
    if (!list) return;
    var budgets = data.budgets || [];
    if (!budgets.length) {
      list.innerHTML = "";
      if (hint) hint.hidden = false;
      return;
    }
    if (hint) hint.hidden = true;
    list.innerHTML = budgets.map(function (b) {
      var pct = Math.max(0, Number(b.percent) || 0);
      var width = Math.min(100, pct);
      var cls = b.over_budget ? "over" : (pct >= 80 ? "warn" : "");
      var badge = b.over_budget ? '<span class="badge over">Over budget</span>' : (pct >= 80 ? '<span class="badge warn">Close to limit</span>' : '<span class="badge ok">On track</span>');
      var remainingText = b.over_budget ? "Over by " + escapeHtml(fmtMoney(Math.abs(b.remaining_value), b.currency)) : escapeHtml(fmtMoney(b.remaining_value, b.currency)) + " left";
      return '<div class="budget-row"><div class="budget-top"><span class="budget-name">' + escapeHtml(b.label) + " " + badge + '</span><span class="budget-nums"><b>' + escapeHtml(fmtMoney(b.spent_value, b.currency)) + "</b> / " + escapeHtml(fmtMoney(b.limit_value, b.currency)) + '</span></div><div class="budget-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + Math.min(100, Math.round(pct)) + '"><div class="budget-fill ' + cls + '" style="width:' + width.toFixed(1) + '%"></div></div><div class="budget-meta"><span>' + pct.toFixed(0) + "% used</span><span>" + remainingText + "</span></div></div>";
    }).join("");
  }

  function renderInsights(data) {
    var list = $("insights-list");
    if (!list) return;
    var items = [];
    var s = data.summary;
    var c = data.selected_currency;
    if (!data.has_data) {
      items.push({ text: "Add your first transaction to unlock personalised insights.", tone: "" });
    } else {
      if (s.income_value > 0 && s.savings_rate !== null) {
        if (s.net_value >= 0) {
          items.push({ text: "You kept " + s.savings_rate.toFixed(1) + "% of your income this month (" + fmtMoney(s.net_value, c) + " saved).", tone: s.savings_rate >= 20 ? "good" : "warn" });
        } else {
          items.push({ text: "Spending exceeded income by " + fmtMoney(Math.abs(s.net_value), c) + " this month.", tone: "bad" });
        }
      } else if (s.expenses_value > 0) {
        items.push({ text: "No income recorded this month yet — add income to see your savings rate.", tone: "warn" });
      }
      if (data.expense_categories && data.expense_categories.length) {
        var top = data.expense_categories[0];
        items.push({ text: top.label + " is your top spending category at " + fmtMoney(top.value, c) + " (" + top.share.toFixed(0) + "% of spending).", tone: "violet" });
      }
      var trends = data.trends || [];
      if (trends.length >= 2) {
        var cur = trends[trends.length - 1];
        var prev = trends[trends.length - 2];
        if (prev.expenses_value > 0) {
          var change = (cur.expenses_value - prev.expenses_value) / prev.expenses_value * 100;
          var direction = change >= 0 ? "up" : "down";
          items.push({ text: "Spending is " + direction + " " + Math.abs(change).toFixed(1) + "% compared with " + prev.label + ".", tone: change <= 0 ? "good" : "warn" });
        } else if (cur.expenses_value > 0) {
          items.push({ text: "Spending started in " + cur.label + " at " + fmtMoney(cur.expenses_value, c) + ".", tone: "violet" });
        }
      }
      var over = (data.budgets || []).filter(function (b) { return b.over_budget; });
      var near = (data.budgets || []).filter(function (b) { return !b.over_budget && b.percent >= 80; });
      if (over.length) {
        items.push({ text: "Over budget: " + over.map(function (b) { return b.label; }).join(", ") + ".", tone: "bad" });
      } else if (near.length) {
        items.push({ text: "Close to the limit: " + near.map(function (b) { return b.label; }).join(", ") + ".", tone: "warn" });
      } else if ((data.budgets || []).length) {
        items.push({ text: "All budgets are on track for this month.", tone: "good" });
      }
    }
    list.innerHTML = items.map(function (item) {
      return '<li><span class="insight-dot ' + item.tone + '"></span><span>' + escapeHtml(item.text) + "</span></li>";
    }).join("");
  }

  function renderRecent(data) {
    var list = $("recent-list");
    if (!list) return;
    var items = data.recent_transactions || [];
    if (!items.length) {
      list.innerHTML = '<p class="empty-note">No transactions in ' + escapeHtml(data.selected_currency) + " yet. Add one with Quick add or ask Claude.</p>";
      return;
    }
    list.innerHTML = items.map(function (item) {
      var isIncome = item.kind === "income";
      var title = item.category_label + (item.subcategory ? " · " + titleCase(item.subcategory) : "");
      var metaParts = [fmtDate(item.occurred_on)];
      if (item.note) metaParts.push(item.note);
      var amount = (isIncome ? "+" : "−") + fmtMoney(item.value, item.currency);
      return '<div class="tx-row"><div class="tx-icon ' + (isIncome ? "income" : "expense") + '">' + (isIncome ? "↓" : "↑") + '</div><div class="tx-main"><div class="tx-title">' + escapeHtml(title) + '</div><div class="tx-meta">' + escapeHtml(metaParts.join(" · ")) + '</div></div><div class="tx-amount ' + (isIncome ? "income" : "expense") + '">' + escapeHtml(amount) + "</div></div>";
    }).join("");
  }

  function fillQuickCategories() {
    if (!state.data) return;
    var categories = state.data.categories || { expense: [], income: [] };
    var options = state.kind === "income" ? (categories.income || []) : (categories.expense || []);
    var select = $("qa-category");
    select.innerHTML = options.map(function (option) {
      return '<option value="' + escapeHtml(option.category) + '">' + escapeHtml(titleCase(option.category)) + "</option>";
    }).join("");
    fillQuickSubcategories();
  }

  function fillQuickSubcategories() {
    if (!state.data) return;
    var wrap = $("qa-subcategory-wrap");
    var select = $("qa-subcategory");
    if (state.kind !== "expense") {
      if (wrap) wrap.hidden = true;
      select.innerHTML = "";
      return;
    }
    var categories = (state.data.categories && state.data.categories.expense) || [];
    var selected = $("qa-category").value;
    var found = categories.filter(function (c) { return c.category === selected; })[0];
    var subs = (found && found.subcategories) || [];
    if (!subs.length) {
      if (wrap) wrap.hidden = true;
      select.innerHTML = "";
      return;
    }
    if (wrap) wrap.hidden = false;
    select.innerHTML = '<option value="">Unspecified</option>' + subs.map(function (sub) {
      return '<option value="' + escapeHtml(sub) + '">' + escapeHtml(titleCase(sub)) + "</option>";
    }).join("");
  }

  function populateQuickForm(data) {
    fillSelect($("qa-currency"), data.currencies.map(function (code) {
      return { value: code, label: code };
    }), data.selected_currency);
    var dateInput = $("qa-date");
    if (dateInput && !dateInput.value) dateInput.value = data.profile.today;
    fillQuickCategories();
  }

  function renderAll(data) {
    renderSelectors(data);
    renderHeader(data);
    renderSummary(data);
    renderTrend(data);
    renderDonut(data);
    renderBudgets(data);
    renderInsights(data);
    renderRecent(data);
    populateQuickForm(data);
    var onboarding = $("empty-onboarding");
    if (onboarding) onboarding.hidden = Boolean(data.has_data);
  }

  async function loadOverview() {
    showError("");
    var params = new URLSearchParams();
    if (state.month) params.set("month", state.month);
    if (state.currency) params.set("currency", state.currency);
    params.set("months", String(state.months));
    try {
      var data = await api("/api/dashboard/overview?" + params.toString());
      state.data = data;
      state.month = data.month;
      state.currency = data.selected_currency;
      state.months = data.months;
      renderAll(data);
    } catch (err) {
      showError(err.message || "Could not load your dashboard.");
    }
  }

  function setKind(kind) {
    state.kind = kind;
    var buttons = document.querySelectorAll("#quick-add-form [data-kind]");
    for (var i = 0; i < buttons.length; i++) {
      var active = buttons[i].getAttribute("data-kind") === kind;
      buttons[i].classList.toggle("active", active);
      buttons[i].setAttribute("aria-selected", active ? "true" : "false");
    }
    fillQuickCategories();
  }

  function setSlice(slice) {
    state.slice = slice;
    var buttons = document.querySelectorAll("[data-slice]");
    for (var i = 0; i < buttons.length; i++) {
      var active = buttons[i].getAttribute("data-slice") === slice;
      buttons[i].classList.toggle("active", active);
      buttons[i].setAttribute("aria-selected", active ? "true" : "false");
    }
    if (state.data) renderDonut(state.data);
  }

  function initEvents() {
    $("month-select").addEventListener("change", function (event) {
      state.month = event.target.value;
      loadOverview();
    });
    $("currency-select").addEventListener("change", function (event) {
      state.currency = event.target.value;
      loadOverview();
    });
    var refresh = $("refresh-btn");
    if (refresh) refresh.addEventListener("click", function () { loadOverview(); });

    var sliceButtons = document.querySelectorAll("[data-slice]");
    for (var i = 0; i < sliceButtons.length; i++) {
      sliceButtons[i].addEventListener("click", function (event) {
        setSlice(event.currentTarget.getAttribute("data-slice"));
      });
    }
    var kindButtons = document.querySelectorAll("#quick-add-form [data-kind]");
    for (var k = 0; k < kindButtons.length; k++) {
      kindButtons[k].addEventListener("click", function (event) {
        setKind(event.currentTarget.getAttribute("data-kind"));
      });
    }
    var categorySelect = $("qa-category");
    if (categorySelect) categorySelect.addEventListener("change", fillQuickSubcategories);

    document.addEventListener("click", function (event) {
      var copyBtn = event.target.closest("[data-copy-url]");
      if (copyBtn) {
        event.preventDefault();
        copyText(connectorUrl).then(
          function () { toast("MCP URL copied — paste it into Claude"); },
          function () { toast("Could not copy automatically"); }
        );
      }
    });

    var form = $("quick-add-form");
    if (form) {
      form.addEventListener("submit", async function (event) {
        event.preventDefault();
        var errorEl = $("qa-error");
        var submit = $("qa-submit");
        if (errorEl) errorEl.hidden = true;
        var amount = $("qa-amount").value.trim();
        var currency = $("qa-currency").value;
        var category = $("qa-category").value;
        var subcategory = $("qa-subcategory").value;
        var occurredOn = $("qa-date").value;
        var note = $("qa-note").value.trim();
        var amountNum = Number(amount);
        if (!amount || !isFinite(amountNum) || amountNum <= 0) {
          if (errorEl) { errorEl.textContent = "Enter an amount greater than zero."; errorEl.hidden = false; }
          return;
        }
        if (!category) {
          if (errorEl) { errorEl.textContent = "Choose a category."; errorEl.hidden = false; }
          return;
        }
        var payload = {
          kind: state.kind,
          amount: amount,
          currency: currency,
          category: category,
          occurred_on: occurredOn || undefined,
          note: note || null
        };
        if (state.kind === "expense" && subcategory) payload.subcategory = subcategory;
        if (submit) { submit.disabled = true; submit.textContent = "Saving…"; }
        try {
          await api("/api/dashboard/transactions", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
            body: JSON.stringify(payload)
          });
          $("qa-amount").value = "";
          $("qa-note").value = "";
          toast((state.kind === "income" ? "Income" : "Expense") + " added successfully");
          await loadOverview();
        } catch (err) {
          if (errorEl) { errorEl.textContent = err.message || "Could not save transaction."; errorEl.hidden = false; }
        } finally {
          if (submit) { submit.disabled = false; submit.textContent = "Add transaction"; }
        }
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () { initEvents(); loadOverview(); });
  } else {
    initEvents();
    loadOverview();
  }
})();
