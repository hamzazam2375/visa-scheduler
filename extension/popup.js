const FIELDS = ["location", "months_to_check", "check_interval_min", "check_interval_max", "min_days_ahead", "run_hours", "dry_run"];
const $ = (id) => document.getElementById(id);

async function loadSettings() {
  const { settings } = await chrome.storage.local.get("settings");
  const s = { ...VB_DEFAULTS, ...(settings || {}) };
  for (const f of FIELDS) {
    if (f === "dry_run") $(f).checked = !!s[f];
    else $(f).value = s[f];
  }
  $("live").style.display = s.dry_run ? "none" : "block";
}

async function saveSettings() {
  const { settings } = await chrome.storage.local.get("settings");
  const s = { ...VB_DEFAULTS, ...(settings || {}) };
  for (const f of FIELDS) {
    if (f === "dry_run") s[f] = $(f).checked;
    else if (f === "location") s[f] = $(f).value.trim().toUpperCase() || VB_DEFAULTS.location;
    else {
      const n = parseFloat($(f).value);
      s[f] = Number.isFinite(n) ? n : VB_DEFAULTS[f];
    }
  }
  if (s.check_interval_max < s.check_interval_min) s.check_interval_max = s.check_interval_min;
  await chrome.storage.local.set({ settings: s });
  $("live").style.display = s.dry_run ? "none" : "block";
}

async function render() {
  const { run = {}, status = "", log = [] } = await chrome.storage.local.get(["run", "status", "log"]);
  let text;
  if (run.running) {
    const until = new Date(run.deadline).toLocaleTimeString();
    text = `RUNNING (tab ${run.tabId}, until ${until}) - ${status || "starting..."}`;
  } else {
    text = "Not running" + (status ? ` - last: ${status}` : "");
  }
  $("status").textContent = text;
  $("start").disabled = !!run.running;
  $("stop").disabled = !run.running;

  const box = $("log");
  const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 5;
  box.value = log.join("\n");
  if (atBottom) box.scrollTop = box.scrollHeight;
}

// Make sure the bot is loaded in the tab (it may have been opened before
// the extension was installed).
async function ensureInjected(tabId) {
  try {
    const r = await chrome.tabs.sendMessage(tabId, { type: "ping" });
    if (r && r.ok) return;
  } catch (e) {
    /* not loaded yet */
  }
  await chrome.scripting.executeScript({ target: { tabId }, files: ["page_bot.js"], world: "MAIN" });
  await chrome.scripting.executeScript({ target: { tabId }, files: ["shared.js", "bridge.js"] });
}

async function start() {
  $("msg").textContent = "";
  await saveSettings();
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !vbIsScheduleUrl(tab.url || "")) {
    $("msg").textContent = "Open the usvisascheduling.com schedule page in this tab (logged in), then press Start.";
    return;
  }
  try {
    await ensureInjected(tab.id);
  } catch (e) {
    $("msg").textContent = "Could not load the bot into this tab: " + e.message + ". Reload the page and try again.";
    return;
  }
  const { settings } = await chrome.storage.local.get("settings");
  const hours = Number(settings.run_hours) || VB_DEFAULTS.run_hours;
  await chrome.storage.local.set({
    run: { running: true, tabId: tab.id, deadline: Date.now() + hours * 3600 * 1000, submitting: false, startedAt: Date.now() },
    status: "starting...",
  });
}

async function stop() {
  const { run = {} } = await chrome.storage.local.get("run");
  await chrome.storage.local.set({ run: { ...run, running: false }, status: "Stopped by you" });
}

for (const f of FIELDS) $(f).addEventListener("change", saveSettings);
$("start").addEventListener("click", start);
$("stop").addEventListener("click", stop);
$("clear").addEventListener("click", () => chrome.storage.local.set({ log: [] }));
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && (changes.run || changes.status || changes.log)) render();
});

loadSettings().then(render);
