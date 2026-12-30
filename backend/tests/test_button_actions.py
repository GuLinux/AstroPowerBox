import asyncio
import importlib
import sys
import types

import pytest
from microdot.test_client import TestClient

import button_actions
from boards.cpython.json_config_storage import JsonConfigStorage
from config import Config


@pytest.mark.parametrize(('edges', 'expected'), [
    # (pressed, seconds to wait afterwards)
    ([(True, .03), (False, .2)], ['click']),
    ([(True, .03), (False, .03), (True, .03), (False, .2)], ['double_click']),
    ([(True, .03), (False, .2), (True, .03), (False, .2)], ['click', 'click']),
    ([(True, .03), (False, .03), (True, .2), (False, .2)], ['long_press']),
    ([(True, .2), (False, .2)], ['long_press']),
    ([(True, .001), (False, .001), (True, .2), (False, .05)], ['long_press']),
    ([(True, .001), (False, .2)], []),
])
def test_button_edges_trigger_actions(monkeypatch, edges, expected):
    monkeypatch.setattr(button_actions, 'DEBOUNCE_S', .01)
    monkeypatch.setattr(button_actions, 'DOUBLE_CLICK_S', .1)
    monkeypatch.setattr(button_actions, 'LONG_PRESS_S', .15)
    events = []

    async def record(trigger):
        events.append(trigger)

    async def scenario():
        actions = button_actions.ButtonActions(asyncio.get_running_loop(), record)
        for pressed, wait in edges:
            actions.handle(pressed)
            await asyncio.sleep(wait)

    asyncio.run(scenario())

    assert events == expected


def test_assignments_keep_valid_stored_actions_and_default_the_rest():
    first, second = button_actions.button_assignments([
        {'click': 'restart', 'double_click': 'bogus', 'long_press': ['x']},
    ])

    assert first == {'click': 'restart', 'double_click': 'reconnect_wifi', 'long_press': 'restart'}
    assert second == dict.fromkeys(button_actions.TRIGGERS, 'none')


def test_button_api_updates_the_action_each_button_runs(monkeypatch, tmp_path):
    monkeypatch.setattr(JsonConfigStorage, 'CONFIG_FILE_PATH', str(tmp_path / 'config.json'))
    listeners = []
    reconnects = []

    class FakeBoard:
        def __init__(self):
            self.config = Config(JsonConfigStorage())
            self.button_pins = {'button_0': None, 'button_1': None}
            self.wifi_manager = types.SimpleNamespace(connect_stations=self._connect_stations)

        async def _connect_stations(self):
            reconnects.append(True)

        def on_pin_update(self, _callback):
            pass

        def on_button(self, callback):
            listeners.append(callback)

    fake_board_module = types.ModuleType('board')
    fake_board_module.Board = FakeBoard
    monkeypatch.setitem(sys.modules, 'board', fake_board_module)
    monkeypatch.delitem(sys.modules, 'main', raising=False)
    main = importlib.import_module('main')
    client = TestClient(main.app)
    monkeypatch.setattr(button_actions, 'DEBOUNCE_S', .01)
    monkeypatch.setattr(button_actions, 'DOUBLE_CLICK_S', .05)

    async def post(body):
        return await client.post('/api/config/button', headers={'Content-Type': 'application/json'}, body=body)

    async def scenario():
        for body in ('[]', {'index': 2}, {'index': 1, 'click': 'bogus'}, {'index': 1, 'click': 'restart', 'long_press': 3}):
            assert (await post(body)).status_code == 400
        response = await post({'index': 1, 'click': 'reconnect_wifi'})
        assert response.json['buttons'][1] == {
            'index': 1, 'click': 'reconnect_wifi', 'double_click': 'none', 'long_press': 'none',
        }

        main._setup_buttons()
        for pin_id in ('button_0', 'button_1'):
            listeners[0](pin_id, True)
            await asyncio.sleep(.03)
            listeners[0](pin_id, False)
            await asyncio.sleep(.15)
        assert reconnects == [True]

    asyncio.run(scenario())
    main.board.config.save()
    assert Config(JsonConfigStorage()).button_actions[1]['click'] == 'reconnect_wifi'
