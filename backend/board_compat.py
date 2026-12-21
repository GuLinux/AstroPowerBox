import sys

if sys.implementation.name != 'cpython':
    raise RuntimeError(f'Unsupported Python implementation: {sys.implementation.name}')

import os
import asyncio
from boards.cpython.json_config_storage import JsonConfigStorage as ConfigStorage

if os.environ.get('SIMULATOR_WIFI', '0') == '1':
    from boards.simulator.wifi_manager import SimulatorWiFiManager as WiFiManager
else:
    from boards.cpython.wifi_manager import WiFiManager
simulator_gpio = os.environ.get('SIMULATOR_GPIO', '0') == '1'
if simulator_gpio:
    import boards.simulator.gpio as gpio
else:
    import boards.cpython.gpio as gpio

pinout_config_path = os.environ.get('PINOUT_CONFIG_PATH', 'config_files/pinout.json')
server_port = int(os.environ.get('PORT', '80'))
server_debug = os.environ.get('DEBUG', 0) in ['1', 'true']
