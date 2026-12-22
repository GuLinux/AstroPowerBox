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
Absent or unreadable power monitors and unsupported ambient readings are
`null` or unavailable; battery charge estimation is not implemented. USB-PD,
`/api/metrics` and `/api/logs` are ESP32-only. CPython history is in memory
and bounded to 300 snapshots.

System information reports the selected pinout's `hardware` and, when run
from a Git checkout, the current commit's UTC time, commit ID and worktree
state. These Git fields are unavailable if Git or the checkout is missing;
the commit time is not a build or deployment timestamp.

On Linux, system information also reports CPU 0's maximum frequency from
`cpuinfo_max_freq`, when provided by the CPU frequency driver. It is not the
current frequency and may not represent every core on heterogeneous systems.
