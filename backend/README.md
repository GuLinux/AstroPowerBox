# CPython backend

The backend runs on CPython, with GPIO and Wi-Fi adapters for Linux or
simulated devices. The Arduino ESP32 implementation is currently in
`legacy/esp32/`.

Install dependencies and run the backend tests from the repository root:

```bash
python -m pip install pytest -r backend/requirements.txt -r backend/requirements-cpython.txt
./scripts/test-backend-local
```

For development without GPIO or Wi-Fi hardware, run from `backend/`:

```bash
SIMULATOR_GPIO=1 SIMULATOR_WIFI=1 PORT=5000 python main.py
```

`PINOUT_CONFIG_PATH` specifies a pinout configuration file. A previously saved
pinout selection can take precedence; this selection mechanism and the API
are being revised during the Arduino migration.

The frontend targets the Arduino API. CPython's Wi-Fi routes, configuration
payloads, and server-sent events are not yet aligned with it.
