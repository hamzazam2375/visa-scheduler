"""Windows desktop notifications (toast + sound)."""

import logging

log = logging.getLogger("bot")

try:
    from winotify import Notification, audio
except ImportError:  # bot still works, just without toasts
    Notification = None
    audio = None


_label = ""


def set_label(label: str) -> None:
    """Prefix every notification with the browser name, e.g. [Browser 2]."""
    global _label
    _label = f"[Browser {label}] " if label else ""


def notify(title: str, message: str, urgent: bool = False) -> None:
    """Show a Windows toast. urgent=True plays a looping alarm until dismissed."""
    title = _label + title
    log.info("NOTIFY | %s | %s", title, message)

    if Notification is not None:
        try:
            toast = Notification(
                app_id="Visa Slot Bot",
                title=title,
                msg=message,
                duration="long",
            )
            if urgent:
                toast.set_audio(audio.LoopingAlarm, loop=True)
            else:
                toast.set_audio(audio.Default, loop=False)
            toast.show()
            return
        except Exception as e:  # noqa: BLE001
            log.warning("Toast notification failed: %s", e)

    # Fallback: system beep
    try:
        import winsound

        for _ in range(5 if urgent else 1):
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:  # noqa: BLE001
        pass
