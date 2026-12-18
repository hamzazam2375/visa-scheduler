"""Everything specific to the usvisascheduling.com schedule page.

If the website changes its layout, this is the only file that needs fixing.
Selectors were taken from the saved schedule page.
"""

import logging
import random
import re
import time
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import urlparse

from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PWTimeout
from human import Human

log = logging.getLogger("bot")

from tor_manager import ProxyManager

# ------------------------------------------------------------------ selectors
SEL_LOCATION = "#post_select"
SEL_LOCATION_LABEL = "label[for='post_select']"
SEL_DATE_MESSAGE = "#datepicker-message"            # "Loading..." / "Select Date"
SEL_CALENDAR = "#datepicker .ui-datepicker-calendar"
SEL_GREEN_DAY = "#datepicker td.greenday"           # available dates
SEL_MONTH_TITLE = "#datepicker .ui-datepicker-title"  # e.g. "December 2026"
SEL_TIME_ROWS = "#time_select tbody tr"
SEL_TIME_RADIO = "#time_select input[name='schedule-entries']"
SEL_SUBMIT = "#submitbtn"
SEL_ERROR_ROW = "#error_row"


def is_schedule_url(url: str) -> bool:
    """True for both the new-booking and the reschedule page:
    https://www.usvisascheduling.com/en-US/schedule/
    https://www.usvisascheduling.com/en-US/schedule/?reschedule=true
    """
    parts = urlparse(url)
    return "usvisascheduling.com" in parts.netloc.lower() and parts.path.lower().rstrip("/").endswith("/schedule")


class SiteRefused(Exception):
    """The website showed an error popup instead of loading dates (e.g. PSE0501)."""


@dataclass
class CheckResult:
    # no_slots | dry_run | booked | submit_failed | submit_unclear | error | stopped | site_refused
    status: str
    detail: str = ""


