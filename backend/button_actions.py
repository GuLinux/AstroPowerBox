import asyncio

# Timings match the OneButton defaults used by the ESP32 firmware
DEBOUNCE_S = 0.05
DOUBLE_CLICK_S = 0.4
LONG_PRESS_S = 0.8

MAX_BUTTONS = 2
TRIGGERS = ('click', 'double_click', 'long_press')
ACTIONS = {
    'none': 'Do nothing',
    'reconnect_wifi': 'Reconnect WiFi',
    'restart': 'Restart',
}


def button_assignments(stored=None) -> list[dict[str, str]]:
    """Defaults for every button, overridden by any valid stored action."""
    assignments = [dict.fromkeys(TRIGGERS, 'none') for _ in range(MAX_BUTTONS)]
    assignments[0].update(double_click='reconnect_wifi', long_press='restart')
    if isinstance(stored, list):
        for assignment, saved in zip(assignments, stored):
            if isinstance(saved, dict):
                assignment.update({
                    trigger: saved[trigger] for trigger in TRIGGERS
                    if isinstance(saved.get(trigger), str) and saved[trigger] in ACTIONS
                })
    return assignments


class ButtonActions:
    """Turns raw press/release edges into click, double click and long press triggers."""

    def __init__(self, loop: asyncio.AbstractEventLoop, on_trigger):
        self._loop = loop
        self._on_trigger = on_trigger
        self._debounce = None
        self._pressed = False
        self._pressed_at = 0.0
        self._released_at = 0.0
        self._pending_click = None
        self._second_click = False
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
            if self._pending_click is not None and edge_time - self._released_at <= DOUBLE_CLICK_S:
                self._pending_click.cancel()
                self._pending_click = None
                self._second_click = True
        elif edge_time - self._pressed_at >= LONG_PRESS_S:
            self._second_click = False
            self._run('long_press')
        elif self._second_click:
            self._second_click = False
            self._run('double_click')
        else:
            self._released_at = edge_time
            # Allow a second press at the end of the window to be debounced first
            self._pending_click = self._loop.call_at(edge_time + DOUBLE_CLICK_S + DEBOUNCE_S, self._click)

    def _click(self):
        self._pending_click = None
        self._run('click')

    def _run(self, trigger: str):
        task = self._loop.create_task(self._on_trigger(trigger))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
