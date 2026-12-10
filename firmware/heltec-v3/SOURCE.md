# Firmware source

The `.bin` files in this folder are **unmodified** Meshtastic firmware **2.7.26.54e0d8d** for the
Heltec WiFi LoRa 32 V3, taken from the official release asset `firmware-esp32s3-2.7.26.54e0d8d.zip`:

- Release: https://github.com/meshtastic/firmware/releases/tag/v2.7.26.54e0d8d
- Corresponding source code: https://github.com/meshtastic/firmware/tree/v2.7.26.54e0d8d

| File | Written at | MD5 |
|---|---|---|
| `firmware-heltec-v3-2.7.26.54e0d8d.factory.bin` | `0x0` | `3c65d69fc52827590dcb7fb830ed55b3` |
| `mt-esp32s3-ota.bin` | `0x340000` (ota_1) | `497d3108c038f8a6b5f4e234a1156c8a` |
| `littlefs-heltec-v3-2.7.26.54e0d8d.bin` | `0x670000` (spiffs) | `1a35d488e6d482da21f184d9c7da9298` |

Offsets and checksums come from `firmware-heltec-v3-2.7.26.54e0d8d.mt.json`, shipped in the same release.

Meshtastic firmware is licensed under the GNU General Public License v3.0. Meshtastic® is a registered
trademark of Meshtastic LLC. This project is not affiliated with or endorsed by Meshtastic LLC.

For newer versions, download the current release from the link above (or use https://flasher.meshtastic.org)
and replace these four files.
