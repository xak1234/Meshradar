"""Exercise the console over loopback with an in-memory log and no radio connection."""

import gzip
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from mesh_console import App, Radio, Store, make_handler
from places import nearby_place

ME = "!00000001"
A = "!00000002"
B = "!00000003"


class ConsoleTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.radio = Radio(self.store)
        self.radio.me = {"id": ME}
        self.radio.connected = True
        self.app = App(self.store, self.radio, "127.0.0.1", 0)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.app))
        self.worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.worker.join()
        self.store.db.close()

    def get(self, path):
        with urlopen(self.url + path, timeout=5) as response:
            return json.load(response)

    def receive(self, sender, to, text):
        self.radio.on_packet({"fromId": sender, "toId": to,
                              "decoded": {"portnum": "TEXT_MESSAGE_APP", "text": text}})

    def test_explorer_page_assets_and_access(self):
        with urlopen(self.url + "/explorer", timeout=5) as response:
            self.assertIn(b'id="autoTour"', response.read())
        with urlopen(self.url + "/explorer/flight.mjs", timeout=5) as response:
            self.assertEqual(response.headers.get_content_type(), "text/javascript")
        request = Request(self.url + "/explorer/britain-ireland.relief", headers={"Accept-Encoding": "gzip"})
        with urlopen(request, timeout=5) as response:
            self.assertEqual(response.headers["Content-Encoding"], "gzip")
            self.assertEqual(gzip.decompress(response.read())[:4], b"MRF1")
        with urlopen(self.url + "/explorer/landmarks.json", timeout=5) as response:
            self.assertIsNone(response.headers.get("Content-Encoding"))
            self.assertTrue(json.load(response))
        self.app.key = "test-console-key"
        headers = {"X-Forwarded-For": "192.0.2.9"}
        with urlopen(Request(self.url + "/explorer", headers=headers), timeout=5) as response:
            self.assertIn(b'name="next" value="/explorer"', response.read())
        with self.assertRaises(HTTPError) as caught:
            urlopen(Request(self.url + "/explorer/app.mjs", headers=headers), timeout=5)
        self.assertEqual(caught.exception.code, 401)

    def test_satellite_maps_follow_console_access_and_bounds(self):
        self.app.key = "test-console-key"
        headers = {"X-Forwarded-For": "192.0.2.9"}
        for name in ("north", "2-1"):
            url = self.url + f"/explorer/satellite/{name}.webp"
            with self.assertRaises(HTTPError) as caught:
                urlopen(Request(url, headers=headers), timeout=5)
            self.assertEqual(caught.exception.code, 401)
            with urlopen(Request(url, headers={**headers, "X-Mesh-Key": self.app.key}), timeout=5) as response:
                self.assertEqual(response.headers.get_content_type(), "image/webp")
                self.assertIn("private", response.headers["Cache-Control"])
                self.assertEqual(response.read()[8:12], b"WEBP")
        with self.assertRaises(HTTPError) as caught:
            urlopen(self.url + "/explorer/satellite/6-0.webp", timeout=5)
        self.assertEqual(caught.exception.code, 404)

    def test_personal_history_and_unread_receipts(self):
        self.receive(A, ME, "First private message")
        first = self.get("/api/messages")["messages"][0]["id"]
        self.receive(A, ME, "Second private message")
        self.receive(B, ME, "A different conversation")
        self.receive(A, B, "Overheard traffic")
        self.receive(A, "^all", "Public traffic")
        self.store.x("INSERT INTO messages(ts,direction,from_id,to_id,text) VALUES(0,'out',?,?,?)",
                     (ME, A, "My reply"))
        with self.store.db:
            self.store.db.executemany(
                "INSERT INTO messages(ts,direction,from_id,to_id,text) VALUES(0,'in',?,'^all','Later broadcast')",
                [(A,)] * 501)

        data = self.get("/api/messages?last=500&peer=" + A)
        self.assertEqual(len(data["messages"]), 500)
        self.assertEqual([m["text"] for m in data["thread"]],
                         ["First private message", "Second private message", "My reply"])
        self.assertEqual({c["peer"]: c["unread"] for c in data["conversations"]}, {A: 2, B: 1})
        request = Request(self.url + "/api/read", method="POST", headers={"Content-Type": "application/json"},
                          data=json.dumps({"owner": ME, "peer": A, "through": first}).encode("utf-8"))
        for _ in range(2):  # Reading the same snapshot twice must leave the newer message unread.
            with urlopen(request, timeout=5) as response:
                counts = {c["peer"]: c["unread"] for c in json.load(response)["conversations"]}
                self.assertEqual(counts, {A: 1, B: 1})
        with urlopen(self.url + "/export/my-messages.csv", timeout=5) as response:
            export = response.read().decode("utf-8-sig")
        self.assertIn("My reply", export)
        self.assertNotIn("Overheard traffic", export)
        self.assertNotIn("broadcast", export.lower())
        self.radio.me = {}
        self.assertEqual(self.get("/api/messages?peer=" + A)["thread"], [])
        self.assertEqual(self.get("/api/messages")["conversations"], [])

    def test_online_and_location(self):
        now = time.time()
        self.store.upsert_node(ME, last_heard=now - 30)
        self.store.upsert_node(A, last_heard=now - 7100, lat=53.8008, lon=-1.5491)
        self.store.upsert_node(B, last_heard=now - 7300)
        self.radio.sync_node({"user": {"id": A}, "position": {"latitude": 55}})
        self.radio.sync_node({"user": {"id": A}, "position": {"latitude": 0, "longitude": 0}})
        self.assertEqual(self.get("/api/state")["counts"]["online"], 2)
        nodes = {n["node_id"]: n for n in self.get("/api/nodes")}
        self.assertEqual(nodes[A]["location"], "Leeds, GB")
        self.assertIsNone(nodes[B]["location"])
        self.assertIsNone(nearby_place(0, 0))
        self.assertIsNone(nearby_place(0, -140))
        self.radio.connected = False
        self.assertIsNone(self.get("/api/state")["counts"]["online"])

    def test_existing_log_upgrade_and_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mesh.db"
            old = sqlite3.connect(path)
            old.execute("CREATE TABLE messages(id INTEGER PRIMARY KEY, ts REAL, direction TEXT,"
                        " from_id TEXT, from_name TEXT, to_id TEXT, text TEXT, packet_id INTEGER)")
            old.execute("INSERT INTO messages(ts,direction,from_id,to_id,text) VALUES(1,'in',?,?,'Old')", (A, ME))
            old.commit()
            old.close()
            store = Store(path)
            self.assertEqual(store.conversations(ME)[0]["unread"], 0)
            store.x("INSERT INTO messages(ts,direction,from_id,to_id,text,dm_read) VALUES(2,'in',?,?,'New',0)",
                    (A, ME))
            store.db.close()
            reopened = Store(path)
            self.assertEqual(reopened.conversations(ME)[0]["unread"], 1)
            reopened.db.close()


if __name__ == "__main__":
    unittest.main()
