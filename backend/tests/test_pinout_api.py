import asyncio
import importlib
import json
import sys
import types

from microdot.test_client import TestClient

from boards.cpython.json_config_storage import JsonConfigStorage
from config import Config


def test_pinout_routes_absent_and_config_responses_exclude_old_selection(monkeypatch, tmp_path):
    config_path = tmp_path / 'config.json'
    config_path.write_text(json.dumps({'pinoutFile': 'pinout_old.json', 'stLedDuty': 0.4}))
    monkeypatch.setattr(JsonConfigStorage, 'CONFIG_FILE_PATH', str(config_path))

    class FakeBoard:
        def __init__(self):
            self.config = Config(JsonConfigStorage())

        def on_pin_update(self, _callback):
            pass

        def set_fan_duty(self, duty):
            self.config.fan_duty = duty

    fake_board_module = types.ModuleType('board')
    fake_board_module.Board = FakeBoard
    monkeypatch.setitem(sys.modules, 'board', fake_board_module)
    monkeypatch.delitem(sys.modules, 'main', raising=False)
    main = importlib.import_module('main')
    client = TestClient(main.app)

    async def verify():
        for path, method in [
            ('/api/config/pinout', 'get'),
            ('/api/config/pinout', 'post'),
            ('/api/config/pinouts', 'get'),
        ]:
            response = await getattr(client, method)(path)
            assert response.status_code == 404

        for response in [
            await client.get('/api/config'),
            await client.post('/api/config/write'),
            await client.post('/api/config/statusLedDuty',
                              headers={'Content-Type': 'application/json'},
                              body='{"duty": 0.3}'),
            await client.post('/api/config/fanDuty',
                              headers={'Content-Type': 'application/json'},
                              body='{"duty": 0.2}'),
        ]:
            assert response.status_code == 200
            assert 'pinoutFile' not in response.json

    asyncio.run(verify())
    saved = json.loads(config_path.read_text())
    assert saved['pinoutFile'] == 'pinout_old.json'
    assert saved['stLedDuty'] == 0.4
