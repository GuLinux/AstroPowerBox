# AstroPowerBox frontend

This React application is the frontend for the Arduino ESP32 backend. From this
directory, install dependencies with `npm ci` and build with `npm run build`.
The production files are written to `build/`.

For development, set `ASTROPOWERBOX_HOST` to the backend host and run
`npm run dev`. Vite proxies `/api` requests to that host.

The CPython backend is being migrated to the Arduino API. Its Wi-Fi routes,
configuration payloads and server-sent events are not yet compatible with
this frontend.
