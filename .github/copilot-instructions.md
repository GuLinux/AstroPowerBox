# AstroPowerBox repository instructions

## Active projects and commands

The Arduino C++ ESP32 firmware in `esp32/` is the hardware reference. The
MicroPython implementation has been removed. The CPython application in
`backend/` remains for Linux and simulation; the React application lives in
`frontend/`.

Run commands from the repository root unless noted:

```bash
# Install CPython test dependencies and run backend tests
python -m pip install pytest -r backend/requirements.txt
./scripts/test-backend-local

# Run a focused backend test
pytest -q backend/tests/test_main_routes.py

# Build the React frontend
(cd frontend && npm ci && npm run build)

# Build ESP32-S3 firmware
pio run -d esp32 -e esp32_s3_wroom_n8r2

# Build ESP32-S3 firmware and regenerate/package the LittleFS frontend
(cd frontend && npm ci)
pio run -d esp32 -e esp32_s3_wroom_n8r2 -t buildfs
```

The filesystem build runs the frontend build and gzips its output into
`esp32/data/web/`. Do not run deployment or upload commands without an explicit
request; never flash a device or overwrite device data without confirmation.

## Architecture and API

- `esp32/src/` contains the Arduino firmware. `webserver.cpp` serves the
  frontend, exposes the API, and broadcasts status updates over the `status`
  SSE event at `/api/events`.
- `backend/main.py` is the Microdot entry point for the CPython host/simulator.
  Backend modules use top-level imports relative to `backend/`, and tests add
  that directory to `sys.path`.
- `backend/board.py` composes CPython configuration, GPIO, and Wi-Fi adapters.
  `SIMULATOR_GPIO=1` and `SIMULATOR_WIFI=1` select simulator adapters at import
  time. Use `PINOUT_CONFIG_PATH` to select the unified CPython role, GPIO and
  ADC pinout JSON; the API does not expose pinout selection.
- ESP32 pinout selection is compile-time. Do not add a pinout read, list, or
  selection endpoint without an explicit scope decision.
- `frontend/src/features/app/api.jsx` centralizes HTTP calls. `App.jsx`
  consumes the `status` SSE payload. Keep both consumers and
  `backend/tests/test_frontend_backend_contract.py` aligned when changing
  routes, payloads, or event names.
- ESP32 production assets are built into `frontend/build/`, copied into
  `esp32/data/web/`, gzip-compressed, and served from LittleFS. The CPython
  static handlers and ESP32 static handlers have different filesystem layouts;
  preserve their existing behavior when editing asset routes.

## Configuration and behavior

- CPython configuration is persisted through `Config`/`ConfigStorage` as JSON;
  explicit settings writes use `POST /api/config/write`. Its local pinout path
  is configured separately with `PINOUT_CONFIG_PATH`.
- ESP32 configuration and pinout behavior are implemented in the firmware and
  its compile-time configuration headers. Do not assume its storage adapter is
  shared with CPython.
- PWM duty is a normalized float from `0.0` to `1.0`. Preserve the callback
  behavior used by the board status publisher.
- The frontend-facing pin state shape and `status` SSE event are API
  contracts. Report unsupported host hardware honestly; do not fabricate
  sensor or power readings.
- CPython history is in-memory and bounded (300 samples, one every 10 s);
  unsupported sensor/power readings remain `null`. `/api/metrics` uses the
  firmware metric names. `/api/logs` serves the latest 20 log records: log
  through `logging`, not `print`, and never include Wi-Fi passwords.
- CPython automatic heater modes require a running control loop and valid
  heater readings; dewpoint also requires a fresh ambient reading. Sensor loss
  switches the automatic output off without deleting its startup profile.
  Software fail-off is not a substitute for independent hardware protection.
- CPython SHT4x sensing is optional and disabled in simulation. The Orange Pi
  HAT's sensor address and INA219 shunt must be verified before trusting or
  enabling hardware readings. See `backend/README.md` for platform differences.
