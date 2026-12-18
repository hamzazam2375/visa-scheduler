"""Human-like input: real mouse movement, wheel scrolling, clicks and key presses.

Everything goes through Playwright's mouse/keyboard, which sends real input
events to Chrome (the same kind of events a physical mouse produces).
No URL navigation, no JavaScript clicks.
"""

import math
import random
import time

from playwright.sync_api import Locator, Page


class Human:
    def __init__(self, page: Page):
        self.page = page
        w, h = self.viewport()
        # Imaginary starting position of the mouse
        self.x = random.uniform(w * 0.3, w * 0.7)
        self.y = random.uniform(h * 0.3, h * 0.7)

    # ------------------------------------------------------------ helpers
    def viewport(self) -> tuple[float, float]:
        w, h = self.page.evaluate("() => [window.innerWidth, window.innerHeight]")
        return float(w), float(h)

    @staticmethod
    def pause(a: float = 0.15, b: float = 0.45) -> None:
        time.sleep(random.uniform(a, b))

    # ------------------------------------------------------------- mouse
    def move_to(self, x: float, y: float) -> None:
        """Move the mouse along a slightly curved, eased path."""
        sx, sy = self.x, self.y
        dist = math.hypot(x - sx, y - sy)
        steps = max(8, min(45, int(dist / 14)))

        # Random control point -> curved (quadratic Bezier) path
        cx = (sx + x) / 2 + random.uniform(-0.25, 0.25) * dist
        cy = (sy + y) / 2 + random.uniform(-0.25, 0.25) * dist

        for i in range(1, steps + 1):
            t = i / steps
            t = t * t * (3 - 2 * t)  # ease in / ease out
            px = (1 - t) ** 2 * sx + 2 * (1 - t) * t * cx + t ** 2 * x
            py = (1 - t) ** 2 * sy + 2 * (1 - t) * t * cy + t ** 2 * y
            self.page.mouse.move(px, py)
            time.sleep(random.uniform(0.004, 0.016))

        self.x, self.y = x, y

    def scroll_into_view(self, locator: Locator, margin: float = 70, max_scrolls: int = 40) -> dict:
        """Scroll with the mouse wheel until the element is comfortably visible."""
        box = None
        for _ in range(max_scrolls):
            box = locator.bounding_box()
            if box is None:
                raise RuntimeError("Element is not visible on the page")

            _, vh = self.viewport()
            top, bottom = box["y"], box["y"] + box["height"]
            fits = box["height"] <= vh - 2 * margin

            if top >= margin and (bottom <= vh - margin or not fits):
                return box

            if top < margin:
                delta = top - margin  # scroll up (negative)
            else:
                delta = bottom - (vh - margin)  # scroll down (positive)

            step = max(80.0, min(380.0, abs(delta))) * (1 if delta > 0 else -1)
            step += random.uniform(-25, 25)
            self.page.mouse.wheel(0, step)
            time.sleep(random.uniform(0.12, 0.30))

        return locator.bounding_box() or box

    def click(self, locator: Locator, timeout_ms: int = 10_000) -> None:
        """Scroll to the element, move the mouse onto it and click."""
        locator.wait_for(state="visible", timeout=timeout_ms)
        box = self.scroll_into_view(locator)
        x = box["x"] + box["width"] * random.uniform(0.3, 0.7)
        y = box["y"] + box["height"] * random.uniform(0.3, 0.7)
        self.move_to(x, y)
        self.pause(0.06, 0.22)
        self.page.mouse.down()
        time.sleep(random.uniform(0.05, 0.13))
        self.page.mouse.up()
        self.pause(0.1, 0.3)

    # ---------------------------------------------------------- keyboard
    def press(self, key: str) -> None:
        self.page.keyboard.press(key, delay=random.randint(50, 130))
        self.pause(0.12, 0.35)
