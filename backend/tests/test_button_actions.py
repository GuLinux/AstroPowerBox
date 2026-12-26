import asyncio

import pytest

import button_actions


@pytest.mark.parametrize(('edges', 'expected'), [
    # (pressed, seconds to wait afterwards)
    ([(True, .03), (False, .2)], []),
    ([(True, .03), (False, .03), (True, .03), (False, .05)], ['double']),
    ([(True, .03), (False, .2), (True, .03), (False, .05)], []),
    ([(True, .2), (False, .05)], ['long']),
    ([(True, .001), (False, .001), (True, .2), (False, .05)], ['long']),
    ([(True, .001), (False, .05)], []),
])
def test_button_edges_trigger_actions(monkeypatch, edges, expected):
    monkeypatch.setattr(button_actions, 'DEBOUNCE_S', .01)
    monkeypatch.setattr(button_actions, 'DOUBLE_CLICK_S', .1)
    monkeypatch.setattr(button_actions, 'LONG_PRESS_S', .15)
    events = []

    def record(name):
        async def action():
            events.append(name)
        return action

    async def scenario():
        actions = button_actions.ButtonActions(asyncio.get_running_loop(), record('double'), record('long'))
        for pressed, wait in edges:
            actions.handle(pressed)
            await asyncio.sleep(wait)

    asyncio.run(scenario())

    assert events == expected
