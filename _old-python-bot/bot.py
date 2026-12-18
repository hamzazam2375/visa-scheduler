"""Visa slot bot - main loop.

Normally started from the window (double-click "Start Bot 1.bat" ... "Start Bot 4.bat").
Can also be run from PowerShell:  python bot.py   (Ctrl+C to stop)
"""

import logging
import os
import random
import sys
import threading
import time

import yaml
from playwright.sync_api import sync_playwright

from notifier import notify, set_label
from site_actions import SchedulePage, is_schedule_url

BASE = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE)
os.makedirs("logs", exist_ok=True)
os.makedirs("screenshots", exist_ok=True)

log = logging.getLogger("bot")

DEFAULTS = {
    "instance_name": "1",
    "chrome_profile": "chrome-profile",
    "cdp_url": "http://127.0.0.1:9222",
    "location": "ISLAMABAD",
    "min_days_ahead": 1,
    "months_to_check": 4,
    "check_interval_min": 120,
    "check_interval_max": 240,
    "run_hours": 6,
    "dry_run": True,
    "calendar_timeout": 30,
    "times_timeout": 20,
    "redirect_timeout": 60,
    "pause_check_interval": 15,
    "proxy_host": "",
    "proxy_port": 0,
    "proxy_username": "",
    "proxy_password": "",
}

MAX_ERRORS_IN_A_ROW = 5

# When the site shows "Unable to load appointment available days" (PSE0501):
REFUSAL_BACKOFF_MIN = 15 * 60   # wait 15-20 minutes before trying again
REFUSAL_BACKOFF_MAX = 20 * 60
MAX_REFUSALS_IN_A_ROW = 2       # stop completely after this many


class Stopped(Exception):
    """Raised when the user presses Stop."""


def config_path_from_argv(argv: list[str] | None = None) -> str:
    """Config file given as `--config <file>` on the command line (default: config.yaml)."""
    argv = sys.argv[1:] if argv is None else argv
    for i, arg in enumerate(argv):
        if arg == "--config" and i + 1 < len(argv):
            return argv[i + 1]
        if arg.startswith("--config="):
            return arg.split("=", 1)[1]
    return "config.yaml"


def setup_logging(instance_name: str = "1") -> None:
    if getattr(log, "_configured", False):
        return
    fmt = logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
    log.setLevel(logging.INFO)
    fh = logging.FileHandler(f"logs/bot-{instance_name}.log", encoding="utf-8")
    fh.setFormatter(fmt)
    log.addHandler(fh)
    if sys.stdout is not None:  # pythonw has no console
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        log.addHandler(sh)
    log._configured = True


def load_config(overrides: dict | None = None, path: str | None = None) -> dict:
    cfg = dict(DEFAULTS)
    path = path or config_path_from_argv()
    with open(path, encoding="utf-8") as f:
        cfg.update(yaml.safe_load(f) or {})
    if overrides:
        cfg.update(overrides)
    if cfg["check_interval_max"] < cfg["check_interval_min"]:
        cfg["check_interval_max"] = cfg["check_interval_min"]
    cfg["instance_name"] = str(cfg["instance_name"])
    cfg["config_path"] = path
    return cfg


def find_schedule_page(browser):
    for context in browser.contexts:
        for page in context.pages:
            if is_schedule_url(page.url):
                return page
    return None


