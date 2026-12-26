# Linux SBC backend

The CPython backend runs on Linux SBCs or with simulated GPIO and Wi-Fi.
Install dependencies and run tests from the repository root:

```bash
python -m pip install -r backend/requirements.txt pytest
./scripts/test-backend-local
```

Python 3.12 is used in CI. The `lgpio` dependency may need a compiler and
SWIG when no compatible wheel is available; its source build failed on Python
3.14.

For simulation, start the backend from `backend/`, then run the frontend:

```bash
cd backend
SIMULATOR_GPIO=1 SIMULATOR_WIFI=1 PORT=5000 python main.py
```

```bash
cd frontend
npm ci
ASTROPOWERBOX_HOST=localhost:5000 npm run dev
```

To serve a production frontend from CPython instead, install frontend
dependencies with `cd frontend && npm ci`, then run from the repository root:

```bash
python scripts/build-backend-frontend.py
```

This builds the frontend and copies it into `backend/static/`, replacing
matching files and removing their stale `.gz` versions.

For hardware, grant a dedicated group access to all GPIO chips (this permits
members to control any available GPIO line). From the repository root:

```bash
# Create the group first if it does not exist: sudo groupadd --system gpio
sudo ./scripts/install-gpio-udev-rule --group gpio
sudo usermod -aG gpio "$USER"
```

The script accepts any existing group. Log out and back in for membership to
take effect. It reloads udev rules and triggers a change event on GPIO chips;
I²C device permissions are separate.

Select a unified pinout file, for example:

```bash
cd backend
PINOUT_CONFIG_PATH=config_files/gpio_pinout_opi5_ultra.json PORT=5000 python main.py
```

Verify GPIO chips, wiring, I²C permissions and pin assignments before
connecting hardware. The default `config_files/pinout.json` is for simulation.
See [pinout configuration](config_files/GPIO_CONFIG_README.md) for the format
and migration from separate files. Pinout selection is not exposed by the API.

The Orange Pi example enables an INA219 on I²C bus 2 at `0x40`. Verify its
configured shunt resistance against your HAT before trusting current or power.
Absent or unreadable power monitors and ambient sensors are reported as
`null` or unavailable; battery charge estimation is not implemented. The example
also enables an SHT4x ambient sensor on bus 2 at `0x44`, needed for dewpoint
mode. Set its `type` to `sht31` or `sht4x` to match your HAT, verify the
address, or remove the `ambient_sensor` entry if there is no sensor.

## Platform capabilities and verification

| Capability | ESP32 firmware | CPython/Linux |
| --- | --- | --- |
| GPIO, fixed PWM, fan, heater feedback | Pinout-dependent | Pinout-dependent; simulation available |
| Automatic heaters | Target-temperature and dewpoint modes | Requires a running control loop and valid heater readings; dewpoint also requires ambient readings. Duty is capped at the configured maximum. |
| Ambient | SHT30/SHT4x when configured | Optional SHT31/SHT4x; absent or failed readings are unavailable |
| Power | Firmware-supported monitor and charge estimation | Optional INA219; no charge estimation |
| Wi-Fi | ESP32 Wi-Fi manager | NetworkManager or simulator |
| History and status SSE | In-memory history and periodic status events | In-memory history, up to 300 one-second snapshots; status events every second and on pin changes |
| USB-PD, `/api/metrics`, `/api/logs` | Firmware-specific | Not implemented |
| Pinout selection | Compile-time | Local `PINOUT_CONFIG_PATH`; no API |

ESP32 history sampling is build-dependent (normally 10 seconds, with a
one-second override in some configurations); CPython currently samples every
second. CPython's status availability flags reflect current readings, while
ESP32 reports device initialization. Automatic modes do not resume after
sensor loss without user action or a subsequent restart with a saved profile.
At startup, a saved automatic profile keeps the output off until the readings it
needs are available.
Software fail-off cannot protect against a stalled process or bus; independent
hardware over-temperature and output protection is required.

Automated tests use simulation or mocked hardware. The Orange Pi HAT's ambient
sensor model and
address, INA219 shunt and physical sensor, power, GPIO, PWM and Wi-Fi behavior
have not been verified. ESP32/CPython hardware journeys and SSE reconnection
behavior also remain to be verified on devices.

System information reports the selected pinout's `hardware` and, when run
from a Git checkout, the current commit's UTC time, commit ID and worktree
state. These Git fields are unavailable if Git or the checkout is missing;
the commit time is not a build or deployment timestamp.

On Linux, system information also reports CPU 0's maximum frequency from
`cpuinfo_max_freq`, when provided by the CPU frequency driver. It is not the
current frequency and may not represent every core on heterogeneous systems.
