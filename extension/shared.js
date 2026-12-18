// Shared by the popup and the bridge content script.

var VB_DEFAULTS = {
  location: "ISLAMABAD",
  min_days_ahead: 1,
  months_to_check: 4,
  check_interval_min: 4,
  check_interval_max: 7,
  run_hours: 6,
  dry_run: true,
  calendar_timeout: 30,
  times_timeout: 20,
  redirect_timeout: 60,
  pause_check_interval: 15,
};

// True for both the new-booking and the reschedule page:
//   https://www.usvisascheduling.com/en-US/schedule/
//   https://www.usvisascheduling.com/en-US/schedule/?reschedule=true
function vbIsScheduleUrl(url) {
  try {
    const u = new URL(url);
    return u.hostname.toLowerCase().includes("usvisascheduling.com") &&
      u.pathname.toLowerCase().replace(/\/+$/, "").endsWith("/schedule");
  } catch (e) {
    return false;
  }
}
