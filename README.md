# Pimoroni Wireless Plasma Kit - Server ![Build](https://github.com/eharrow/pico-starlight-node/actions/workflows/main.yml/badge.svg)

This repository is derived from [Starlight](https://github.com/brunon/Starlight) 👏 and contains an implementation of Raspberry Pi Pico
MicroPython code for
the [Pimoroni Wireless Plasma Kit](https://shop.pimoroni.com/products/wireless-plasma-kit?variant=40449879081043). This version uses a NodeJS/Express backend server rather than PHP otherwise it is essentially a copy.

Unlike the simple examples provided out of the box, this is a client/server implementation where the Pico will download
its configuration from an external Web server, and automatically change its animation implementation based on the
contents of the configuration file.

This repository contains both the MicroPython code to run on the Pico board, as well as a minimal NodeJS/Express web
service running on another Raspberry Pi.

## Web Server Setup

This part must be run on some other web server on your local network. For my testing I used a Rasbperry Pi 4 running
NodeJS or even better Docker (preferred).

These instructions assume you have a Rpi4 with Docker already installed, if not,
follow [this guide](https://docs.docker.com/engine/install/raspberry-pi-os/). Clone this repository on the Pi,
then run `docker compose -f web/docker-compose.yml up -d` from its root and check http://localhost:3000
(you can change this to a port of your choosing in the compose file).

Alternatively clone this repo, install NodeJS and NPM following [this guide](https://raspberrytips.com/node-js-raspberry-pi/).
Change to the web directory and run `npm ci`, `npm run build`, then `npm start` and check http://localhost:3000.
See [web/README.md](web/README.md) for build and deployment details.

### Test web server setup

You can try POST-ing a JSON file to the server, to test that NodeJS is installed correctly and all permissions are properly
set up:

```
sudo apt-get install curl -y

# this assumes you installed these files under / and your web server runs on port 3000, if not change accordingly
curl -X POST -v --header 'Content-Type: application/json' -d @/path/to/git/clone/SAMPLE_CONFIG.json 'http://localhost:3000/'
```

This should update the `config.json` file and return:

```json
{
  "success": true
}
```

## Configure the Plasma Kit Light

The firmware source is `pico/main.py`. Generate a separate deployable `main.py` from a Git checkout
using Python 3 and Git. Choose an empty output directory; the builder will not overwrite an existing
file:

```sh
mkdir -p build_firmware/pico-starlight-build
python3 pico/build_firmware.py build_firmware/pico-starlight-build/main.py
```

In Thonny, open the generated file and save it to the Pico as `main.py`. Keep `pico/main.py` as the
editable source rather than editing the generated file.

The generated file begins with a build identifier and prints it at startup in the serial console:
`commit` is the full Git HEAD at build time, `source_dirty` indicates whether `pico/main.py` differs
from HEAD (including staged changes or a source file not present in HEAD), and `source_sha256` is
the SHA-256 of the exact source bytes. Unrelated repository changes do not affect `source_dirty`.
To compare the identifier with a local source, run `shasum -a 256 pico/main.py` and compare the
result with `source_sha256`. To inspect an installed build without waiting for startup, open the
Pico's `main.py` in Thonny and read its first line.

The source checksum does not cover the generated file, device configuration, MicroPython firmware,
or libraries. To compare the exact generated file, separately calculate its SHA-256 before
deployment and compare it with a copy read back from the Pico.

Edit the `WIFI_CONFIG.py` file that comes with the Plaska Kit and enter your WiFi network's `SSID`, password and country
code.

Finally, update the `SERVER_CONFIG.py` and modify the `URL` value to point to the IP/Port of the Web server you configured
above. Save to the Plasma Kit.

Then plug this in and enjoy!

## How does this work?

It's simple: the Pico will ping the URL you configure every 10 seconds and look for a modified configuration file.

If it detects a change to the configuration file, it will stop the current animation, and start off a new one. This can
include changing the animation mode, or just tweaking some of the configurable settings of individual animation
algorithms (such as the color codes to use, etc.).

To make changes, navigate to the `index.html` page on the Web server configured above, and pick a different animation in
the dropdown.

Choose **shuffle** to play every animation in a random order, each for a randomly chosen 1–10 minutes, before
reshuffling. The same animation won't repeat across cycle boundaries. Existing configurations work without a shuffle
section; each animation uses its own settings or its built-in defaults if its section is missing. Changing the
configuration restarts the shuffle.

The JavaScript code will automatically POST an updated configuration file to the server, replacing the file stored on
the server, and triggering the light to change within 10 seconds.

For now only the animation mode can be changed, but I plan to add some code to auto-generate form controls in the Web
page to open up all the individual settings to be modified.

Contributions welcome!

## Testing the firmware offline (simulator)

`pico/sim/` runs the real, unmodified `pico/main.py` on your computer against fake MicroPython modules, a virtual
clock (hours of lights run in seconds) and a fault-injecting network (Wi-Fi drops, DNS/connect timeouts, truncated or
garbage JSON, resets mid-body, slow bodies, a lwIP-like socket limit). An outside judge watches the LED strip writes and
reports a hang when the strip stops animating. No rendering is involved.

```sh
python3 -m unittest discover -s pico/tests          # everything (about a minute)
SIM_FUZZ_RUNS=100 python3 -m unittest pico.tests.test_sim_fuzz   # more random fault schedules
SIM_FUZZ_SEED=7 python3 -m unittest pico.tests.test_sim_fuzz     # replay one failing seed
SIM_FIRMWARE=/tmp/old_main.py python3 -m unittest pico.tests.test_sim_faults   # try another firmware version
```

To reproduce a field problem, write a `Scenario` with a `FaultSchedule` (see `pico/tests/test_sim_faults.py`) and print
`run(scenario).format()` for a timeline.

## Diagnosing a hang on the real device

The firmware keeps a size-capped log in `health.log` on the Pico (boot and reset cause, each outage, Wi-Fi reconnects,
recovery) and the onboard LED stays lit while the server is unreachable. It also POSTs `boot` and `recovered` events to
`/device-health` on the Node server; `GET /device-health` lists the latest. A device that cannot recover reboots itself (Wi-Fi
reconnect failures, or 30 minutes without server contact).
