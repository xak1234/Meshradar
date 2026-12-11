"""Read and write the attached radio's settings through its existing local API connection."""

import hashlib
import hmac
import json
import secrets
import threading
import time

from google.protobuf.wrappers_pb2 import StringValue
from meshtastic.protobuf import admin_pb2, config_pb2, mesh_pb2, module_config_pb2, portnums_pb2

from settings_model import Section, apply_patch, describe, editable, field_value

Admin = admin_pb2.AdminMessage


class SettingsError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def sections(iface):
    local = iface.localNode
    metadata = getattr(iface, "metadata", None)
    excluded = getattr(metadata, "excluded_modules", 0)
    result = {}

    def add(key, group, name, get, argument, response, put, member=""):
        result[key] = Section(key, group, name, get, argument, response, put, member)

    add("owner", "Radio", "Owner", "get_owner_request", True, "get_owner_response", "set_owner")
    for prefix, category, proto, cache, get, put, enum in (
        ("radio", "Radio", config_pb2.Config, local.localConfig, "get_config", "set_config", Admin.ConfigType),
        ("module", "Modules", module_config_pb2.ModuleConfig, local.moduleConfig,
         "get_module_config", "set_module_config", Admin.ModuleConfigType),
    ):
        for f in proto.DESCRIPTOR.fields:
            if f.name not in cache.DESCRIPTOR.fields_by_name:
                continue  # Session keys and the separate device UI are not normal config sections.
            value = f.number - 1
            entry = enum.DESCRIPTOR.values_by_number.get(value)
            if entry is None:
                continue
            bit = mesh_pb2.ExcludedModules.DESCRIPTOR.values_by_name.get(entry.name)
            if bit and excluded & bit.number:
                continue
            if f.name in ("traffic_management", "tak") and not cache.HasField(f.name):
                # These newer sections are also present in SDKs for firmware without their handlers.
                continue
            name = {"lora": "LoRa", "mqtt": "MQTT", "statusmessage": "Status message",
                    "paxcounter": "Paxcounter", "tak": "TAK"}.get(f.name, f.name.replace("_", " ").capitalize())
            add(prefix + "." + f.name, category, name, get + "_request", value,
                get + "_response", put, f.name)
    for channel in local.channels or []:
        i = channel.index
        add(f"channel.{i}", "Channels", f"Channel {i}", "get_channel_request", i + 1,
            "get_channel_response", "set_channel")
    add("ui", "Radio", "Device UI", "get_ui_config_request", True, "get_ui_config_response", "store_ui_config")
    add("fixed", "Radio", "Fixed coordinates", "get_config_request", Admin.POSITION_CONFIG,
        "get_config_response", "set_fixed_position")
    if "module.canned_message" in result:
        add("canned", "Modules", "Canned message text", "get_canned_message_module_messages_request", True,
            "get_canned_message_module_messages_response", "set_canned_message_module_messages")
    if "module.external_notification" in result:
        add("ringtone", "Modules", "Notification ringtone", "get_ringtone_request", True, "get_ringtone_response",
            "set_ringtone_message")
    return result


