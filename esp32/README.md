# ESP32 firmware

The Arduino C++ firmware serves the shared web interface and is the project's
hardware reference. Pinout selection is compile-time; see
[`platformio.ini`](platformio.ini) and [`src/configuration.h`](src/configuration.h).

From the repository root, with PlatformIO and Node.js installed:

```bash
(cd frontend && npm ci)
pio run -d esp32 -e esp32_s3_wroom_n8r2
pio run -d esp32 -e esp32_s3_wroom_n8r2 -t buildfs
```

`buildfs` rebuilds the frontend and replaces `esp32/data/web/` with compressed
assets. Neither command flashes the device. Use the PlatformIO environment
appropriate for your board.

System information shows the UTC build time, PlatformIO environment, Git
commit and worktree state. The shared UI labels the first two as build/commit
time and build environment/pinout hardware, respectively. The commit links to a
comparison with `main`.
Git metadata is unavailable outside a checkout; ignored files and external
build settings are not included in the worktree state or comparison.

Hardware design: [AstroPowerBox PCB](https://oshwlab.com/marco.gulino/astropowerbox).
