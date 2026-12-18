// Notifications, "ON" badge, and loading the bot into tabs that were
// already open before the extension was installed.

const SITE_PATTERNS = ["https://*.usvisascheduling.com/*", "https://usvisascheduling.com/*"];

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg) return;
  if (msg.type === "whoami") {
    sendResponse({ tabId: sender.tab ? sender.tab.id : null });
    return;
  }
  if (msg.type === "notify") {
    chrome.notifications.create("", {
      type: "basic",
      iconUrl: "icons/icon128.png",
      title: "Visa bot: " + msg.title,
      message: msg.message || "",
      priority: msg.urgent ? 2 : 0,
      requireInteraction: !!msg.urgent,
    });
  }
});

// Clicking a notification brings the bot's tab to the front.
chrome.notifications.onClicked.addListener(async (id) => {
  chrome.notifications.clear(id);
  const { run } = await chrome.storage.local.get("run");
  if (!run || run.tabId == null) return;
  try {
    const tab = await chrome.tabs.update(run.tabId, { active: true });
    await chrome.windows.update(tab.windowId, { focused: true });
  } catch (e) {
    /* tab is gone */
  }
});

function updateBadge(run) {
  chrome.action.setBadgeText({ text: run && run.running ? "ON" : "" });
  chrome.action.setBadgeBackgroundColor({ color: "#1a7f37" });
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.run) updateBadge(changes.run.newValue);
});

// The bot's tab was closed: nothing can resume it, so stop.
chrome.tabs.onRemoved.addListener(async (tabId) => {
  const { run } = await chrome.storage.local.get("run");
  if (run && run.running && run.tabId === tabId) {
    await chrome.storage.local.set({ run: { ...run, running: false }, status: "Stopped: the bot's tab was closed" });
  }
});

async function injectIntoOpenTabs() {
  const tabs = await chrome.tabs.query({ url: SITE_PATTERNS });
  for (const tab of tabs) {
    try {
      await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["page_bot.js"], world: "MAIN" });
      await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["shared.js", "bridge.js"] });
    } catch (e) {
      /* tab not ready / not allowed */
    }
  }
}

chrome.runtime.onInstalled.addListener(async () => {
  const { run } = await chrome.storage.local.get("run");
  updateBadge(run);
  injectIntoOpenTabs();
});

chrome.runtime.onStartup.addListener(async () => {
  const { run } = await chrome.storage.local.get("run");
  // After a browser restart the old tab id is meaningless.
  if (run && run.running) await chrome.storage.local.set({ run: { ...run, running: false } });
  updateBadge({ running: false });
});
