# Visa Slot Bot (Chrome extension)

Watches the usvisascheduling.com schedule page in **your normal Chrome (or Edge)**, in the tab
you already have open. It books the earliest slot in the current month or the next 3.
It never opens URLs or calls the site's APIs itself. It uses the page's own calendar and buttons.

## Install once

1. Open `chrome://extensions` (Edge: `edge://extensions`) and switch on **Developer mode**.
2. Click **Load unpacked** and pick the `extension` folder in this project.
3. Pin the "Visa Slot Bot" icon (puzzle icon -> pin).

## Each run

1. Go to the tab where you are logged in and on the **schedule page**
   (`/schedule` or `/schedule/?reschedule=true`). Tabs that were open before you installed the extension also work.
2. Click the extension icon, check the settings, then click **Start on this tab**.
   The icon shows **ON** while it runs.
3. Click **Stop** in the popup any time. The bot never submits after Stop.

## Settings (in the popup)

| Setting | Meaning |
|---|---|
| Location | Text of the post in the "Consular Posts" dropdown, e.g. `ISLAMABAD` |
| Months to check | Current month + following ones (4 = this month and the next 3) |
| Check every min/max s | Random wait between checks (default 4-7 s). If you get Error 1015 / PSE0501, raise it |
| Earliest date: today + | Dates earlier than this are never booked |
| Run for (hours) | Stops by itself after this time |
| Dry run | On = does everything except Submit. Turn it off only after a successful dry run |

## What it does on every check

1. Reloads the dates by firing the "Consular Posts" change event (the site's own code fetches them).
   If that does not work, it selects blank and then the location in the dropdown.
2. Asks the calendar's own `beforeShowDay()` which days in the month window are free. It draws nothing and sends nothing.
3. If a date is free: opens that month, clicks the earliest date, picks the earliest time that still has seats,
   then calls the page's own `onSelectScheduleEntry()` / `onClickSubmit()`.
4. When the page moves on after Submit: an "APPOINTMENT BOOKED!" notification, then it stops.

## Safety

- CAPTCHA, logout, Error 1015 or an unknown page: it pauses, notifies you, and resumes by itself once
  the schedule page is back.
- When the site refuses to load dates (PSE0501), it waits 15-20 min. After 2 refusals in a row, it stops.
- When the site says the page-view limit is reached, it stops.
- Alerts are Chrome notifications plus a beep. Click a notification to jump to the tab.

## Tips

- Keep the tab **visible**: don't minimise the window or leave it as a background tab. Chrome slows down hidden tabs a lot.
- The log is in the popup. More detail is in the page's DevTools console (`[Visa bot]` lines).
- Every XHR/fetch reply from the site is logged as `Server response: <status> <method> <url> -> <body>`:
  the first 500 characters in the popup log while the bot runs, the full body in the DevTools console
  (set the console level to "Verbose" to see it). The old Python bot writes the same lines to `logs/bot-N.log`.
- **Proxy / several accounts:** the extension uses the browser's own connection. For each account, make a
  separate Chrome profile, set that profile's proxy (e.g. a proxy extension, or IP whitelisting at the proxy
  provider), and load this extension in it.
- After editing files in `extension/`, click the reload icon on `chrome://extensions`, then reload the schedule page.

`scheule.txt` (a saved copy of the schedule page, used as a reference for the selectors) is kept locally only:
it holds personal account data, so it is listed in `.gitignore`.
The old Python/Playwright bot is archived in `_old-python-bot/` and can be deleted when you no longer need it.
