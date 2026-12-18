// Visa slot bot - runs INSIDE the schedule page (the page's own "MAIN" world),
// so it can use the site's jQuery datepicker and handlers, exactly like the
// Python bot did through Playwright. Port of bot.py + site_actions.py.
//
// It talks to the extension (settings, start/stop, logs, notifications)
// through bridge.js using DOM events.

(() => {
  "use strict";
  if (window.__visaSlotBotLoaded) return;
  window.__visaSlotBotLoaded = true;

  const TAG = "visa-bot";

  // ------------------------------------------------------------ selectors
  const SEL_LOCATION = "#post_select";
  const SEL_DATE_MESSAGE = "#datepicker-message"; // "Loading..." / "Select Date"
  const SEL_CALENDAR = "#datepicker .ui-datepicker-calendar";
  const SEL_GREEN_DAY = "#datepicker td.greenday"; // available dates
  const SEL_MONTH_TITLE = "#datepicker .ui-datepicker-title";
  const SEL_TIME_ROWS = "#time_select tbody tr";
  const SEL_TIME_RADIO = "#time_select input[name='schedule-entries']";
  const SEL_SUBMIT = "#submitbtn";
  const SEL_ERROR_ROW = "#error_row";

  const MAX_ERRORS_IN_A_ROW = 5;
  const REFUSAL_BACKOFF_MIN = 15 * 60; // seconds
  const REFUSAL_BACKOFF_MAX = 20 * 60;
  const MAX_REFUSALS_IN_A_ROW = 2;

  function isScheduleUrl(url) {
    try {
      const u = new URL(url);
      return u.hostname.toLowerCase().includes("usvisascheduling.com") &&
        u.pathname.toLowerCase().replace(/\/+$/, "").endsWith("/schedule");
    } catch (e) {
      return false;
    }
  }

  // ------------------------------------------------- talking to the extension
  let settings = null; // filled by bridge.js
  let run = {};
  let isMine = false; // this tab is the one the bot was started in
  let loopRunning = false;

  const pending = new Map();
  let rpcSeq = 0;

  function send(type, data = {}) {
    document.dispatchEvent(new CustomEvent(TAG + ":to-ext", { detail: JSON.stringify({ type, ...data }) }));
  }

  function rpc(type, data = {}) {
    const id = ++rpcSeq;
    return new Promise((resolve) => {
      pending.set(id, resolve);
      send(type, { ...data, rpcId: id });
      setTimeout(() => {
        if (pending.has(id)) {
          pending.delete(id);
          resolve(null);
        }
      }, 5000);
    });
  }

  document.addEventListener(TAG + ":to-page", (e) => {
    let msg;
    try {
      msg = JSON.parse(e.detail);
    } catch (err) {
      return;
    }
    if (msg.type === "init" || msg.type === "update") {
      settings = msg.settings;
      run = msg.run || {};
      isMine = !!msg.isMine;
      maybeStart();
    } else if (msg.type === "ack" && pending.has(msg.rpcId)) {
      pending.get(msg.rpcId)(true);
      pending.delete(msg.rpcId);
    }
  });

  const log = (level, text) => send("log", { level, text });
  const status = (text) => send("status", { text });
  const setRun = (patch) => rpc("setRun", { patch });

  function notify(title, message, urgent = false) {
    send("notify", { title, message, urgent });
    if (urgent) beep();
  }

  function beep() {
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      for (let i = 0; i < 8; i++) {
        const o = ctx.createOscillator();
        const g = ctx.createGain();
        o.frequency.value = i % 2 ? 660 : 880;
        o.connect(g);
        g.connect(ctx.destination);
        const t = ctx.currentTime + i * 0.4;
        g.gain.setValueAtTime(0.3, t);
        o.start(t);
        o.stop(t + 0.3);
      }
    } catch (e) {
      /* no sound - notification still shows */
    }
  }

  // ------------------------------------------------------- website popups
  // A native alert() freezes the page (and this script) until someone clicks
  // OK. While the bot runs, record the message and "accept" it instead -
  // same as the Python bot did. When the bot is not running, alerts are normal.
  const dialogs = [];
  const nativeAlert = window.alert;
  const nativeConfirm = window.confirm;
  window.alert = function (msg) {
    if (!loopRunning) return nativeAlert.apply(this, arguments);
    const m = String(msg ?? "");
    log("warn", "Website popup: " + m);
    dialogs.push(m);
  };
  window.confirm = function (msg) {
    if (!loopRunning) return nativeConfirm.apply(this, arguments);
    const m = String(msg ?? "");
    log("warn", "Website popup: " + m);
    dialogs.push(m);
    return true;
  };

  // Count finished XHR/fetch requests (to know when the dates were reloaded).
  let requestsDone = 0;
  try {
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) {
        if (e.initiatorType === "xmlhttprequest" || e.initiatorType === "fetch") requestsDone++;
      }
    }).observe({ type: "resource" });
  } catch (e) {
    /* older browser */
  }

  // Show the server's actual answer to every XHR/fetch request the page makes.
  // Full body goes to the DevTools console; a shortened copy goes to the
  // extension log while the bot is running.
  const RESPONSE_LOG_CHARS = 500;

  function logResponse(kind, method, url, statusCode, body) {
    const text = String(body ?? "").replace(/\s+/g, " ").trim();
    const head = `${kind} ${statusCode} ${String(method || "GET").toUpperCase()} ${url}`;
    console.debug("[Visa bot] response " + head, body);
    if (loopRunning) {
      const short = text.length > RESPONSE_LOG_CHARS ? text.slice(0, RESPONSE_LOG_CHARS) + "..." : text;
      log(statusCode >= 400 || statusCode === 0 ? "warn" : "info", `Server response: ${head} -> ${short || "(empty)"}`);
    }
  }

  function xhrBody(xhr) {
    try {
      if (xhr.responseType === "" || xhr.responseType === "text") return xhr.responseText;
      if (xhr.responseType === "json") return JSON.stringify(xhr.response);
      if (xhr.responseType === "document") return xhr.response ? xhr.response.documentElement.outerHTML : "";
      return `(${xhr.responseType} body)`;
    } catch (e) {
      return `(could not read body: ${e.name})`;
    }
  }

  try {
    const XHR = XMLHttpRequest.prototype;
    const nativeOpen = XHR.open;
    const nativeSend = XHR.send;
    XHR.open = function (method, url) {
      this.__vbMethod = method;
      this.__vbUrl = String(url);
      return nativeOpen.apply(this, arguments);
    };
    XHR.send = function () {
      this.addEventListener("loadend", () => {
        logResponse("XHR", this.__vbMethod, this.responseURL || this.__vbUrl, this.status, xhrBody(this));
      });
      return nativeSend.apply(this, arguments);
    };
  } catch (e) {
    /* leave XHR alone */
  }

  try {
    const nativeFetch = window.fetch;
    window.fetch = function (input, init) {
      const method = (init && init.method) || (input && input.method) || "GET";
      const url = typeof input === "string" ? input : (input && input.url) || String(input);
      const p = nativeFetch.apply(this, arguments);
      p.then((res) => {
        res.clone().text()
          .then((body) => logResponse("fetch", method, res.url || url, res.status, body))
          .catch(() => logResponse("fetch", method, res.url || url, res.status, "(could not read body)"));
      }, (err) => logResponse("fetch", method, url, 0, "network error: " + (err && err.message)));
      return p;
    };
  } catch (e) {
    /* leave fetch alone */
  }

  // ------------------------------------------------------------- helpers
  class Stopped extends Error {}
  class SiteRefused extends Error {}

  const $q = (sel) => document.querySelector(sel);
  const delay = (ms) => new Promise((r) => setTimeout(r, ms));
  const rand = (a, b) => a + Math.random() * (b - a);
  const S = () => settings;
  const pad = (n) => String(n).padStart(2, "0");
  const fmtDate = (d) => `${d.y}-${pad(d.m)}-${pad(d.d)}`;
  const dateKey = (d) => d.y * 10000 + d.m * 100 + d.d;
  const shouldRun = () => !!(run.running && isMine);

  async function waitFor(fn, timeoutMs, stepMs = 100) {
    const end = Date.now() + timeoutMs;
    while (Date.now() < end) {
      const v = fn();
      if (v) return v;
      await delay(stepMs);
    }
    return fn() || null;
  }

  function checkStop() {
    if (!shouldRun()) throw new Stopped();
  }

  // Sleep in small chunks. false if the time limit is reached. Throws Stopped on Stop.
  async function sleep(seconds) {
    const end = Math.min(Date.now() + seconds * 1000, run.deadline);
    while (Date.now() < end) {
      checkStop();
      await delay(Math.min(500, Math.max(0, end - Date.now())));
    }
    checkStop();
    return Date.now() < run.deadline;
  }

  function triggerChange(el) {
    if (window.jQuery) window.jQuery(el).trigger("change");
    else el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // ============================================================ page state
  function detectProblem() {
    let title, text, hasSelect, optionCount, challenge;
    try {
      title = document.title || "";
      text = (document.body ? document.body.innerText : "").slice(0, 4000);
      hasSelect = !!$q(SEL_LOCATION);
      optionCount = document.querySelectorAll(SEL_LOCATION + " option").length;
      challenge = !!document.querySelector(
        'iframe[src*="challenges.cloudflare.com"], #challenge-form, #cf-challenge-running');
    } catch (e) {
      return `Could not read the page (${e.name}).`;
    }
    if (text.includes("Error 1015") || text.includes("being rate limited"))
      return "Rate limited by the website (Error 1015). Wait ~1 hour, then reload the schedule page yourself.";
    if (challenge || title.includes("Just a moment") || text.includes("Verify you are human"))
      return "Cloudflare check / CAPTCHA is showing. Please solve it yourself.";
    if (!isScheduleUrl(location.href))
      return `Not on the schedule page anymore (${location.href}). Maybe logged out.`;
    if (!hasSelect) return "Schedule form not found (logged out, error page, or the page changed).";
    if (optionCount < 2) return "Location list is empty or still loading.";
    return null;
  }

  function viewLimitStatus() {
    const text = (document.body ? document.body.innerText : "").toLowerCase();
    if (!text.includes("maximum number of times")) return null;
    return text.includes("approaching") ? "approaching" : "reached";
  }

  // ======================================================= refresh dates
  function locationIndexes() {
    const options = [...$q(SEL_LOCATION).options].map((o) => o.text.trim().toUpperCase());
    const wanted = String(S().location).trim().toUpperCase();
    const target = options.indexOf(wanted);
    if (target < 0) throw new Error(`Location '${wanted}' not found in dropdown: ${JSON.stringify(options)}`);
    const blank = options.indexOf("");
    return { wanted, target, blank: blank >= 0 ? blank : 0 };
  }

  // Reload the calendar without touching the dropdown: fire its 'change' event
  // so the site's own code fetches fresh dates. Falls back to blank -> location.
  async function refreshDates() {
    const { target } = locationIndexes();
    if ($q(SEL_LOCATION).selectedIndex === target) {
      try {
        await refreshViaChangeEvent();
        return;
      } catch (e) {
        if (e instanceof SiteRefused || e instanceof Stopped) throw e;
        log("warn", `Change-event refresh did not work (${e.message}) - using the dropdown instead.`);
      }
    }
    await refreshViaDropdown();
  }

  async function refreshViaChangeEvent() {
    const before = requestsDone;
    triggerChange($q(SEL_LOCATION));
    const ok = await waitFor(() => dialogs.length > 0 || requestsDone > before, S().calendar_timeout * 1000);
    if (dialogs.length) throw new SiteRefused(dialogs[dialogs.length - 1]);
    if (!ok) throw new Error("no dates request finished after the change event");
    await waitForCalendar();
    log("info", "Dates reloaded (change event).");
  }

  async function refreshViaDropdown() {
    const sel = $q(SEL_LOCATION);
    const { wanted, target, blank } = locationIndexes();
    if (sel.selectedIndex !== blank) {
      log("info", "Selecting blank...");
      sel.selectedIndex = blank;
      triggerChange(sel);
    }
    await delay(rand(300, 600));
    log("info", `Selecting ${wanted}...`);
    sel.selectedIndex = target;
    triggerChange(sel);
    await waitForCalendar();
    log("info", "Dates loaded.");
  }

  async function waitForCalendar() {
    await delay(150); // give the site a moment to show "Loading..."
    const end = Date.now() + S().calendar_timeout * 1000;
    while (Date.now() < end) {
      if (dialogs.length) throw new SiteRefused(dialogs[dialogs.length - 1]);
      const cal = $q(SEL_CALENDAR);
      const msg = $q(SEL_DATE_MESSAGE);
      if (cal && (!msg || msg.textContent.trim() !== "Loading...")) return;
      await delay(100);
    }
    throw new Error(`Calendar did not load within ${S().calendar_timeout} s`);
  }

  // ======================================================= calendar steps
  function monthWindow() {
    const n = Math.max(1, parseInt(S().months_to_check, 10) || 4);
    const now = new Date();
    let y = now.getFullYear();
    let m = now.getMonth() + 1;
    const out = [];
    for (let i = 0; i < n; i++) {
      out.push([y, m]);
      if (m === 12) { y++; m = 1; } else m++;
    }
    return out;
  }

  // Free dates in `months`, WITHOUT drawing them: asks the datepicker's own
  // beforeShowDay() (the function that colours a day green) about every day.
  function availableDates(months) {
    const $ = window.jQuery;
    const el = $q("#datepicker");
    if (!$ || !el || !$.data(el, "datepicker")) throw new Error("Calendar is not ready (no datepicker on the page)");
    const isOpen = $(el).datepicker("option", "beforeShowDay");
    if (typeof isOpen !== "function") throw new Error("Calendar is not ready (no beforeShowDay)");
    const out = [];
    for (const [y, m] of months) {
      const days = new Date(y, m, 0).getDate();
      for (let d = 1; d <= days; d++) {
        const r = isOpen.call(el, new Date(y, m - 1, d));
        if (r && r[0]) out.push({ y, m, d });
      }
    }
    return out.sort((a, b) => dateKey(a) - dateKey(b));
  }

  function pickDate(dates) {
    const first = new Date();
    first.setDate(first.getDate() + Number(S().min_days_ahead));
    const firstKey = dateKey({ y: first.getFullYear(), m: first.getMonth() + 1, d: first.getDate() });
    return dates.find((d) => dateKey(d) >= firstKey) || null;
  }

  function shownMonths() {
    const names = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
    const out = [];
    for (const e of document.querySelectorAll(SEL_MONTH_TITLE)) {
      const ms = e.querySelector("select.ui-datepicker-month");
      const ys = e.querySelector("select.ui-datepicker-year");
      const month = ms ? ms.options[ms.selectedIndex].text : (e.querySelector(".ui-datepicker-month") || {}).textContent;
      const year = ys ? ys.options[ys.selectedIndex].text : (e.querySelector(".ui-datepicker-year") || {}).textContent;
      const t = month && year ? month.trim() + " " + year.trim() : e.innerText;
      const mt = /([A-Za-z]+)\s+(\d{4})/.exec(t);
      if (!mt) continue;
      const idx = names.indexOf(mt[1].slice(0, 3).toLowerCase());
      if (idx >= 0) out.push([parseInt(mt[2], 10), idx + 1]);
    }
    return out;
  }

  // Draw the calendar on one month so its date can be clicked. No request to the server.
  function showMonth(y, m) {
    const $ = window.jQuery;
    const el = $q("#datepicker");
    if (!$ || !el || !$.datepicker) throw new Error("no jQuery UI datepicker");
    const inst = $.data(el, "datepicker");
    if (!inst) throw new Error("datepicker not initialised");
    $(el).datepicker("option", { numberOfMonths: 2, showCurrentAtPos: 0 });
    inst.drawYear = y; // set AFTER 'option': it resets the month
    inst.drawMonth = m - 1;
    $(el).datepicker("refresh");
    const shown = shownMonths();
    if (!shown.length || shown[0][0] !== y || shown[0][1] !== m)
      throw new Error(`Calendar shows ${JSON.stringify(shown)} instead of ${pad(m)}/${y}`);
  }

  async function clickDate(d) {
    const sel = `${SEL_GREEN_DAY}[data-year='${d.y}'][data-month='${d.m - 1}'] a[data-date='${d.d}']`;
    const a = await waitFor(() => {
      const el = $q(sel);
      return el && el.offsetParent !== null ? el : null;
    }, 10000);
    if (!a) throw new Error(`Date ${fmtDate(d)} is not visible on the page`);
    a.scrollIntoView({ block: "center", inline: "nearest" });
    const r = a.getBoundingClientRect();
    const opts = {
      bubbles: true, cancelable: true, view: window, button: 0,
      clientX: r.left + r.width * rand(0.35, 0.65),
      clientY: r.top + r.height * rand(0.35, 0.65),
    };
    a.dispatchEvent(new MouseEvent("mousedown", opts));
    a.dispatchEvent(new MouseEvent("mouseup", opts));
    a.dispatchEvent(new MouseEvent("click", opts));
  }

  // ========================================================== time steps
  async function waitForTimes(d) {
    const wanted = `${pad(d.m)}/${pad(d.d)}/${d.y}`;
    const ok = await waitFor(() => [...document.querySelectorAll(SEL_TIME_RADIO)]
      .some((r) => ((r.closest("tr") || {}).innerText || "").includes(wanted)), S().times_timeout * 1000);
    if (!ok) throw new Error(`Times for ${wanted} did not load within ${S().times_timeout} s`);
  }

  // [radio id, 'HH:MM'] of the earliest time that has seats.
  function earliestTime() {
    const rows = [...document.querySelectorAll(SEL_TIME_ROWS)].map((tr) => {
      const r = tr.querySelector("input[name='schedule-entries']");
      const tds = tr.querySelectorAll("td");
      return { id: r ? r.id : null, time: tds[1] ? tds[1].innerText.trim() : "", slots: r ? Number(r.dataset.slots || 0) : 0 };
    }).filter((r) => r.id && r.slots > 0);
    if (!rows.length) return null;
    const key = (row) => {
      const mt = /(\d{1,2}):(\d{2})/.exec(row.time);
      return mt ? parseInt(mt[1], 10) * 60 + parseInt(mt[2], 10) : 99 * 60;
    };
    rows.sort((a, b) => key(a) - key(b));
    return [rows[0].id, rows[0].time];
  }

  // Select the time with the site's own handler onSelectScheduleEntry(this).
  async function selectTime(radioId) {
    const r = [...document.querySelectorAll(SEL_TIME_RADIO)].find((x) => x.id === radioId);
    if (!r) throw new Error(`Time radio ${radioId} disappeared before it could be selected`);
    r.checked = true;
    let how;
    if (typeof onSelectScheduleEntry === "function") { // eslint-disable-line no-undef
      onSelectScheduleEntry(r); // eslint-disable-line no-undef
      how = "handler";
    } else {
      r.click();
      how = "click";
    }
    log("info", `Time selected directly (${how}).`);
    const ok = await waitFor(() => {
      const b = $q(SEL_SUBMIT);
      return b && !b.disabled;
    }, 5000);
    if (!ok) throw new Error("Submit button did not become enabled");
  }

  // ========================================================= submit step
  async function submitAndWait(what) {
    const startUrl = location.href.split("#")[0];
    const dialogsBefore = dialogs.length;

    // Saved BEFORE submitting: if the page redirects (this script then ends),
    // bridge.js sees it on the next page and reports the booking.
    await setRun({ submitting: true, submitWhat: what });

    let how;
    try {
      if (typeof onClickSubmit === "function") { // eslint-disable-line no-undef
        onClickSubmit(); // eslint-disable-line no-undef
        how = "handler";
      } else {
        const b = $q(SEL_SUBMIT);
        if (!b) {
          await setRun({ submitting: false });
          return "failed: Submit button not found";
        }
        b.click();
        how = "click";
      }
    } catch (e) {
      how = `handler (threw ${e.name})`;
    }
    log("info", `Submit sent directly (${how}), waiting for redirect...`);

    const end = Date.now() + S().redirect_timeout * 1000;
    let outcome = "unclear: no redirect within timeout";
    while (Date.now() < end) {
      if (location.href.split("#")[0] !== startUrl) return "redirected";
      if (dialogs.length > dialogsBefore) { outcome = "failed: " + dialogs[dialogs.length - 1]; break; }
      const e = $q(SEL_ERROR_ROW);
      const err = e && e.offsetParent !== null ? e.innerText.trim() : "";
      if (err && (err.toLowerCase().includes("error") || err.includes("PSE0"))) { outcome = "failed: " + err.slice(0, 300); break; }
      const body = document.body ? document.body.innerText.slice(0, 2000) : "";
      if (body.includes("Error 1015") || body.includes("being rate limited")) { outcome = "failed: rate limited (Error 1015)"; break; }
      await delay(500);
    }
    await setRun({ submitting: false });
    return outcome;
  }

  // ======================================================= one full check
  let lastWindow = [];

  async function checkOnce() {
    dialogs.length = 0;

    let chosen, dates;
    try {
      await refreshDates();
      lastWindow = monthWindow();
      dates = availableDates(lastWindow);
      chosen = pickDate(dates);
    } catch (e) {
      if (e instanceof SiteRefused) return { status: "site_refused", detail: e.message };
      throw e;
    }
    if (dialogs.length) return { status: "site_refused", detail: dialogs[dialogs.length - 1] };

    if (!chosen) {
      const shown = lastWindow.map(([y, m]) => `${pad(m)}/${y}`).join(" + ");
      const early = dates.length ? ` (only too-early dates: ${dates.map(fmtDate).join(", ")})` : "";
      return { status: "no_slots", detail: `No free date in ${shown}${early}` };
    }

    if (!shouldRun()) return { status: "stopped" };
    log("info", `Date found: ${fmtDate(chosen)} -> opening its month and clicking it`);
    showMonth(chosen.y, chosen.m);
    await clickDate(chosen);
    await waitForTimes(chosen);

    const best = earliestTime();
    if (!best) return { status: "error", detail: `Date ${fmtDate(chosen)} had no times with free seats` };
    const [radioId, slotTime] = best;
    log("info", `Earliest time: ${slotTime} -> selecting it`);
    await selectTime(radioId);

    const what = `${fmtDate(chosen)} at ${slotTime}`;
    if (S().dry_run) return { status: "dry_run", detail: what };

    if (!shouldRun()) return { status: "stopped" }; // never submit after Stop was pressed
    const outcome = await submitAndWait(what);
    if (outcome === "redirected") return { status: "booked", detail: what };
    if (outcome.startsWith("failed")) return { status: "submit_failed", detail: `${what}: ${outcome}` };
    return { status: "submit_unclear", detail: `${what}: ${outcome}` };
  }

  // ===================================================== pause / main loop
  async function waitForUser(reason) {
    notify("Visa bot paused", reason + " The bot will continue by itself once the schedule page is back.");
    log("warn", "PAUSED: " + reason);
    status("Paused: " + reason);
    while (Date.now() < run.deadline) {
      if (!(await sleep(S().pause_check_interval))) break;
      if (detectProblem() === null) {
        log("info", "Schedule page is back - resuming.");
        await sleep(rand(5, 15));
        return true;
      }
    }
    return false;
  }

  async function mainLoop() {
    const cfg = S();
    log("info", "=".repeat(40));
    log("info",
      `Starting | location=${cfg.location} | months=${cfg.months_to_check} (from day +${cfg.min_days_ahead}) | ` +
      `interval=${cfg.check_interval_min}-${cfg.check_interval_max}s | until ${new Date(run.deadline).toLocaleTimeString()} | dry_run=${cfg.dry_run}`);

    let errors = 0;
    let refusals = 0;
    let checkNo = 0;
    let warnedViewLimit = false;

    try {
      // The page may still be filling the location list - give it a moment
      // before treating anything as a problem.
      const settle = Date.now() + 20000;
      while (detectProblem() !== null && Date.now() < settle) await sleep(1);

      while (Date.now() < run.deadline) {
        checkStop();

        const limit = viewLimitStatus();
        if (limit === "reached") {
          notify("Visa bot stopped", "The site says the page-view limit is reached. Stop for today and try again tomorrow.", true);
          log("error", "Page-view limit reached - stopping.");
          return;
        }
        if (limit === "approaching" && !warnedViewLimit) {
          warnedViewLimit = true;
          log("warn", "Site warns: approaching the page-view limit. Do NOT reload or reopen the page.");
          notify("Visa bot warning", "Site says you are approaching the page-view limit. Don't reload or reopen the schedule page.");
        }

        const problem = detectProblem();
        if (problem) {
          if (!(await waitForUser(problem))) break;
          continue;
        }

        checkNo++;
        log("info", `--- Check #${checkNo} ---`);
        status(`Running - check #${checkNo}`);
        let result;
        try {
          result = await checkOnce();
        } catch (e) {
          if (e instanceof Stopped) throw e;
          errors++;
          log("error", `Check failed (${errors} in a row): ${e.message}`);
          if (errors >= MAX_ERRORS_IN_A_ROW) {
            notify("Visa bot stopped", `${errors} errors in a row. Open the extension popup to see the log.`, true);
            return;
          }
        }

        if (result) {
          if (result.status === "stopped") throw new Stopped();
          if (result.status !== "error") errors = 0;
          log("info", `Result: ${result.status} | ${result.detail || ""}`);

          if (result.status === "booked") {
            notify("APPOINTMENT BOOKED!", result.detail + " - survey page opened.", true);
            return;
          }
          if (result.status === "dry_run") {
            notify("Slot found (dry run)", result.detail + " - Submit was NOT clicked.", true);
            return;
          }
          if (result.status === "submit_unclear") {
            notify("Check the browser!", "Submit was clicked but the result is unclear: " + result.detail, true);
            return;
          }
          if (result.status === "submit_failed") notify("Booking failed", result.detail + " - continuing to look.");
          if (result.status === "error") errors++;

          if (result.status === "site_refused") {
            refusals++;
            if (refusals >= MAX_REFUSALS_IN_A_ROW) {
              notify("Visa bot stopped", `The site refused to load dates ${refusals} times in a row (it is throttling you). Stop for a few hours.`, true);
              log("error", `Site refused ${refusals} times in a row - stopping.`);
              return;
            }
            const backoff = rand(REFUSAL_BACKOFF_MIN, REFUSAL_BACKOFF_MAX);
            notify("Visa bot backing off", `Site refused to load dates. Waiting ${Math.floor(backoff / 60)} min.`);
            log("warn", `Site refused to load dates - backing off for ${Math.floor(backoff / 60)} min.`);
            status(`Backing off until ${new Date(Date.now() + backoff * 1000).toLocaleTimeString()}`);
            if (!(await sleep(backoff))) break;
            continue;
          }
          refusals = 0;
        }

        const lo = Number(S().check_interval_min);
        const hi = Math.max(lo, Number(S().check_interval_max));
        const wait = rand(lo, hi);
        const at = new Date(Date.now() + wait * 1000).toLocaleTimeString();
        log("info", `Next check in ${Math.round(wait)} s (at ${at})`);
        status(`Running - ${checkNo} checks done, next at ${at}`);
        if (!(await sleep(wait))) break;
      }
      log("info", `Time limit reached after ${checkNo} checks. No appointment booked.`);
      notify("Visa bot finished", `Time limit reached after ${checkNo} checks. No slot booked.`);
    } catch (e) {
      if (e instanceof Stopped) {
        log("info", "Bot stopped by you.");
        return "stopped";
      }
      log("error", "Unexpected error: " + (e && e.stack ? e.stack : e));
    }
  }

  function maybeStart() {
    if (!settings || loopRunning || !isScheduleUrl(location.href)) return;
    if (!shouldRun()) return;
    if (document.readyState !== "complete") {
      window.addEventListener("load", maybeStart, { once: true });
      return;
    }
    if (Date.now() >= run.deadline) {
      setRun({ running: false });
      return;
    }
    loopRunning = true;
    mainLoop().finally(async () => {
      loopRunning = false;
      status("Stopped");
      if (isMine) await setRun({ running: false });
    });
  }

  // Ask bridge.js for settings (it also sends them on its own when ready).
  send("hello");
})();
