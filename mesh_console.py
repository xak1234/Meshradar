#!/usr/bin/env python3
"""Mesh Console: send, receive and log Meshtastic messages and nodes.

One process holds the connection to the radio, logs everything to SQLite
(mesh.db next to this file) and serves a local web page plus a small JSON
API on 127.0.0.1. Nothing else should connect to the radio while it runs.
"""
import argparse
import csv
import gzip
import hmac
import io
import json
import os
import sqlite3
import threading
import time
import traceback
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import meshtastic.serial_interface
import meshtastic.tcp_interface
from pubsub import pub

from places import nearby_place, valid_position
from radio_settings import SettingsEditor, SettingsError

HERE = os.path.dirname(os.path.abspath(__file__))
MAX_TEXT_BYTES = 200
BROADCAST = "^all"
ONLINE_WINDOW = 2 * 60 * 60
EXPLORER_FILES = {
    "/explorer": ("index.html", "text/html; charset=utf-8"),
    "/explorer/flight.css": ("flight.css", "text/css; charset=utf-8"),
    "/explorer/app.mjs": ("app.mjs", "text/javascript; charset=utf-8"),
    "/explorer/flight.mjs": ("flight.mjs", "text/javascript; charset=utf-8"),
    "/explorer/view.mjs": ("view.mjs", "text/javascript; charset=utf-8"),
    "/explorer/satellite.mjs": ("satellite.mjs", "text/javascript; charset=utf-8"),
    "/explorer/terrain-credits.txt": ("terrain-credits.txt", "text/plain; charset=utf-8"),
    "/explorer/world.relief": ("world.relief.gz", "application/octet-stream"),
    "/explorer/britain-ireland.relief": ("britain-ireland.relief.gz", "application/octet-stream"),
    "/explorer/yorkshire.relief": ("yorkshire.relief.gz", "application/octet-stream"),
    "/explorer/landmarks.json": ("landmarks.json.gz", "application/json"),
    "/explorer/satellite/north.webp": ("satellite/north.webp", "image/webp"),
    **{f"/explorer/satellite/{col}-{row}.webp": (f"satellite/{col}-{row}.webp", "image/webp")
       for col in range(6) for row in range(4)},
}

# Bind :me to the attached radio. Older logs can also contain other radios' traffic.
DIRECT_MESSAGES = """((direction='in' AND to_id=:me AND from_id NOT IN ('', '^all', :me))
                   OR (direction='out' AND from_id=:me AND to_id NOT IN ('', '^all', :me)))"""
DM_PEER = "CASE direction WHEN 'in' THEN from_id ELSE to_id END"

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, direction TEXT NOT NULL,
  from_id TEXT, from_name TEXT, to_id TEXT, channel INTEGER, text TEXT,
  snr REAL, rssi REAL, hops INTEGER, packet_id INTEGER, status TEXT,
  dm_read INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS nodes(
  node_id TEXT PRIMARY KEY, num INTEGER, long_name TEXT, short_name TEXT,
  hw_model TEXT, role TEXT, first_seen REAL, last_heard REAL, snr REAL,
  hops INTEGER, lat REAL, lon REAL, alt REAL, battery REAL, chan_util REAL,
  air_util REAL, via_mqtt INTEGER, packets INTEGER DEFAULT 0, updated REAL);
CREATE TABLE IF NOT EXISTS packets(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, from_id TEXT,
  to_id TEXT, portnum TEXT, channel INTEGER, snr REAL, rssi REAL,
  hops INTEGER, summary TEXT);