class SchedulePage:
    def __init__(self, page: Page, cfg: dict, stop_event=None):
        self.cfg = cfg
        self.stop_event = stop_event
        self.dialogs: list[str] = []
        self.proxy_manager = ProxyManager(cfg)
        self.set_page(page)

    def _stopped(self) -> bool:
        return self.stop_event is not None and self.stop_event.is_set()

    def set_page(self, page: Page) -> None:
        self.page = page
        self.human = Human(page)
        page.on("dialog", self._on_dialog)
        page.on("requestfinished", self._on_request_finished)
        page.on("requestfailed", self._on_request_failed)

    # Show the server's actual answer to every XHR/fetch request the page makes.
    RESPONSE_LOG_CHARS = 500

    def _on_request_finished(self, request) -> None:
        if request.resource_type not in ("xhr", "fetch"):
            return
        try:
            response = request.response()
            status = response.status if response else 0
            try:
                body = response.text() if response else ""
            except Exception as e:  # noqa: BLE001
                body = f"(could not read body: {e.__class__.__name__})"
            body = " ".join(body.split())
            if len(body) > self.RESPONSE_LOG_CHARS:
                body = body[: self.RESPONSE_LOG_CHARS] + "..."
            level = logging.WARNING if status >= 400 else logging.INFO
            log.log(level, "Server response: %s %s %s -> %s", status, request.method, request.url, body or "(empty)")
        except Exception as e:  # noqa: BLE001
            log.debug("Could not log response for %s: %s", request.url, e)

    def _on_request_failed(self, request) -> None:
        if request.resource_type in ("xhr", "fetch"):
            log.warning("Server response: FAILED %s %s -> %s", request.method, request.url, request.failure)

    def _on_dialog(self, dialog) -> None:
        msg = dialog.message
        log.warning("Website popup: %s", msg)
        self.dialogs.append(msg)
        try:
            dialog.accept()
        except Exception:  # noqa: BLE001
            pass

    # ============================================================ page state
    def detect_problem(self) -> str | None:
        """Return a description if the page is NOT the usable schedule page."""
        try:
            if self.page.is_closed():
                return "The browser tab was closed."
            url = self.page.url
            info = self.page.evaluate(
                """() => ({
                    title: document.title || '',
                    text: (document.body ? document.body.innerText : '').slice(0, 4000),
                    hasSelect: !!document.querySelector('#post_select'),
                    optionCount: document.querySelectorAll('#post_select option').length,
                    challenge: !!document.querySelector(
                        'iframe[src*="challenges.cloudflare.com"], #challenge-form, #cf-challenge-running'),
                })"""
            )
        except Exception as e:  # noqa: BLE001
            return f"Could not read the page ({e.__class__.__name__})."

        text, title = info["text"], info["title"]
        if "Error 1015" in text or "being rate limited" in text:
            return "Rate limited by the website (Error 1015). Wait ~1 hour, then reload the schedule page yourself."
        if info["challenge"] or "Just a moment" in title or "Verify you are human" in text:
            return "Cloudflare check / CAPTCHA is showing. Please solve it yourself."
        if not is_schedule_url(url):
            return f"Not on the schedule page anymore ({url}). Maybe logged out."
        if not info["hasSelect"]:
            return "Schedule form not found (logged out, error page, or the page changed)."
        if info["optionCount"] < 2:
            return "Location list is empty or still loading."
        return None

    def view_limit_status(self) -> str | None:
        """'approaching' / 'reached' if the site shows its page-view limit banner."""
        try:
            text = self.page.evaluate("() => document.body ? document.body.innerText : ''").lower()
        except Exception:  # noqa: BLE001
            return None
        if "maximum number of times" not in text:
            return None
        return "approaching" if "approaching" in text else "reached"

    def screenshot(self, name: str) -> None:
        try:
            path = f"screenshots/{time.strftime('%Y%m%d-%H%M%S')}-b{self.cfg['instance_name']}-{name}.png"
            self.page.screenshot(path=path, full_page=True)
            log.info("Saved screenshot %s", path)
        except Exception as e:  # noqa: BLE001
            log.warning("Screenshot failed: %s", e)

    # ======================================================= dropdown steps
    def _select_index(self, target: int) -> None:
        """Change the location dropdown with real key presses.

        Clicking the "Consular Posts" label focuses the dropdown without
        opening it; on Windows, Arrow keys on a focused dropdown change the
        selection and fire the same 'change' event a person triggers.
        """
        select = self.page.locator(SEL_LOCATION)
        current = select.evaluate("el => el.selectedIndex")
        if current == target:
            return

        self.human.click(self.page.locator(SEL_LOCATION_LABEL))
        focused = self.page.evaluate("() => document.activeElement && document.activeElement.id")
        if focused != "post_select":
            log.info("Label click did not focus the dropdown - clicking the dropdown itself.")
            # Click the dropdown itself, then close its list with Escape (keeps focus)
            self.human.click(select)
            self.human.press("Escape")

        key = "ArrowDown" if target > current else "ArrowUp"
        for _ in range(abs(target - current)):
            self.human.press(key)

        # Sometimes the arrow key alone already changes it.
        if self._wait_for_index(target, 0.2):
            return

        # Usually the option is only highlighted - Enter confirms it (same as a person would).
        self.human.press("Enter")
        if self._wait_for_index(target, 2.5):
            return

        now = select.evaluate("el => el.selectedIndex")
        raise RuntimeError(f"Dropdown did not change (wanted index {target}, got {now})")

    def _wait_for_index(self, target: int, seconds: float) -> bool:
        end = time.time() + seconds
        while time.time() < end:
            if self.page.locator(SEL_LOCATION).evaluate("el => el.selectedIndex") == target:
                return True
            time.sleep(0.2)
        return False

    def _location_indexes(self) -> tuple[str, int, int]:
        """(location name, its index, blank option index) in the dropdown."""
        options = [t.strip().upper() for t in self.page.locator(SEL_LOCATION).locator("option").all_inner_texts()]
        wanted = self.cfg["location"].strip().upper()
        if wanted not in options:
            raise RuntimeError(f"Location '{wanted}' not found in dropdown: {options}")
        return wanted, options.index(wanted), (options.index("") if "" in options else 0)

    def refresh_dates(self) -> None:
        """Reload the calendar without touching the dropdown: fire its 'change'
        event so the site's own code fetches fresh dates. Falls back to the
        blank -> location dropdown method if that does not work."""
        wanted, target, _ = self._location_indexes()
        if self.page.locator(SEL_LOCATION).evaluate("el => el.selectedIndex") == target:
            try:
                self._refresh_via_change_event()
                return
            except SiteRefused:
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("Change-event refresh did not work (%s) - using the dropdown instead.", e)
        self._refresh_via_dropdown()

    def _refresh_via_change_event(self) -> None:

        # Check current Webshare proxy IP
        import requests
        current_ip = requests.get(
            "https://api.ipify.org",
            proxies=self.proxy_manager.proxy,
            timeout=15
        ).text

        log.info(f"[Proxy] Current IP: {current_ip}")

        with self.page.expect_request(
            lambda r: r.resource_type in ("xhr", "fetch"), timeout=5000
        ) as req_info:
            self.page.evaluate(
                """sel => {
                    const el = document.querySelector(sel);
                    if (window.jQuery) window.jQuery(el).trigger('change'); 
                    else el.dispatchEvent(new Event('change', {bubbles: true}));
                }""",
                SEL_LOCATION,
            )
        req = req_info.value
        log.info("Change event sent a request: %s %s", req.method, req.url[:120])
        if req.response() is None:  # waits until the server has answered
            raise RuntimeError("The dates request failed")
        self._wait_for_calendar()
        log.info("Dates reloaded (change event).")

    def _refresh_via_dropdown(self) -> None:
        """Select blank, then the location -> the site reloads the calendar."""
        select = self.page.locator(SEL_LOCATION)
        wanted, target, blank = self._location_indexes()

        # Step 1: make sure blank is selected (and confirmed) before going on
        if select.evaluate("el => el.selectedIndex") != blank:
            log.info("Selecting blank...")
            self._select_index(blank)
            if not self._wait_for_index(blank, 3):
                raise RuntimeError("Blank option did not get selected")

        # Step 2: wait ~2 seconds
        self.human.pause(0.3, 0.6)

        # Step 3: select the location -> site loads fresh dates
        log.info("Selecting %s...", wanted)
        self._select_index(target)
        if not self._wait_for_index(target, 3):
            raise RuntimeError(f"{wanted} did not get selected")
        self._wait_for_calendar()
        log.info("Dates loaded.")

    def _wait_for_calendar(self) -> None:
        """Wait for the calendar. Stops early if the site shows an error popup."""
        end = time.time() + self.cfg["calendar_timeout"]
        while time.time() < end:
            if self.dialogs:
                raise SiteRefused(self.dialogs[-1])
            ready = self.page.evaluate(
                """([cal, msg]) => {
                    const c = document.querySelector(cal);
                    const m = document.querySelector(msg);
                    return !!c && (!m || m.textContent.trim() !== 'Loading...');
                }""",
                [SEL_CALENDAR, SEL_DATE_MESSAGE],
            )
            if ready:
                return
            time.sleep(0.1)
        raise RuntimeError(f"Calendar did not load within {self.cfg['calendar_timeout']} s")

    # ======================================================= calendar steps
    def month_window(self) -> list[tuple[int, int]]:
        """(year, month) of the current month and the next ones:
        `months_to_check` months in total."""
        n = max(1, int(self.cfg.get("months_to_check", 4)))
        y, m = date.today().year, date.today().month
        out = []
        for _ in range(n):
            out.append((y, m))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return out

    def available_dates(self, months: list[tuple[int, int]]) -> list[date]:
        """Free dates in `months`, WITHOUT drawing any of them: asks the site's
        own beforeShowDay() (the function that colours a day green) about every
        day. It only reads the dates the page already loaded - no clicks,
        no redraw, nothing sent to the server."""
        raw = self.page.evaluate(
            """(months) => {
                const $ = window.jQuery, el = document.querySelector('#datepicker');
                if (!$ || !el || !$.data(el, 'datepicker')) return null;
                const isOpen = $(el).datepicker('option', 'beforeShowDay');
                if (typeof isOpen !== 'function') return null;
                const out = [];
                for (const [y, m] of months) {
                    const days = new Date(y, m, 0).getDate();
                    for (let d = 1; d <= days; d++) {
                        const r = isOpen.call(el, new Date(y, m - 1, d));
                        if (r && r[0]) out.push([y, m, d]);
                    }
                }
                return out;
            }""",
            [list(ym) for ym in months],
        )
        if raw is None:
            raise RuntimeError("Calendar is not ready (no datepicker on the page)")
        return sorted({date(y, m, d) for y, m, d in raw})

    def _shown_months(self) -> list[tuple[int, int]]:
        """(year, month) of every month the calendar currently shows."""
        # The first month's title may contain month/year dropdowns: their innerText
        # lists every option ("Jan ... Dec 2017 ... 2027"), so use the selected ones.
        titles = self.page.eval_on_selector_all(
            SEL_MONTH_TITLE,
            """els => els.map(e => {
                const ms = e.querySelector('select.ui-datepicker-month');
                const ys = e.querySelector('select.ui-datepicker-year');
                const month = ms ? ms.options[ms.selectedIndex].text
                                 : (e.querySelector('.ui-datepicker-month') || {}).textContent;
                const year = ys ? ys.options[ys.selectedIndex].text
                                : (e.querySelector('.ui-datepicker-year') || {}).textContent;
                return month && year ? month.trim() + ' ' + year.trim() : e.innerText;
            })""",
        )
        out = []
        for t in titles:
            m = re.search(r"([A-Za-z]+)\s+(\d{4})", t)
            if not m:
                continue
            try:
                month = time.strptime(m.group(1)[:3], "%b").tm_mon
            except ValueError:
                continue
            out.append((int(m.group(2)), month))
        return out

    def show_month(self, y: int, m: int) -> None:
        """Draw the calendar on one month so its date can be clicked. Only used
        once a free date was found. Re-draws in the page: no arrow click, no
        request to the server."""
        result = self.page.evaluate(
            """([y, m]) => {
                const $ = window.jQuery, el = document.querySelector('#datepicker');
                if (!$ || !el || !$.datepicker) return 'no jQuery UI datepicker';
                const inst = $.data(el, 'datepicker');
                if (!inst) return 'datepicker not initialised';
                $(el).datepicker('option', {numberOfMonths: 2, showCurrentAtPos: 0});  // like the site: 2 months side by side
                inst.drawYear = y;          // set AFTER 'option': it resets the month
                inst.drawMonth = m - 1;
                $(el).datepicker('refresh');
                return 'ok';
            }""",
            [y, m],
        )
        if result != "ok":
            raise RuntimeError(f"Could not open {m:02d}/{y} in the calendar ({result})")
        shown = self._shown_months()
        if not shown or shown[0] != (y, m):
            raise RuntimeError(f"Calendar shows {shown} instead of {m:02d}/{y}")

    def find_date_in_window(self) -> tuple[date | None, list[date]]:
        """Earliest free date in the month window (nothing is drawn)."""
        self.window = self.month_window()
        dates = self.available_dates(self.window)
        return self.pick_date(dates), dates

    def pick_date(self, dates: list[date]) -> date | None:
        first_ok = date.today() + timedelta(days=self.cfg["min_days_ahead"])
        ok = [d for d in dates if d >= first_ok]
        return ok[0] if ok else None

    def click_date(self, d: date) -> None:
        cell = self.page.locator(
            f"{SEL_GREEN_DAY}[data-year='{d.year}'][data-month='{d.month - 1}'] a[data-date='{d.day}']"
        )
        # Fast but real click: genuine mouse events, no curve, no pauses.
        cell.wait_for(state="visible", timeout=10_000)
        cell.scroll_into_view_if_needed(timeout=5_000)
        box = cell.bounding_box()
        if box is None:
            raise RuntimeError(f"Date {d} is not visible on the page")
        x = box["x"] + box["width"] * random.uniform(0.35, 0.65)
        y = box["y"] + box["height"] * random.uniform(0.35, 0.65)
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.up()
        self.human.x, self.human.y = x, y

    # ========================================================== time steps
    def wait_for_times(self, d: date) -> None:
        wanted = d.strftime("%m/%d/%Y")
        self.page.wait_for_function(
            """([sel, wanted]) => [...document.querySelectorAll(sel)]
                .some(r => (r.closest('tr')?.innerText || '').includes(wanted))""",
            arg=[SEL_TIME_RADIO, wanted],
            timeout=self.cfg["times_timeout"] * 1000,
        )

    def earliest_time(self) -> tuple[str, str] | None:
        """Return (radio id, 'HH:MM') of the earliest time that has seats."""
        rows = self.page.eval_on_selector_all(
            SEL_TIME_ROWS,
            """trs => trs.map(tr => {
                const r = tr.querySelector("input[name='schedule-entries']");
                const tds = tr.querySelectorAll('td');
                return {
                    id: r ? r.id : null,
                    time: tds[1] ? tds[1].innerText.trim() : '',
                    slots: r ? Number(r.dataset.slots || 0) : 0,
                };
            })""",
        )

        def key(row):
            m = re.search(r"(\d{1,2}):(\d{2})", row["time"])
            return (int(m.group(1)), int(m.group(2))) if m else (99, 99)

        rows = [r for r in rows if r["id"] and r["slots"] > 0]
        if not rows:
            return None
        best = min(rows, key=key)
        return best["id"], best["time"]

    def select_time(self, radio_id: str) -> None:
        """Select the time by calling the site's own handler directly
        (no mouse, no scrolling): same as step 10, onSelectScheduleEntry(this)."""
        how = self.page.evaluate(
            """([sel, id]) => {
                const r = [...document.querySelectorAll(sel)].find(x => x.id === id);
                if (!r) return 'missing';
                r.checked = true;
                if (typeof onSelectScheduleEntry === 'function') {
                    onSelectScheduleEntry(r);
                    return 'handler';
                }
                r.click();   // fallback: fires the radio's own onclick/change
                return 'click';
            }""",
            [SEL_TIME_RADIO, radio_id],
        )
        if how == "missing":
            raise RuntimeError(f"Time radio {radio_id} disappeared before it could be selected")
        log.info("Time selected directly (%s).", how)
        self.page.wait_for_function(
            "sel => { const b = document.querySelector(sel); return b && !b.disabled; }",
            arg=SEL_SUBMIT,
            timeout=5000,
        )

    # ========================================================= submit step
    def submit_and_wait(self) -> str:
        """Click Submit and wait for the redirect to the survey page."""
        start_url = self.page.url.split("#")[0]
        dialogs_before = len(self.dialogs)

        # Step 11 directly: the site's own onClickSubmit() (validates, adds the
        # token and sends the booking request). Falls back to a code click.
        try:
            how = self.page.evaluate(
                """sel => {
                    if (typeof onClickSubmit === 'function') { onClickSubmit(); return 'handler'; }
                    const b = document.querySelector(sel);
                    if (!b) return 'missing';
                    b.click();
                    return 'click';
                }""",
                SEL_SUBMIT,
            )
        except Exception as e:  # noqa: BLE001  (page may start navigating at once)
            how = f"handler (page navigating: {e.__class__.__name__})"
        if how == "missing":
            return "failed: Submit button not found"
        log.info("Submit sent directly (%s), waiting for redirect...", how)

        end = time.time() + self.cfg["redirect_timeout"]
        while time.time() < end:
            try:
                if self.page.is_closed():
                    return "unclear: tab closed"
                if self.page.url.split("#")[0] != start_url:
                    try:
                        self.page.wait_for_load_state("load", timeout=15000)
                    except PWTimeout:
                        pass
                    return "redirected"
                if len(self.dialogs) > dialogs_before:
                    return "failed: " + self.dialogs[-1]
                err = self.page.evaluate(
                    """sel => { const e = document.querySelector(sel);
                               return e && e.offsetParent !== null ? e.innerText.trim() : ''; }""",
                    SEL_ERROR_ROW,
                )
                if err and ("error" in err.lower() or "PSE0" in err):
                    return "failed: " + err[:300]
                body = self.page.evaluate("() => document.body ? document.body.innerText.slice(0, 2000) : ''")
                if "Error 1015" in body or "being rate limited" in body:
                    return "failed: rate limited (Error 1015)"
            except Exception as e:  # noqa: BLE001  (page is navigating)
                log.debug("While waiting for redirect: %s", e)
            time.sleep(0.5)
        return "unclear: no redirect within timeout"

    # ======================================================= one full check
    def check_once(self) -> CheckResult:
        self.dialogs.clear()

        try:
            self.refresh_dates()
            chosen, dates = self.find_date_in_window()
        except SiteRefused as e:
            self.screenshot("site-refused")
            return CheckResult("site_refused", str(e))
        if self.dialogs:
            return CheckResult("site_refused", self.dialogs[-1])

        if chosen is None:
            shown = " + ".join(f"{mm:02d}/{yy}" for yy, mm in self.window)
            msg = f"No free date in {shown}" + (
                f" (only too-early dates: {', '.join(d.isoformat() for d in dates)})" if dates else "")
            return CheckResult("no_slots", msg)

        if self._stopped():
            return CheckResult("stopped")
        log.info("Date found: %s -> opening its month and clicking it", chosen.isoformat())
        self.show_month(chosen.year, chosen.month)
        self.click_date(chosen)
        self.wait_for_times(chosen)

        best = self.earliest_time()
        if best is None:
            return CheckResult("error", f"Date {chosen} had no times with free seats")
        radio_id, slot_time = best
        log.info("Earliest time: %s -> selecting it", slot_time)
        self.select_time(radio_id)

        what = f"{chosen.strftime('%d %b %Y')} at {slot_time}"
        if self.cfg["dry_run"]:
            self.screenshot("dry-run")
            return CheckResult("dry_run", what)

        if self._stopped():  # never submit after Stop was pressed
            return CheckResult("stopped")
        outcome = self.submit_and_wait()
        if outcome == "redirected":
            self.screenshot("booked")
            return CheckResult("booked", what)
        self.screenshot("submit-problem")
        if outcome.startswith("failed"):
            return CheckResult("submit_failed", f"{what}: {outcome}")
        return CheckResult("submit_unclear", f"{what}: {outcome}")
