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

The frontend targets the Arduino API. CPython's Wi-Fi routes, configuration
payloads, and server-sent events are not yet aligned with it.