CREATE INDEX IF NOT EXISTS ix_packets_ts ON packets(ts);
CREATE INDEX IF NOT EXISTS ix_packets_from ON packets(from_id);
CREATE INDEX IF NOT EXISTS ix_messages_packet ON messages(packet_id);
CREATE INDEX IF NOT EXISTS ix_messages_to ON messages(to_id, from_id, id) WHERE direction='in';
CREATE INDEX IF NOT EXISTS ix_messages_from ON messages(from_id, to_id, id) WHERE direction='out';
"""

LOGIN_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Meshradar</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#050b06;color:#92fc62;font:15px Consolas,"DejaVu Sans Mono",monospace}
form{width:min(340px,90vw);border:1px solid #2f6a22;border-radius:6px;padding:22px;background:#071208}
h1{font:700 18px Bahnschrift,"Arial Narrow",sans-serif;letter-spacing:.12em;margin:0 0 6px}
p{color:#76c653;margin:0 0 14px;font-size:13px}.err{color:#f0412b}
input{width:100%;box-sizing:border-box;background:#030904;border:1px solid #2f6a22;color:#92fc62;font:inherit;font-size:16px;padding:10px;border-radius:4px}
input:focus{outline:2px solid #92fc62}
button{margin-top:12px;width:100%;padding:10px;border:0;border-radius:4px;background:#92fc62;color:#041005;font:700 14px Bahnschrift,sans-serif;letter-spacing:.1em;cursor:pointer}</style></head>
<body><form method="post" action="/login"><h1>MESHRADAR</h1><p>Enter the access key from the console's config.json.</p><!--err-->
<input type="hidden" name="next" value="/"><input type="password" name="key" autocomplete="current-password" autofocus aria-label="Access key"><button type="submit">Unlock</button></form></body></html>"""

NODE_COLS = ("num", "long_name", "short_name", "hw_model", "role", "last_heard",
             "snr", "hops", "lat", "lon", "alt", "battery", "chan_util",
             "air_util", "via_mqtt")


def num_to_id(num):
    if num is None:
        return None
    if num == 0xFFFFFFFF:
        return BROADCAST
    return "!%08x" % num


class Store:
    """Thread-safe wrapper round one SQLite connection."""

    def __init__(self, path):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if "dm_read" not in {r["name"] for r in self.db.execute("PRAGMA table_info(messages)")}:
                self.db.execute("ALTER TABLE messages ADD COLUMN dm_read INTEGER NOT NULL DEFAULT 1")

    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def x(self, sql, args=()):
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur.lastrowid

    def conversations(self, me):
        return self.q(f"""
            WITH threads AS (
                SELECT {DM_PEER} AS peer, MAX(id) AS latest,
                       SUM(CASE WHEN direction='in' AND dm_read=0 THEN 1 ELSE 0 END) AS unread
                FROM messages WHERE {DIRECT_MESSAGES} GROUP BY peer
            )
            SELECT t.peer, t.unread, m.id, m.ts, m.direction, m.text, m.from_name
            FROM threads t JOIN messages m ON m.id=t.latest ORDER BY m.id DESC
        """, {"me": me})

    def thread(self, me, peer, after):
        return self.q(f"SELECT * FROM messages WHERE {DIRECT_MESSAGES} AND {DM_PEER}=:peer"
                      " AND id>:after ORDER BY id", {"me": me, "peer": peer, "after": after})

    def upsert_node(self, node_id, bump=False, **fields):
        now = time.time()
        sets, args = [], []
        for col in NODE_COLS:
            val = fields.get(col)
            if val is None:
                continue
            if col == "last_heard":
                sets.append("last_heard=MAX(COALESCE(last_heard,0),?)")
            else:
                sets.append(col + "=?")
            args.append(val)
        if bump:
            sets.append("packets=COALESCE(packets,0)+1")
        sets.append("updated=?")
        args += [now, node_id]
        with self.lock:
            self.db.execute(
                "INSERT OR IGNORE INTO nodes(node_id, first_seen, updated) VALUES(?,?,?)",
                (node_id, now, now))
            self.db.execute("UPDATE nodes SET " + ", ".join(sets) + " WHERE node_id=?", args)
            self.db.commit()