def radio_read(iface, section, timeout=4):
    """Read a fresh local Admin response. Neither the URL nor the client selects a destination."""
    request = Admin()
    setattr(request, section.get, section.argument)
    node_num = iface.myInfo.my_node_num
    event = threading.Event()
    answer = []

    def received(packet):
        if packet.get("from") != node_num:
            return
        decoded = packet.get("decoded") or {}
        if decoded.get("portnum") == "ADMIN_APP":
            reply = Admin.FromString(decoded["payload"])
            if reply.WhichOneof("payload_variant") == section.response:
                answer.append(reply)
        event.set()

    sent = iface.sendData(request, destinationId=node_num, portNum=portnums_pb2.PortNum.ADMIN_APP,
                          wantAck=True, wantResponse=True, onResponse=received, hopLimit=0, pkiEncrypted=True)
    if not event.wait(timeout):
        iface.responseHandlers.pop(sent.id, None)
        raise SettingsError(503, "The radio did not answer the settings request. Reconnect and try again.")
    if not answer:
        raise SettingsError(422, "The radio rejected this settings request.")
    reply = answer[0]
    body = getattr(reply, section.response)
    if section.key == "fixed":
        position = (iface.getMyNodeInfo() or {}).get("position") or {}
        snapshot = mesh_pb2.Position()
        if position.get("latitudeI") is not None:
            snapshot.latitude_i = position["latitudeI"]
        if position.get("longitudeI") is not None:
            snapshot.longitude_i = position["longitudeI"]
        if position.get("altitude") is not None:
            snapshot.altitude = position["altitude"]
        return snapshot, reply.session_passkey, bool(body.position.fixed_position)
    if section.member:
        if body.WhichOneof("payload_variant") != section.member:
            raise SettingsError(422, "This firmware does not implement this section.")
        body = getattr(body, section.member)
    if section.group == "Channels" and body.index != section.argument - 1:
        raise SettingsError(409, "The radio returned a different channel.")
    if isinstance(body, str):
        body = StringValue(value=body)
    return body, reply.session_passkey, None


def send_setting(iface, section, proposed, passkey, on_rejected):
    packet = Admin(session_passkey=passkey)
    if section.member:
        getattr(getattr(packet, section.put), section.member).CopyFrom(proposed)
    elif isinstance(proposed, StringValue):
        setattr(packet, section.put, proposed.value)
    else:
        getattr(packet, section.put).CopyFrom(proposed)
    if packet.ByteSize() > mesh_pb2.Constants.DATA_PAYLOAD_LEN:
        raise ValueError("This section exceeds the radio's maximum admin packet size")
    node_num = iface.myInfo.my_node_num

    def onAckNak(response):
        if response.get("from") == node_num:
            reason = (response.get("decoded", {}).get("routing") or {}).get("errorReason")
            if reason and reason != "NONE":
                on_rejected.set()

    return iface.sendData(packet, destinationId=node_num, portNum=portnums_pb2.PortNum.ADMIN_APP,
                          wantAck=True, wantResponse=False, onResponse=onAckNak, hopLimit=0, pkiEncrypted=True)