class Runner:
    """One bot run. `stop_event` lets the window stop it."""

    def __init__(self, cfg: dict, stop_event: threading.Event | None = None):
        self.cfg = cfg
        self.stop_event = stop_event or threading.Event()
        self.deadline = time.time() + cfg["run_hours"] * 3600

    # ------------------------------------------------------------ timing
    def sleep(self, seconds: float) -> bool:
        """Sleep in small chunks. False if the time limit is reached. Raises Stopped on Stop."""
        end = min(time.time() + seconds, self.deadline)
        while time.time() < end:
            if self.stop_event.is_set():
                raise Stopped()
            time.sleep(min(0.5, max(0.0, end - time.time())))
        if self.stop_event.is_set():
            raise Stopped()
        return time.time() < self.deadline

    def check_stop(self) -> None:
        if self.stop_event.is_set():
            raise Stopped()

    # ------------------------------------------------------------- pause
    def wait_for_user(self, site: SchedulePage, browser, reason: str) -> bool:
        """Pause until the schedule page is usable again. Only reads the page."""
        site.screenshot("paused")
        notify("Visa bot paused", reason + " The bot will continue by itself once the schedule page is back.")
        log.warning("PAUSED: %s", reason)

        while time.time() < self.deadline:
            if not self.sleep(self.cfg["pause_check_interval"]):
                break
            if site.page.is_closed():
                page = find_schedule_page(browser)
                if page is None:
                    continue
                site.set_page(page)
            if site.detect_problem() is None:
                log.info("Schedule page is back - resuming.")
                self.sleep(random.uniform(5, 15))
                return True
        return False

    # -------------------------------------------------------------- main
    def run(self) -> int:
        cfg = self.cfg
        log.info("=" * 60)
        log.info("Browser %s | config=%s | proxy=%s", cfg["instance_name"], cfg["config_path"],
                 cfg["proxy_host"] or "none")
        log.info(
            "Starting | location=%s | month=the one open in the calendar (from day +%d) | interval=%d-%ds | run=%sh | dry_run=%s",
            cfg["location"], cfg["min_days_ahead"],
            cfg["check_interval_min"], cfg["check_interval_max"], cfg["run_hours"], cfg["dry_run"],
        )

        with sync_playwright() as p:
            try:
                browser = p.chromium.connect_over_cdp(cfg["cdp_url"])
            except Exception as e:  # noqa: BLE001
                log.error("Could not connect to Chrome at %s (%s).", cfg["cdp_url"], e)
                log.error("Open Chrome with the 'Open Chrome' button (or launch_chrome.ps1) first.")
                return 1

            page = find_schedule_page(browser)
            if page is None:
                log.error("No schedule page tab found. Log in and open the schedule page first.")
                return 1

            log.info("Attached to tab: %s", page.url)
            page.bring_to_front()
            site = SchedulePage(page, cfg, self.stop_event)

            errors = 0
            refusals = 0
            check_no = 0
            warned_view_limit = False
            try:
                while time.time() < self.deadline:
                    self.check_stop()

                    limit = site.view_limit_status()
                    if limit == "reached":
                        site.screenshot("view-limit")
                        notify("Visa bot stopped", "The site says the page-view limit is reached. "
                                                   "Stop for today and try again tomorrow.", urgent=True)
                        log.error("Page-view limit reached - stopping.")
                        return 1
                    if limit == "approaching" and not warned_view_limit:
                        warned_view_limit = True
                        log.warning("Site warns: approaching the page-view limit. Do NOT reload or reopen the page.")
                        notify("Visa bot warning", "Site says you are approaching the page-view limit. "
                                                   "Don't reload or reopen the schedule page.")

                    problem = site.detect_problem()
                    if problem:
                        if not self.wait_for_user(site, browser, problem):
                            break
                        continue

                    check_no += 1
                    log.info("--- Check #%d ---", check_no)
                    try:
                        result = site.check_once()
                    except Exception as e:  # noqa: BLE001
                        errors += 1
                        log.error("Check failed (%d in a row): %s", errors, e)
                        log.debug("Details", exc_info=True)
                        site.screenshot("error")
                        if errors >= MAX_ERRORS_IN_A_ROW:
                            notify("Visa bot stopped", f"{errors} errors in a row. Check logs/bot-{cfg['instance_name']}.log.")
                            return 1
                    else:
                        if result.status == "stopped":
                            raise Stopped()
                        if result.status != "error":
                            errors = 0
                        log.info("Result: %s | %s", result.status, result.detail)

                        if result.status == "booked":
                            notify("APPOINTMENT BOOKED!", result.detail + " - survey page opened.", urgent=True)
                            return 0
                        if result.status == "dry_run":
                            notify("Slot found (dry run)", result.detail + " - Submit was NOT clicked.", urgent=True)
                            return 0
                        if result.status == "submit_unclear":
                            notify("Check the browser!", "Submit was clicked but result is unclear: " + result.detail, urgent=True)
                            return 0
                        if result.status == "submit_failed":
                            notify("Booking failed", result.detail + " - continuing to look.")
                        if result.status == "error":
                            errors += 1

                        if result.status == "site_refused":
                            refusals += 1
                            if refusals >= MAX_REFUSALS_IN_A_ROW:
                                notify("Visa bot stopped", f"The site refused to load dates {refusals} times in a row "
                                                           "(it is throttling you). Stop for a few hours.", urgent=True)
                                log.error("Site refused %d times in a row - stopping.", refusals)
                                return 1
                            backoff = random.uniform(REFUSAL_BACKOFF_MIN, REFUSAL_BACKOFF_MAX)
                            notify("Visa bot backing off", f"Site refused to load dates. Waiting {int(backoff // 60)} min.")
                            log.warning("Site refused to load dates - backing off for %d min.", backoff // 60)
                            if not self.sleep(backoff):
                                break
                            continue
                        refusals = 0

                    wait = random.uniform(cfg["check_interval_min"], cfg["check_interval_max"])
                    log.info("Next check in %d s (at %s)", wait,
                             time.strftime("%H:%M:%S", time.localtime(time.time() + wait)))
                    if not self.sleep(wait):
                        break
            except (Stopped, KeyboardInterrupt):
                log.info("Bot stopped by you.")
                return 0

            log.info("Time limit reached after %d checks. No appointment booked.", check_no)
            notify("Visa bot finished", f"Time limit reached after {check_no} checks. No slot booked.")
            # We never close the browser - it is your Chrome window.
            return 0


def main() -> int:
    cfg = load_config()
    setup_logging(cfg["instance_name"])
    set_label(cfg["instance_name"])
    return Runner(cfg).run()


if __name__ == "__main__":
    sys.exit(main())
