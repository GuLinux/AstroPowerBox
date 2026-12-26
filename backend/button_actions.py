import asyncio

# Timings match the OneButton defaults used by the ESP32 firmware
DEBOUNCE_S = 0.05
DOUBLE_CLICK_S = 0.4
LONG_PRESS_S = 0.8


class ButtonActions:
    """Turns raw press/release edges into double click and long press actions."""

    def __init__(self, loop: asyncio.AbstractEventLoop, on_double_click, on_long_press):
        self._loop = loop
        self._on_double_click = on_double_click
        self._on_long_press = on_long_press
        self._debounce = None
        self._pressed = False
        self._pressed_at = 0.0
        self._last_click_at = None
        self._tasks = set()

    def handle(self, pressed: bool):
        # GPIO callbacks run on a separate thread
        self._loop.call_soon_threadsafe(self._edge, pressed)

    def _edge(self, pressed: bool):
        if self._debounce is not None:
            self._debounce.cancel()
        self._debounce = self._loop.call_later(DEBOUNCE_S, self._commit, pressed, self._loop.time())

    def _commit(self, pressed: bool, edge_time: float):
        if pressed == self._pressed:
            return
        self._pressed = pressed
        if pressed:
            self._pressed_at = edge_time
        elif edge_time - self._pressed_at >= LONG_PRESS_S:
            self._last_click_at = None
            self._run(self._on_long_press)
        elif self._last_click_at is not None and self._pressed_at - self._last_click_at <= DOUBLE_CLICK_S:
            self._last_click_at = None
            self._run(self._on_double_click)
        else:
            self._last_click_at = edge_time

    def _run(self, action):
        task = self._loop.create_task(action())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
