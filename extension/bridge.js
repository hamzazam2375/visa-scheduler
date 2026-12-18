// Runs in the extension's isolated world on usvisascheduling.com pages.
// Passes settings and start/stop to page_bot.js, and stores its log,
// status and notifications.

(() => {
  if (self.__visaBridgeLoaded) return;
  self.__visaBridgeLoaded = true;

  const TAG = "visa-bot";
  const MAX_LOG_LINES = 400;

  let myTabId = null;
  let ready = false;

  const toPage = (msg) =>
    document.dispatchEvent(new CustomEvent(TAG + ":to-page", { detail: JSON.stringify(msg) }));

  async function getState() {
    const s = await chrome.storage.local.get(["settings", "run"]);
    return { settings: { ...VB_DEFAULTS, ...(s.settings || {}) }, run: s.run || {} };
  }

  async function pushState(type) {
    const st = await getState();
    toPage({ type, ...st, isMine: myTabId !== null && st.run.tabId === myTabId });
  }

  async function patchRun(patch) {
    const { run = {} } = await chrome.storage.local.get("run");
    await chrome.storage.local.set({ run: { ...run, ...patch } });
  }

  // ------------------------------------------------------------- logging
  let logChain = Promise.resolve();
  function appendLog(level, text) {
    const line = `${new Date().toLocaleTimeString()}  ${level.toUpperCase().padEnd(5)} ${text}`;
    (level === "error" ? console.error : level === "warn" ? console.warn : console.log)("[Visa bot] " + text);
    logChain = logChain.then(async () => {
      const { log = [] } = await chrome.storage.local.get("log");
      log.push(line);
      if (log.length > MAX_LOG_LINES) log.splice(0, log.length - MAX_LOG_LINES);
      await chrome.storage.local.set({ log });
    }).catch(() => {});
  }

  function notify(title, message, urgent) {
    appendLog("info", `NOTIFY | ${title} | ${message}`);
    chrome.runtime.sendMessage({ type: "notify", title, message, urgent: !!urgent }).catch(() => {});
  }

  // ------------------------------------------------- messages from the page
  document.addEventListener(TAG + ":to-ext", async (e) => {
    let msg;
    try {
      msg = JSON.parse(e.detail);
    } catch (err) {
      return;
    }
    try {
      if (msg.type === "hello") {
        if (ready) await pushState("init");
      } else if (msg.type === "log") {
        appendLog(msg.level || "info", msg.text);
      } else if (msg.type === "status") {
        await chrome.storage.local.set({ status: msg.text });
      } else if (msg.type === "notify") {
        notify(msg.title, msg.message, msg.urgent);
      } else if (msg.type === "setRun") {
        await patchRun(msg.patch || {});
        toPage({ type: "ack", rpcId: msg.rpcId });
      }
    } catch (err) {
      // Extension was reloaded/removed while this page stayed open.
      console.warn("[Visa bot] extension not reachable - reload the page.", err);
    }
  });

  // Popup asks "is the bot loaded in this tab?"
  chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
    if (msg && msg.type === "ping") sendResponse({ ok: true, url: location.href });
  });

  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === "local" && ready && (changes.run || changes.settings)) pushState("update").catch(() => {});
  });

  // ------------------------------------------------------------- startup
  (async () => {
    const who = await chrome.runtime.sendMessage({ type: "whoami" });
    myTabId = who && who.tabId != null ? who.tabId : null;

    // Did the previous page in this tab just click Submit?
    const { run } = await getState();
    if (run.running && run.submitting && run.tabId === myTabId) {
      const what = run.submitWhat || "the selected slot";
      if (!vbIsScheduleUrl(location.href)) {
        notify("APPOINTMENT BOOKED!", `${what} - the page moved to ${location.pathname} after Submit. Check the browser.`, true);
      } else {
        notify("Check the browser!", `Submit was clicked for ${what} but the schedule page reloaded - result unclear.`, true);
      }
      await patchRun({ running: false, submitting: false });
      await chrome.storage.local.set({ status: "Stopped after Submit" });
    }

    ready = true;
    await pushState("init");
  })().catch((err) => console.warn("[Visa bot] bridge start failed", err));
})();