class SettingsEditor:
    def __init__(self, radio):
        self.radio = radio
        self.lock = threading.Lock()
        self.secret = secrets.token_bytes(32)
        self.last = None

    def _iface(self):
        iface = self.radio.iface
        if not self.radio.connected or iface is None or not iface.myInfo:
            raise SettingsError(503, "Radio disconnected. Settings will be available when it reconnects.")
        return iface

    def _section(self, iface, key):
        section = sections(iface).get(key) if isinstance(key, str) else None
        if section is None:
            raise SettingsError(404, "This setting group is unavailable on the attached radio.")
        return section

    def _digest(self, data):
        return hmac.new(self.secret, data, hashlib.sha256).hexdigest()

    def _revision(self, iface, section, message, fixed):
        prefix = f"{iface.myInfo.my_node_num}/{section.key}/{fixed}/".encode()
        return self._digest(prefix + message.SerializeToString(deterministic=True))

    def _values(self, section, message, keys):
        return {key: self._digest(json.dumps(field_value(parent, field), sort_keys=True).encode())
                for key, field, parent in editable(section, message) if key in keys}

    def _refresh(self, iface, section, body):
        if self.radio.iface is not iface:
            return
        if section.member:
            cache = iface.localNode.localConfig if section.group == "Radio" else iface.localNode.moduleConfig
            getattr(cache, section.member).CopyFrom(body)
            if section.key in ("radio.lora", "radio.device"):
                self.radio.radio_cfg = self.radio.read_radio_cfg(iface)
        elif section.group == "Channels":
            iface.localNode.channels[body.index].CopyFrom(body)
            self.radio.channels = self.radio.read_channels(iface)
        elif section.key == "owner":
            self.radio.me = {**self.radio.me, "long": body.long_name, "short": body.short_name}

    def get(self, key=None, operation=None):
        with self.lock:
            if operation is not None:
                if not self.last or self.last["id"] != operation:
                    raise SettingsError(404, "This settings operation is no longer available.")
                return dict(self.last)
            iface = self._iface()
            if key is None:
                return {"sections": [{"key": s.key, "group": s.group, "title": s.title} for s in sections(iface).values()],
                        "name": self.radio.me.get("long"), "firmware": self.radio.radio_cfg.get("firmware"),
                        "bench_active": self.radio.radio_cfg.get("override_duty_cycle", False),
                        "operation": dict(self.last) if self.last else None}
            section = self._section(iface, key)
            body, _, fixed = radio_read(iface, section)
            self._refresh(iface, section, body)
            return {"key": key, "revision": self._revision(iface, section, body, fixed),
                    "fields": describe(section, body), "fixed_enabled": fixed}

    def save(self, data):
        with self.lock:
            iface = self._iface()
            section = self._section(iface, data.get("section"))
            if self.last and self.last["status"] == "pending":
                raise SettingsError(409, "A settings write is awaiting readback from the radio.")
            body, passkey, fixed = radio_read(iface, section)
            if self._revision(iface, section, body, fixed) != data.get("revision"):
                raise SettingsError(409, "These settings changed. Reload this group before saving.")
            changes = data.get("changes")
            proposed = apply_patch(section, body, changes, data.get("bench") is True)
            if section.key == "fixed" and not (proposed.HasField("latitude_i") and proposed.HasField("longitude_i")):
                raise ValueError("Set both latitude and longitude to enable a fixed position")
            expected = self._values(section, proposed, changes)
            if expected == self._values(section, body, changes) and (fixed is not False):
                return {"status": "verified", "section": section.key, "message": "The radio already has these values."}
            if self._iface() is not iface:
                raise SettingsError(409, "The radio has reconnected. Reload this group before saving.")
            rejected = threading.Event()
            sent = send_setting(iface, section, proposed, passkey, rejected)
            operation = {"id": secrets.token_hex(12), "section": section.key, "status": "pending",
                         "message": "Sent to the radio. Waiting for readback."}
            self.last = operation
            threading.Thread(target=self._verify, daemon=True,
                             args=(dict(operation), iface, sent.id, section, expected, rejected)).start()
            return dict(operation)

    def _verify(self, operation, original, packet_id, section, expected, rejected):
        status, detail = "unverified", "Sent, but the radio did not confirm the change. Check its connection and reload."
        owner = original.myInfo.my_node_num
        deadline = time.monotonic() + 70
        mismatches = []
        ui_restarted = False
        position_refreshed = False
        try:
            while time.monotonic() < deadline:
                time.sleep(1)
                if rejected.is_set():
                    status, detail = "rejected", "The firmware rejected the write."
                    break
                try:
                    with self.lock:
                        iface = self._iface()
                        if iface.myInfo.my_node_num != owner:
                            break
                        body, _, fixed = radio_read(iface, section, timeout=2)
                        actual = self._values(section, body, expected)
                        mismatches = [key for key in expected if actual.get(key) != expected[key]]
                        self._refresh(iface, section, body)
                        if not mismatches and fixed is not False:
                            status, detail = "verified", "Saved and verified on the radio."
                            break
                        if section.key == "fixed" and fixed and not position_refreshed:
                            # Coordinates arrive in the node database stream when the client connects.
                            position_refreshed = True
                            self.radio.on_lost(interface=iface)
                        if section.key == "ui" and not ui_restarted:
                            # This firmware reads its saved DeviceUIConfig file on boot.
                            ui_restarted = True
                            iface.sendData(Admin(reboot_seconds=2), destinationId=owner,
                                           portNum=portnums_pb2.PortNum.ADMIN_APP, wantAck=False,
                                           wantResponse=False, hopLimit=0, pkiEncrypted=True)
                except (SettingsError, OSError, RuntimeError):
                    continue
            if status == "unverified" and mismatches:
                detail = "The radio returned different values for " + ", ".join(mismatches) + ". Reload to see them."
        finally:
            original.responseHandlers.pop(packet_id, None)
            with self.lock:
                self.last = {**operation, "status": status, "message": detail}
