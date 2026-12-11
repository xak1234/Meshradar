# Meshradar

A desktop console for a [Meshtastic](https://meshtastic.org) LoRa mesh radio, styled as an emergency
radio set: a station-select dial, digital readouts, an analogue signal meter and a sweeping radar that
plots every station that shares its position. It sends and receives messages and logs every message,
station and packet to SQLite.

![Meshradar console showing the radar view over Leeds](docs/mesh.png)

It also contains the firmware and scripts used to turn a Heltec WiFi LoRa 32 V3 into a Meshtastic node
that sits on your Wi-Fi, so the console can reach it without a USB cable.

Built on Windows; the console itself is plain Python and runs anywhere the `meshtastic` library does.

## What's in here

| Path | What it is |
|---|---|
| `mesh_console.py` | Holds the one connection to the radio, logs to `mesh.db`, serves the page and a small JSON API on 127.0.0.1 |
| `index.html` | The console UI (no build step, no external scripts) |
| `skin.jpg` | Background artwork for the default green skin |
| `run.cmd`, `start-hidden.ps1`, `hidden.vbs` | Start the console in the background and open the page |
| `watchdog.ps1`, `watchdog.py` | Optional health check with alerts (Windows Task Scheduler / Linux systemd or cron) |
| `android/` | The Android app (a full-screen window onto the console), built by GitHub Actions |
| `deploy/linux/` | systemd units, Caddy example, alert script example and setup steps for running it on a server |
| `firmware/heltec-v3/` | Stock Meshtastic 2.7.26 for the Heltec V3, a flash script and a setup script |

## 1. Flash the radio (Heltec WiFi LoRa 32 V3)

Fit the antenna before the radio ever transmits. Then, with the board on USB:

```powershell
pip install -r requirements.txt
cd firmware\heltec-v3
.\flash.ps1 -Port COM9
```

`flash.ps1` checks the files against the release checksums, backs up the whole 8 MB flash to
`backup-<date>.bin`, erases, and writes the three images at the offsets from the release metadata.
Find your port in Device Manager under *Ports* (Silicon Labs CP210x).

Then set the region, transmit, a name, and Wi-Fi:

```powershell
python configure.py --port COM9 --region EU_868
python configure.py --port COM9 --tx on --name "My Radio" --short MR
python configure.py --port COM9 --wifi "MyNetwork"
python configure.py --host <radio-ip> --show
```

Notes learned the hard way:

- The Wi-Fi name is case-sensitive and must be a 2.4 GHz network. A wrong name shows up in the serial
  log as `Reason: 201 - NO_AP_FOUND`.
- Turning Wi-Fi on turns Bluetooth off on the ESP32, so the phone app then connects over the network.
- Opening the serial port resets the board, so `meshtastic --set ...` can be lost if the radio reboots
  before saving. `configure.py` keeps the connection open while it saves.
- Setting the region from UNSET turns transmit back on, so `configure.py` writes the region on its own.
- Leave the role as `CLIENT`. It already relays packets. `ROUTER` and `REPEATER` are for fixed, high,
  well-placed sites and make a mesh worse when used anywhere else.

The firmware is unmodified Meshtastic; see `firmware/heltec-v3/SOURCE.md` for the source and licence.

## 2. Run the console

```powershell
copy config.example.json config.json   # then edit it
run.cmd
```

`run.cmd` starts the console in the background if it isn't already running and opens
http://127.0.0.1:8791/. Or run it directly: `python mesh_console.py` (add `--serial COM9` for USB).

`config.json`:

| Key | Meaning |
|---|---|
| `radio_host` | Radio IP on your network (Meshtastic API on TCP 4403) |
| `radio_serial` | Serial port instead of Wi-Fi, e.g. `COM9` |
| `listen`, `port` | Where the page is served. Keep `127.0.0.1` unless you want it on your LAN |
| `home` | `[lat, lon]` for the radar centre and distances. Without it there is no radar |
| `alert_script` | Optional script the watchdog calls as `& <script> -Text "..." -Source "..."` |
| `python` | Optional path to the Python that has `meshtastic` installed |
| `access_key` | Required for any request that isn't made directly on the console's own machine (phone, other PCs, a reverse proxy). Browsers get a login page; the app sends it as a cookie |
| `allowed_hosts` | Extra host names the console answers to, e.g. the name your reverse proxy uses |
| `alert_command` | Linux watchdog: command (list) run with the alert text as the last argument |

Only one program can hold the radio's API at a time. Close the console before using the Meshtastic CLI
or phone app over Wi-Fi, or send through the console's API instead.

### Using it

- **Station select dial**: turn it (drag, mouse wheel, arrow keys) to move between the public channel and
  a direct line to each station. Red ticks mark stations with unread messages.
- **Traffic / Radar**: the middle panel switches between the message log and the radar. The radar sweeps
  every 4 seconds over a dark street map; a station lights up as the beam passes and fades before the next
  pass. Click a blip for distance, bearing, hops, signal and a Message button. Zoom with + / -, the wheel,
  or Fit. Only stations that broadcast a position can be placed.
- **Readouts**: signal to noise (needle and digits), hops, stations heard, channel use, clock and a byte
  counter for the 200-byte message limit.
- **Station register** shows the nearest named settlement within 25 km of a station's last shared
  position. The lookup runs offline. **Unknown** means the station has no usable position or no
  settlement is close enough. The footer counts the linked radio and other stations heard in the
  last two hours. While disconnected it shows the count as unavailable.
- **My messages** groups incoming and outgoing direct messages by the other station. Select its
  name to open the full conversation and reply. The pulsing red number on **Message log** counts
  unread incoming DMs. Opening a conversation in Traffic clears that conversation's count across
  browsers and the phone app. Existing messages are treated as read when upgrading.
- The station register, message log, personal conversations and packet log each have a CSV download.
- Sent messages show *heard by mesh* when a relay repeats them, *delivered* when a direct message is
  acknowledged, or the failure reason.

To use the plain yellow case instead of the artwork, remove `class="skin"` from `<body>` in `index.html`.

### 3D Node Explorer

Open **3D Explorer** beside **Radar**, or choose **Fly here** on a radar beacon. Fly the
survey craft with **W/S** to move, **A/D** to steer, **R/F** to climb or descend, and
**Shift** for boost. **Space** brakes. The arrow keys and phone touch controls also work.
Select a beacon or a station in the directory to see its nearby settlement and distance from
the craft. Major roads, rivers and town labels give geographic context. **Home** returns to the launch area.

**Auto tour** follows curved approaches and flies a full clockwise circuit around each of
up to five recently heard stations, ordered by last-heard time. Newly heard stations enter
the tour when the register refreshes. A single eligible station gets a continuous orbit.
Manual steering takes over immediately. The amber marker identifies the current stop.
Station beacons use the operator’s callsign emoji when the device can render it in colour.
Home, base stations, relays, trackers, sensors and ordinary radios also have distinct icons.

**Satellite** drapes a 2021 Sentinel-2 composite over the elevation grid and adds imagery to
the north-up scope. The overview covers 52–55° N and 3° W–0°. Higher detail covers
53.25–54.25° N and 2.25–0.75° W. The browser requests nearby imagery from the console
as you fly. Switch **Satellite** off for contours, roads and rivers. The browser remembers
that choice. Relief also works outside the mapped area and on devices without WebGL 2.

The explorer reads the existing local node and state APIs. Stations without shared
coordinates remain in the **Unplaced** list. Flight uses a fine Mapzen elevation grid
for Yorkshire, a regional grid for Britain and Ireland and a coarser world grid.
The console serves the maps locally. See [terrain credits](explorer/terrain-credits.txt).
To rebuild the three grids, install Pillow and run `python tools/build_relief.py explorer`.
To rebuild the satellite map, install NumPy, Rasterio and Pillow and run
`python tools/build_satellite.py <cache-directory> explorer/satellite`. The builder reads
local WorldCover RGBNIR composites named like `N53W002.tif` when present, or reads
the required windows from the open dataset. These packages are only used at build time.
Use `python tools/build_flight_map.py <download-cache> explorer/landmarks.json.gz` to regenerate
the Natural Earth and GeoNames map overlay.
Run the navigation tests with `node --test tests/test_flight.mjs`.

### Radio settings

Open **Radio settings** on the console or in its Android app. The editor reads the attached
node and shows the radio configuration, available channel slots, owner, fixed position,
display preferences and module configuration supported by the radio. Use the group selector
on a phone. Search filters the fields within the current group.

**Save to radio** applies only your edited fields. The console reads the group again to check
the result, including after a radio restart. If the radio disconnects or returns different
values, the result explains what could be verified. Reload the group before editing a stale
copy. Passwords, PINs and keys support keeping, replacing and clearing the saved value.
An access key is required when editing through the LAN or reverse proxy.

For isolated RF testing, **LoRa** includes **Hop limit** and **Duty-cycle override**.
Enable the override only while connected to an RF-isolated 50 Ω dummy load. Switch it off
and wait for the radio to confirm before reconnecting an antenna.

### API (local only)

`GET /api/state`, `/api/nodes`, `/api/messages?after=<id>`, `/api/packets`;
`POST /api/send` with `{"text": "...", "to": "^all" | "!nodeid", "channel": 0}`;
CSV at `/export/messages.csv`, `/export/my-messages.csv`, `/export/nodes.csv`, `/export/packets.csv`.
Requests whose `Host` or `Origin` isn't local are refused.

## 3. Optional: start at logon and watch it

Create two tasks in Task Scheduler that run `wscript.exe "<folder>\hidden.vbs" "<folder>\<script>.ps1"`:

- `start-hidden.ps1` **at logon**, to start the console with Windows.
- `watchdog.ps1` **every 10 minutes**. It restarts the console if it has stopped, and treats the radio
  as faulty if it isn't linked or has heard nothing for 90 minutes. A fault that lasts 25 minutes sends
  one alert through `alert_script`, then one message when it recovers. `watchdog.ps1 -DryRun` logs what
  it would send.

## 4. Phone

The console works in a phone browser (it switches to a one-column layout on narrow screens), and there
is an Android app: download `Meshradar-<version>.apk` from
[Releases](https://github.com/xak1234/Meshradar/releases), install it (allow installs from your browser or
file manager when asked), then enter the console address and the `access_key`. The gear button top right
changes them later.

To reach the console from a phone, run it on a machine that is always on and put it behind a reverse
proxy with HTTPS, for example Caddy:

```
meshradar.example.lan {
    reverse_proxy 127.0.0.1:8797
}
```

with `"listen": "127.0.0.1"`, `"port": 8797`, an `access_key`, and the proxy's name in `allowed_hosts`.
For use away from home, put that machine on a VPN such as Tailscale rather than opening it to the internet.

On Linux, see `deploy/linux/`: systemd units for the console and the 10-minute watchdog, a Caddy example,
an example alert script and step-by-step setup.

To build the app yourself: `cd android && gradle assembleRelease` (Gradle 8.7, JDK 17, Android SDK 34).
The workflow in `.github/workflows/android.yml` builds and signs it on `apk-v*` tags.

## Licence

GPL-3.0, the same as the Meshtastic firmware and Python library this builds on. See `LICENSE`.

The bundled place names and coordinates are from [GeoNames](https://www.geonames.org/), licensed
under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The reduced gazetteer contains
settlement names, country codes and coordinates. To rebuild it, download
[cities500.zip](https://download.geonames.org/export/dump/cities500.zip) and run
`python tools/build_places.py cities500.zip data/places.tsv.gz`.