class Radio:
    """Owns the radio connection, logs traffic, sends text."""

    def __init__(self, store, host=None, serial_port=None):
        self.store = store
        self.host = host
        self.serial_port = serial_port
        self.iface = None
        self.connected = False
        self.status = "starting"
        self.since = None
        self.last_rx = None
        self.me = {}
        self.channels = [{"index": 0, "name": "Primary (default)", "primary": True}]
        self.radio_cfg = {}
        pub.subscribe(self.on_packet, "meshtastic.receive")
        pub.subscribe(self.on_node, "meshtastic.node.updated")
        pub.subscribe(self.on_lost, "meshtastic.connection.lost")

    @property
    def target(self):
        return self.serial_port or self.host

    # ---- events from the meshtastic library -------------------------------
    def on_lost(self, interface=None):
        self.connected = False
        self.status = "connection lost, retrying"

    def on_node(self, node, interface=None):
        try:
            self.sync_node(node)
        except Exception:
            traceback.print_exc()

    def on_packet(self, packet, interface=None):
        try:
            self._on_packet(packet)
        except Exception:
            traceback.print_exc()

    def _on_packet(self, packet):
        d = packet.get("decoded") or {}
        port = d.get("portnum") or ("ENCRYPTED" if packet.get("encrypted") else "UNKNOWN")
        frm = packet.get("fromId") or num_to_id(packet.get("from"))
        to = packet.get("toId") or num_to_id(packet.get("to"))
        hops = None
        if isinstance(packet.get("hopStart"), int):
            hops = packet["hopStart"] - int(packet.get("hopLimit") or 0)
            if hops < 0:
                hops = None
        snr, rssi = packet.get("rxSnr"), packet.get("rxRssi")
        channel = int(packet.get("channel") or 0)
        ts = time.time()
        mine = bool(frm) and frm == self.me.get("id")
        if mine and port == "ADMIN_APP":
            return  # Local configuration replies are not mesh traffic.
        self.last_rx = ts

        self.store.x(
            "INSERT INTO packets(ts,from_id,to_id,portnum,channel,snr,rssi,hops,summary)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (ts, frm, to, port, channel, snr, rssi, hops, self.summarise(port, d)))

        if port == "ROUTING_APP" and d.get("requestId"):
            self.apply_ack(d.get("requestId"), frm, (d.get("routing") or {}).get("errorReason", "NONE"))

        if frm and not mine and frm != BROADCAST:
            self.store.upsert_node(frm, bump=True, last_heard=ts, snr=snr, hops=hops)

        if port == "TEXT_MESSAGE_APP" and not mine:
            self.store.x(
                "INSERT INTO messages(ts,direction,from_id,from_name,to_id,channel,text,snr,rssi,hops,packet_id,status,dm_read)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ts, "in", frm, self.node_name(frm), to, channel, d.get("text"),
                 snr, rssi, hops, packet.get("id"), "received", int(not frm or not to or to == BROADCAST)))

    def apply_ack(self, request_id, frm, reason):
        rows = self.store.q("SELECT id, to_id FROM messages WHERE packet_id=? AND direction='out'", (request_id,))
        for r in rows:
            if reason and reason != "NONE":
                status = "failed: " + reason
            elif r["to_id"] == BROADCAST:
                status = "heard by mesh"
            elif frm == r["to_id"]:
                status = "delivered"
            else:
                status = "relayed, not confirmed"
            self.store.x("UPDATE messages SET status=? WHERE id=? AND status NOT IN ('delivered')", (status, r["id"]))

    @staticmethod
    def summarise(port, d):
        try:
            if port == "TEXT_MESSAGE_APP":
                return (d.get("text") or "")[:120]
            if port == "POSITION_APP":
                p = d.get("position") or {}
                lat, lon = p.get("latitude"), p.get("longitude")
                if lat is not None and lon is not None and valid_position(lat, lon):
                    return f"{lat:.4f}, {lon:.4f}"
            if port == "NODEINFO_APP":
                u = d.get("user") or {}
                return "%s (%s) %s" % (u.get("longName", "?"), u.get("shortName", "?"), u.get("hwModel", ""))
            if port == "TELEMETRY_APP":
                t = d.get("telemetry") or {}
                m = t.get("deviceMetrics") or {}
                if m:
                    return "battery %s%%, channel use %s%%" % (
                        m.get("batteryLevel", "?"), round(m.get("channelUtilization", 0), 1))
                return ", ".join(k for k in t.keys() if k != "time")
            if port == "ROUTING_APP":
                return "ack: " + str((d.get("routing") or {}).get("errorReason", "NONE"))
        except Exception:
            pass
        return ""

    def node_name(self, node_id):
        rows = self.store.q("SELECT long_name FROM nodes WHERE node_id=?", (node_id,))
        return (rows[0]["long_name"] if rows and rows[0]["long_name"] else node_id)

    def sync_node(self, n):
        u = n.get("user") or {}
        nid = u.get("id") or num_to_id(n.get("num"))
        if not nid or nid == BROADCAST:
            return
        p = n.get("position") or {}
        lat, lon = p.get("latitude"), p.get("longitude")
        if lat is None or lon is None or not valid_position(lat, lon):
            lat = lon = None  # Keep the last complete, usable position.
        m = n.get("deviceMetrics") or {}
        self.store.upsert_node(
            nid, num=n.get("num"), long_name=u.get("longName"), short_name=u.get("shortName"),
            hw_model=u.get("hwModel"), role=u.get("role"), last_heard=n.get("lastHeard"),
            snr=n.get("snr"), hops=n.get("hopsAway"), lat=lat, lon=lon,
            alt=p.get("altitude"), battery=m.get("batteryLevel"), chan_util=m.get("channelUtilization"),
            air_util=m.get("airUtilTx"), via_mqtt=1 if n.get("viaMqtt") else None)

    @staticmethod
    def read_radio_cfg(iface):
        """Current LoRa and role readouts. tx_power 0 selects the radio default."""
        try:
            from meshtastic.protobuf import config_pb2
            lc = iface.localNode.localConfig
            L, D = config_pb2.Config.LoRaConfig, config_pb2.Config.DeviceConfig
            md = getattr(iface, "metadata", None)
            return {
                "region": L.RegionCode.Name(lc.lora.region),
                "preset": L.ModemPreset.Name(lc.lora.modem_preset),
                "tx_enabled": bool(lc.lora.tx_enabled),
                "tx_power_dbm": int(lc.lora.tx_power),
                "hop_limit": int(lc.lora.hop_limit),
                "rx_boosted_gain": bool(lc.lora.sx126x_rx_boosted_gain),
                "override_duty_cycle": bool(lc.lora.override_duty_cycle),
                "role": D.Role.Name(lc.device.role),
                "rebroadcast": D.RebroadcastMode.Name(lc.device.rebroadcast_mode),
                "firmware": getattr(md, "firmware_version", None) if md else None,
            }
        except Exception:
            traceback.print_exc()
            return {}

    def read_channels(self, iface):
        out = []
        try:
            for c in iface.localNode.channels or []:
                if int(c.role) == 0:
                    continue
                primary = int(c.role) == 1
                name = c.settings.name or ("Primary (default)" if primary else "Channel %d" % c.index)
                out.append({"index": int(c.index), "name": name, "primary": primary})
        except Exception:
            traceback.print_exc()
        return out or [{"index": 0, "name": "Primary (default)", "primary": True}]

    # ---- connection loop ---------------------------------------------------
    def run(self):
        while True:
            iface = None
            try:
                self.status = "connecting to %s" % self.target
                if self.serial_port:
                    iface = meshtastic.serial_interface.SerialInterface(self.serial_port)
                else:
                    iface = meshtastic.tcp_interface.TCPInterface(self.host)
                self.iface = iface
                info = iface.getMyNodeInfo() or {}
                u = info.get("user") or {}
                self.me = {"id": u.get("id") or num_to_id(info.get("num")), "long": u.get("longName"),
                           "short": u.get("shortName"), "num": info.get("num")}
                self.channels = self.read_channels(iface)
                self.radio_cfg = self.read_radio_cfg(iface)
                for n in list((iface.nodes or {}).values()):
                    self.sync_node(n)
                self.connected = True
                self.since = time.time()
                self.status = "connected"
                tick = 0
                while self.connected:
                    time.sleep(1)
                    tick += 1
                    if tick % 60 == 0:
                        self.radio_cfg = self.read_radio_cfg(iface) or self.radio_cfg
                        for n in list((iface.nodes or {}).values()):
                            self.sync_node(n)
                        iface.sendHeartbeat()
            except Exception as exc:
                self.status = "error: %s" % exc
            finally:
                self.connected = False
                self.iface = None
                try:
                    if iface:
                        iface.close()
                except Exception:
                    pass
            time.sleep(15)

    # ---- sending -----------------------------------------------------------
    def send(self, text, to=BROADCAST, channel=0):
        iface = self.iface
        if not self.connected or iface is None:
            raise RuntimeError("radio not connected")
        text = (text or "").strip()
        if not text:
            raise ValueError("empty message")
        if len(text.encode("utf-8")) > MAX_TEXT_BYTES:
            raise ValueError("message too long (limit %d bytes)" % MAX_TEXT_BYTES)
        to = to or BROADCAST
        row = self.store.x(
            "INSERT INTO messages(ts,direction,from_id,from_name,to_id,channel,text,status)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (time.time(), "out", self.me.get("id"), self.me.get("long"), to, int(channel), text, "sending"))
        try:
            pkt = iface.sendText(text, destinationId=to, wantAck=True, channelIndex=int(channel))
        except Exception as exc:
            self.store.x("UPDATE messages SET status=? WHERE id=?", ("failed: %s" % exc, row))
            raise
        self.store.x("UPDATE messages SET packet_id=? WHERE id=?", (pkt.id, row))
        self.store.x("UPDATE messages SET status='sent' WHERE id=? AND status='sending'", (row,))
        return row


# ---- local web server ------------------------------------------------------
class App:
    def __init__(self, store, radio, bind, port, home=None, key=None, hosts=()):
        self.store, self.radio, self.bind, self.port, self.home = store, radio, bind, port, home
        self.key = key or None
        self.allowed_hosts = {"127.0.0.1", "localhost", bind} | set(hosts or ())
        self.settings = SettingsEditor(radio)


def make_handler(app):
    store, radio = app.store, app.radio

    class Handler(BaseHTTPRequestHandler):
        server_version = "MeshConsole/1.0"

        def log_message(self, *args):
            pass

        # Access rules:
        #  - direct requests from this machine (loopback, no proxy headers): Host must be a local name
        #  - everything else (LAN, Tailscale, or via a reverse proxy): needs the access key, as the
        #    "mk" cookie (set by /login) or an X-Mesh-Key header. With no key configured, only hosts
        #    listed in allowed_hosts get in.
        #  - POSTs must be same-origin.
        def is_local(self):
            if self.client_address[0] not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
                return False
            return not (self.headers.get("X-Forwarded-For") or self.headers.get("Forwarded"))

        def host_ok(self):
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            return host in app.allowed_hosts

        def origin_ok(self):
            origin = self.headers.get("Origin")
            if origin is None:
                return True
            return origin != "null" and (urlparse(origin).netloc or "") == (self.headers.get("Host") or "")

        def key_ok(self):
            if not app.key:
                return False
            supplied = self.headers.get("X-Mesh-Key") or ""
            if not supplied:
                try:
                    jar = SimpleCookie(self.headers.get("Cookie") or "")
                    supplied = jar["mk"].value if "mk" in jar else ""
                except Exception:
                    supplied = ""
            return bool(supplied) and hmac.compare_digest(supplied.encode("utf-8"), app.key.encode("utf-8"))

        def access(self):
            if self.is_local() or not app.key:
                return "ok" if self.host_ok() else "forbidden"
            return "ok" if self.key_ok() else "login"

        def do_login(self):
            if not app.key:
                return self.send_json({"error": "no access key is configured"}, 404)
            target = "/"
            try:
                length = min(max(int(self.headers.get("Content-Length") or 0), 0), 2048)
                form = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
                supplied = (form.get("key") or [""])[0]
                requested = (form.get("next") or ["/"])[0]
                if requested in ("/settings", "/explorer"):
                    target = requested
            except Exception:
                supplied = ""
            if supplied and hmac.compare_digest(supplied.encode("utf-8"), app.key.encode("utf-8")):
                secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
                cookie = "mk=%s; Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict%s" % (app.key, secure)
                return self.send_body(b"", "text/plain", 303, {"Location": target, "Set-Cookie": cookie})
            time.sleep(1)
            page = LOGIN_PAGE.replace('name="next" value="/"', f'name="next" value="{target}"')
            page = page.replace("<!--err-->", '<p class="err">That key is not right.</p>')
            return self.send_body(page.encode("utf-8"), "text/html; charset=utf-8", 401)

        def send_body(self, body, ctype, code=200, extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in {"Cache-Control": "no-store", **(extra or {})}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, obj, code=200):
            self.send_body(json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8", code)

        def send_csv(self, name, rows):
            buf = io.StringIO()
            if rows:
                w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
                w.writeheader()
                w.writerows(rows)
            self.send_body(buf.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8",
                           extra={"Content-Disposition": 'attachment; filename="%s"' % name})

        def do_GET(self):
            url = urlparse(self.path)
            if url.path == "/explorer/":
                return self.send_body(b"", "text/plain", 303, {"Location": "/explorer"})
            gate = self.access()
            if gate == "forbidden":
                return self.send_json({"error": "forbidden"}, 403)
            if gate == "login":
                if url.path in ("/", "/index.html", "/settings", "/explorer"):
                    page = LOGIN_PAGE
                    if url.path in ("/settings", "/explorer"):
                        page = page.replace('name="next" value="/"', f'name="next" value="{url.path}"')
                    return self.send_body(page.encode("utf-8"), "text/html; charset=utf-8")
                return self.send_json({"error": "access key required"}, 401)
            if url.path == "/logout":
                return self.send_body(b"", "text/plain", 303,
                                      {"Location": "/", "Set-Cookie": "mk=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"})
            qs = parse_qs(url.query)

            def arg(name, default=0):
                try:
                    return int(qs.get(name, [default])[0])
                except ValueError:
                    return default

            path = url.path
            if path in EXPLORER_FILES:
                file_name, content_type = EXPLORER_FILES[path]
                try:
                    with open(os.path.join(HERE, "explorer", file_name), "rb") as fh:
                        payload = fh.read()
                except FileNotFoundError:
                    return self.send_json({"error": "Explorer asset unavailable."}, 404)
                extra = {}
                if file_name.endswith(".webp"):
                    extra = {"Cache-Control": "private, max-age=86400"}
                elif file_name.endswith(".gz"):
                    extra = {"Cache-Control": "private, max-age=86400", "Vary": "Accept-Encoding"}
                    accepted = (self.headers.get("Accept-Encoding") or "").lower().split(",")
                    if any(coding.strip() == "gzip" for coding in accepted):
                        extra["Content-Encoding"] = "gzip"
                    else:
                        payload = gzip.decompress(payload)
                return self.send_body(payload, content_type, extra=extra)
            if path in ("/settings", "/api/settings"):
                if not self.is_local() and not self.key_ok():
                    return self.send_json({"error": "A console access key is required for radio settings."}, 403)
                if path == "/settings":
                    with open(os.path.join(HERE, "radio-settings.html"), "rb") as fh:
                        return self.send_body(fh.read(), "text/html; charset=utf-8")
                try:
                    return self.send_json(app.settings.get(qs.get("section", [None])[0], qs.get("operation", [None])[0]))
                except SettingsError as exc:
                    return self.send_json({"error": str(exc)}, exc.status)
                except (OSError, RuntimeError):
                    return self.send_json({"error": "Radio connection unavailable."}, 503)
            if path in ("/", "/index.html"):
                with open(os.path.join(HERE, "index.html"), "rb") as fh:
                    return self.send_body(fh.read(), "text/html; charset=utf-8")
            if path == "/skin.jpg":
                skin = os.path.join(HERE, "skin.jpg")
                if os.path.exists(skin):
                    with open(skin, "rb") as fh:
                        return self.send_body(fh.read(), "image/jpeg")
                return self.send_json({"error": "not found"}, 404)
            if path == "/api/state":
                now = time.time()
                me = radio.me.get("id")
                counts = store.q("SELECT (SELECT COUNT(*) FROM nodes) AS nodes,"
                                 " (SELECT COUNT(*) FROM messages) AS messages,"
                                 " (SELECT COUNT(*) FROM packets) AS packets,"
                                 " (SELECT COUNT(*) FROM nodes WHERE node_id<>? AND last_heard BETWEEN ? AND ?) + 1 AS online",
                                 (me, now - ONLINE_WINDOW, now))[0]
                if not radio.connected or not me:
                    counts["online"] = None
                return self.send_json({
                    "connected": radio.connected, "status": radio.status, "target": radio.target,
                    "me": radio.me, "channels": radio.channels, "since": radio.since,
                    "last_rx": radio.last_rx, "counts": counts, "home": app.home,
                    "max_bytes": MAX_TEXT_BYTES, "radio": radio.radio_cfg, "now": now})
            if path == "/api/nodes":
                rows = store.q("SELECT * FROM nodes ORDER BY COALESCE(last_heard,0) DESC, long_name")
                for node in rows:
                    node["location"] = nearby_place(node["lat"], node["lon"])
                return self.send_json(rows)
            if path == "/api/messages":
                after = arg("after", -1)
                if after >= 0:
                    rows = store.q("SELECT * FROM messages WHERE id>? ORDER BY id LIMIT 500", (after,))
                else:
                    rows = store.q("SELECT * FROM (SELECT * FROM messages ORDER BY id DESC LIMIT ?)"
                                   " ORDER BY id", (min(max(arg("last", 300), 1), 2000),))
                updates = store.q("SELECT id, status FROM messages WHERE direction='out'"
                                  " ORDER BY id DESC LIMIT 30")
                me = radio.me.get("id")
                result = {"messages": rows, "updates": updates, "owner": me,
                          "conversations": store.conversations(me)}
                if "peer" in qs:
                    result["thread"] = store.thread(me, qs["peer"][0], arg("thread_after"))
                return self.send_json(result)
            if path == "/api/packets":
                return self.send_json(store.q(
                    "SELECT p.*, n.long_name AS from_name FROM packets p"
                    " LEFT JOIN nodes n ON n.node_id=p.from_id ORDER BY p.id DESC LIMIT ?",
                    (min(max(arg("limit", 200), 1), 2000),)))
            if path in ("/export/messages.csv", "/export/my-messages.csv"):
                sql = ("SELECT datetime(ts,'unixepoch','localtime') AS time, direction, from_id, from_name,"
                       " to_id, channel, text, snr, rssi, hops, status FROM messages")
                if path == "/export/my-messages.csv":
                    return self.send_csv("mesh-my-messages.csv", store.q(
                        f"{sql} WHERE {DIRECT_MESSAGES} ORDER BY id", {"me": radio.me.get("id")}))
                return self.send_csv("mesh-messages.csv", store.q(sql + " ORDER BY id"))
            if path == "/export/nodes.csv":
                rows = store.q(
                    "SELECT node_id, long_name, short_name, hw_model, role,"
                    " datetime(first_seen,'unixepoch','localtime') AS first_seen,"
                    " datetime(last_heard,'unixepoch','localtime') AS last_heard,"
                    " snr, hops, lat, lon, alt, battery, chan_util, air_util, packets"
                    " FROM nodes ORDER BY COALESCE(last_heard,0) DESC")
                for node in rows:
                    node["location"] = nearby_place(node["lat"], node["lon"])
                return self.send_csv("mesh-nodes.csv", rows)
            if path == "/export/packets.csv":
                return self.send_csv("mesh-packets.csv", store.q(
                    "SELECT datetime(ts,'unixepoch','localtime') AS time, from_id, to_id, portnum,"
                    " channel, snr, rssi, hops, summary FROM packets ORDER BY id"))
            return self.send_json({"error": "not found"}, 404)

        def do_POST(self):
            path = urlparse(self.path).path
            if not self.origin_ok():
                return self.send_json({"error": "cross-site request refused"}, 403)
            if path == "/login":
                return self.do_login()
            gate = self.access()
            if gate != "ok":
                return self.send_json({"error": "access key required" if gate == "login" else "forbidden"},
                                      401 if gate == "login" else 403)
            if path not in ("/api/send", "/api/read", "/api/settings"):
                return self.send_json({"error": "not found"}, 404)
            if path == "/api/settings" and not self.is_local() and not self.key_ok():
                return self.send_json({"error": "A console access key is required for radio settings."}, 403)
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                return self.send_json({"error": "send JSON"}, 415)
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0 or length > 4096:
                    raise ValueError("bad request size")
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(data, dict):
                    return self.send_json({"error": "expected a JSON object"}, 400)
                if path == "/api/settings":
                    result = app.settings.save(data)
                    return self.send_json(result, 202 if result["status"] == "pending" else 200)
                if path == "/api/read":
                    me, peer, through = radio.me.get("id"), data.get("peer"), data.get("through")
                    if not me or data.get("owner") != me:
                        return self.send_json({"error": "radio identity changed"}, 409)
                    if (not isinstance(peer, str) or peer in ("", BROADCAST, me)
                            or type(through) is not int or not 0 < through < 2**63):
                        raise ValueError("invalid conversation or message ID")
                    store.x("UPDATE messages SET dm_read=1 WHERE direction='in' AND to_id=? AND from_id=?"
                            " AND dm_read=0 AND id<=?", (me, peer, through))
                    return self.send_json({"owner": me, "conversations": store.conversations(me)})
                row = radio.send(data.get("text"), data.get("to") or BROADCAST, int(data.get("channel") or 0))
                return self.send_json({"ok": True, "id": row})
            except SettingsError as exc:
                return self.send_json({"error": str(exc)}, exc.status)
            except RuntimeError as exc:
                if path == "/api/settings":
                    return self.send_json({"error": "Radio connection unavailable."}, 503)
                return self.send_json({"ok": False, "error": str(exc)}, 400)
            except ValueError as exc:
                return self.send_json({"ok": False, "error": str(exc)}, 400)
            except Exception as exc:
                if path == "/api/settings":
                    return self.send_json({"error": "The radio could not complete the settings request."}, 503)
                traceback.print_exc()
                return self.send_json({"ok": False, "error": str(exc)}, 500)

    return Handler


def load_config(path=None):
    path = path or os.environ.get("MESHRADAR_CONFIG") or os.path.join(HERE, "config.json")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    return {}


def main():
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--config")
    cfg = load_config(pre.parse_known_args()[0].config)
    ap = argparse.ArgumentParser(description="Mesh Console")
    ap.add_argument("--host", default=cfg.get("radio_host", "192.168.0.8"), help="radio IP or hostname")
    ap.add_argument("--serial", default=cfg.get("radio_serial"), help="use a serial port instead, e.g. COM9")
    ap.add_argument("--listen", default=cfg.get("listen", "127.0.0.1"), help="address the web page binds to")
    ap.add_argument("--port", type=int, default=int(cfg.get("port", 8791)), help="web page port")
    ap.add_argument("--db", default=cfg.get("db", os.path.join(HERE, "mesh.db")))
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--config", help="path to config.json (default: next to this file, or $MESHRADAR_CONFIG)")
    args = ap.parse_args()

    store = Store(args.db)
    radio = Radio(store, host=args.host, serial_port=args.serial)
    threading.Thread(target=radio.run, name="radio", daemon=True).start()

    app = App(store, radio, args.listen, args.port, home=cfg.get("home"),
              key=cfg.get("access_key"), hosts=cfg.get("allowed_hosts") or [])
    server = ThreadingHTTPServer((args.listen, args.port), make_handler(app))
    server.daemon_threads = True
    url = "http://%s:%d/" % ("127.0.0.1" if args.listen in ("0.0.0.0", "") else args.listen, args.port)
    print("Mesh Console on %s  (radio: %s, log: %s)" % (url, radio.target, args.db), flush=True)
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
