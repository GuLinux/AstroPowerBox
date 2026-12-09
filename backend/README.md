# CPython backend

The backend runs on CPython, with GPIO and Wi-Fi adapters for Linux or
simulated devices. The Arduino ESP32 implementation is currently in
`esp32/`.

Install dependencies and run the backend tests from the repository root:

```bash
python -m pip install pytest -r backend/requirements.txt -r backend/requirements-cpython.txt
./scripts/test-backend-local
```

For development without GPIO or Wi-Fi hardware, run from `backend/`:

```bash
SIMULATOR_GPIO=1 SIMULATOR_WIFI=1 PORT=5000 python main.py
```

`PINOUT_CONFIG_PATH` specifies the local pinout configuration file. It defaults
to `config_files/pinout.json`, relative to the process working directory. For
example, when starting from `backend/`:

```bash
SIMULATOR_GPIO=1 SIMULATOR_WIFI=1 PINOUT_CONFIG_PATH=config_files/pinout.json python main.py
```

The configured file is used exactly as specified; startup fails if it cannot be
read or is invalid, with no automatic fallback. Pinout configuration is not
exposed through the API. Existing installations that selected a pinout through
the old API must set `PINOUT_CONFIG_PATH` to that file before restarting.
The old `pinoutFile` entry in saved configuration is ignored; other saved
settings are preserved.

The CPython frontend-facing routes use the Arduino API paths and JSON shapes,
including five indexed Wi-Fi station slots and the `status` SSE event. Linux
NetworkManager status is queried where available; simulator Wi-Fi status is
simulated. Host-only or unsupported hardware values are not fabricated:
ambient and power endpoints return an unavailable error, and status events
carry `null` readings. The CPython history endpoint records a bounded,
in-memory history (up to 300 snapshots); unsupported ambient and power
measurements remain `null`, and history is lost when the process restarts.
USB-PD control is unsupported, while `/api/restart` restarts the CPython
process. The ESP32-only `/api/metrics` and `/api/logs` routes are not provided
by CPython.

The `GET /api/info` response uses host platform and filesystem information.
ESP32-only memory fields are `null`; these values are not comparable to the
firmware's heap and sketch metrics.
