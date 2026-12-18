# Visa Slot Bot

> **Setup after cloning:** copy `config.example.yaml` to `config.yaml` (and to `config2.yaml`...`config4.yaml`
> for more browsers) and fill in your own values. Real config files are in `.gitignore` because they hold proxy credentials.

Watches the usvisascheduling.com schedule page in **your own logged-in Chrome**
and books the earliest slot in the current month or the next 3 using real mouse clicks,
wheel scrolling and key presses. It never opens URLs or calls the site's APIs.

## Option A: your normal browser (Chrome extension)

Use this when the schedule page is already open in your everyday Chrome (or Edge).
No special Chrome window, profile folder or Python is needed: the bot runs as a small extension
inside the page.

**Install once**
1. Open `chrome://extensions` (Edge: `edge://extensions`) and switch on **Developer mode**.
2. Click **Load unpacked** and pick the `extension` folder in this project.
3. Pin the "Visa Slot Bot" icon (puzzle icon -> pin).

**Each run**
1. Go to the tab where you are logged in and on the **schedule page**
   (`/schedule` or `/schedule/?reschedule=true`). Tabs that were open before you installed the extension also work.
2. Click the extension icon, check the settings (location, months, interval, **Dry run**), then click
   **Start on this tab**. The icon shows **ON** while it runs.
3. Click **Stop** in the popup any time. The bot never submits after Stop.

Notes:
- It does the same steps as the Python bot (see "What it does" below). It uses the same safety rules:
  it pauses on CAPTCHA/logout/Error 1015, backs off when the site refuses (PSE0501), and stops at the page-view limit.
- Alerts are Chrome notifications plus a beep. When the page moves to the survey after Submit, it notifies
  "APPOINTMENT BOOKED!". Click a notification to jump to the tab.
- Keep the tab **visible**: don't minimise the window or leave it as a background tab. Chrome slows down hidden tabs a lot.
- The log is in the popup. More detail is in the page's DevTools console (`[Visa bot]` lines).
- The `proxy_*` settings are **not** used: the extension uses your browser's normal connection.
  For several accounts or IPs at the same time, use separate Chrome profiles (install the extension in each)
  or Option B below.
- After editing files in `extension/`, click the reload icon on `chrome://extensions`, then reload the schedule page.

## Option B: Python bot with its own Chrome window

### One-time setup

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

(No `playwright install` needed - the bot uses your installed Chrome.)

### Each run

1. Double-click **`Start Bot 1.bat`** - a small window opens.
2. Click **Open Chrome**. In that Chrome window: log in, solve any CAPTCHA,
   open the **schedule page** (`/schedule` or `/schedule/?reschedule=true`).
3. Tick/untick **Dry run**, then click **Run bot**. Keep Chrome open (not minimised).
4. Click **Stop** any time. The bot never clicks Submit after Stop is pressed.

Without the window: `.\launch_chrome.ps1`, then `python bot.py` (Ctrl+C to stop).

### Up to 4 browsers at once (different IPs)

| Browser | Start with | Config | Chrome profile | Port | Screen position |
|---|---|---|---|---|---|
| 1 | `Start Bot 1.bat` | `config.yaml` | `chrome-profile` | 9222 | top-left |
| 2 | `Start Bot 2.bat` | `config2.yaml` | `chrome-profile-2` | 9223 | top-right |
| 3 | `Start Bot 3.bat` | `config3.yaml` | `chrome-profile-3` | 9224 | bottom-left |
| 4 | `Start Bot 4.bat` | `config4.yaml` | `chrome-profile-4` | 9225 | bottom-right |

Put each browser's Webshare proxy (`proxy_host`, `proxy_port`, `proxy_username`,
`proxy_password`) in its own config file. Logs go to `logs/bot-<n>.log`.
Without the window: `.\launch_chrome.ps1 -Config config3.yaml`, then
`python bot.py --config config3.yaml`.

## What it does every 2-4 minutes

1. Refreshes the calendar by firing the "Consular Posts" change event (the site's own
   code reloads the dates; the dropdown is not touched). Falls back to selecting
   blank, then ISLAMABAD if that does not work.
2. Checks the current month and the next 3 (`months_to_check: 4` in config.yaml)
   at once, without drawing them: it asks the calendar's own `beforeShowDay()`
   which days are free. No arrow clicks, no redraw, nothing extra sent to the site.
3. If any of those months has a free date: opens that month in the calendar and
   clicks the earliest date with a real mouse
   click, then selects the earliest time and submits by calling the page's own
   `onSelectScheduleEntry()` / `onClickSubmit()` directly (no mouse, no scrolling).
4. When the page redirects to the survey: desktop alarm notification + screenshot, then stops.

## Safety

- `dry_run: true` (default) does everything except clicking Submit. Set it to
  `false` in `config.yaml` only after a successful dry run.
- CAPTCHA, logout, Error 1015, or an unknown page: the bot pauses, notifies you,
  and resumes by itself once you bring the schedule page back.
- Logs: `logs/bot.log`  -  Screenshots: `screenshots/`
