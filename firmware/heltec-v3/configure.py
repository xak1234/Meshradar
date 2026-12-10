#!/usr/bin/env python3
"""Set the basics on a freshly flashed Meshtastic radio: region, transmit, name, Wi-Fi.

Examples
  python configure.py --port COM9 --region EU_868 --tx on --name "My Radio" --short MR
  python configure.py --port COM9 --wifi "MyNetwork"          (asks for the password, hidden)
  python configure.py --host 192.168.0.8 --show               (over Wi-Fi once it is on the network)

Why this script rather than `meshtastic --set`: opening a CP210x serial port resets the board, and the
stock CLI disconnects straight after sending, so the radio can reboot before it saves and the change is
lost. This script keeps the connection open while the radio saves and restarts. It also writes the
region on its own first, because setting the region from UNSET turns transmit back on.
"""
import argparse
import getpass
import sys
import time

import meshtastic.serial_interface
import meshtastic.tcp_interface
from meshtastic.protobuf import config_pb2

REGION = config_pb2.Config.LoRaConfig.RegionCode
SAVE_WAIT = 22


def connect(args):
    if args.host:
        return meshtastic.tcp_interface.TCPInterface(args.host)
    return meshtastic.serial_interface.SerialInterface(args.port)


def finish(iface, wait=SAVE_WAIT):
    print("  saving, the radio restarts (%ds)..." % wait, flush=True)
    time.sleep(wait)
    try:
        iface.close()
    except Exception:
        pass


def show(args):
    iface = connect(args)
    try:
        n = iface.localNode
        lora, net = n.localConfig.lora, n.localConfig.network
        me = (iface.getMyNodeInfo() or {}).get("user", {})
        print("name      %s (%s)  %s" % (me.get("longName"), me.get("shortName"), me.get("id")))
        print("region    %s" % REGION.Name(lora.region))
        print("transmit  %s" % ("on" if lora.tx_enabled else "off"))
        print("preset    %s, hop limit %d" % (config_pb2.Config.LoRaConfig.ModemPreset.Name(lora.modem_preset), lora.hop_limit))
        print("role      %s" % config_pb2.Config.DeviceConfig.Role.Name(n.localConfig.device.role))
        print("wifi      %s%s" % ("on" if net.wifi_enabled else "off", (", " + net.wifi_ssid) if net.wifi_ssid else ""))
    finally:
        iface.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--port", help="serial port, e.g. COM9 or /dev/ttyUSB0")
    where.add_argument("--host", help="radio IP address, once it is on Wi-Fi")
    ap.add_argument("--region", help="LoRa region, e.g. EU_868 (UK/EU), US, ANZ")
    ap.add_argument("--tx", choices=["on", "off"], help="transmit on or off (off = receive only; only turn on with an antenna fitted)")
    ap.add_argument("--name", help="long name other stations see")
    ap.add_argument("--short", help="short name, up to 4 characters")
    ap.add_argument("--wifi", metavar="SSID", help="join this Wi-Fi network (case-sensitive, 2.4 GHz only); asks for the password")
    ap.add_argument("--show", action="store_true", help="print the current settings")
    args = ap.parse_args()

    if args.region:
        if args.region not in REGION.keys():
            sys.exit("Unknown region %s. Choose from: %s" % (args.region, ", ".join(REGION.keys())))
        print("Region -> %s" % args.region)
        iface = connect(args)
        iface.localNode.localConfig.lora.region = REGION.Value(args.region)
        iface.localNode.writeConfig("lora")
        finish(iface)

    if args.tx:
        print("Transmit -> %s" % args.tx)
        iface = connect(args)
        iface.localNode.localConfig.lora.tx_enabled = args.tx == "on"
        iface.localNode.writeConfig("lora")
        finish(iface)

    if args.name or args.short:
        print("Name -> %s (%s)" % (args.name or "unchanged", args.short or "unchanged"))
        iface = connect(args)
        iface.localNode.setOwner(long_name=args.name, short_name=args.short)
        finish(iface, 15)

    if args.wifi:
        psk = getpass.getpass("Wi-Fi password for %s (hidden): " % args.wifi)
        if not psk:
            sys.exit("No password entered, Wi-Fi not changed.")
        print("Wi-Fi -> %s" % args.wifi)
        iface = connect(args)
        net = iface.localNode.localConfig.network
        net.wifi_ssid, net.wifi_psk, net.wifi_enabled = args.wifi, psk, True
        iface.localNode.writeConfig("network")
        finish(iface, 25)
        print("  note: with Wi-Fi on, the ESP32 turns Bluetooth off")

    if args.show or not any([args.region, args.tx, args.name, args.short, args.wifi]):
        show(args)


if __name__ == "__main__":
    main()
