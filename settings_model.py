"""Describe and edit Meshtastic settings without reconstructing untouched fields."""

import base64
import binascii
import ipaddress
import math
from dataclasses import dataclass

from google.protobuf.descriptor import FieldDescriptor as Field
from google.protobuf.json_format import MessageToDict, ParseDict, ParseError
from google.protobuf.message import Message


@dataclass(frozen=True)
class Section:
    key: str
    group: str
    title: str
    get: str
    argument: int | bool
    response: str
    put: str
    member: str = ""


SECRET = {"psk", "wifi_psk", "password", "fixed_pin", "pin_code", "private_key", "public_key", "admin_key"}
OWNER = {"long_name", "short_name", "is_licensed", "is_unmessagable"}
POSITION = {"latitude_i", "longitude_i", "altitude"}
WIDE = {Field.TYPE_INT64, Field.TYPE_UINT64, Field.TYPE_SINT64, Field.TYPE_FIXED64, Field.TYPE_SFIXED64}
FLOAT = {Field.TYPE_FLOAT, Field.TYPE_DOUBLE}
IP_FIELDS = {"ipv4_config.ip", "ipv4_config.gateway", "ipv4_config.subnet", "ipv4_config.dns"}
# Nanopb buffer lengths in bytes, excluding the trailing NUL for strings.
LENGTHS = {
    "User.long_name": 39, "User.short_name": 4, "DeviceConfig.tzdef": 64,
    "NetworkConfig.wifi_ssid": 32, "NetworkConfig.wifi_psk": 64, "NetworkConfig.ntp_server": 32,
    "NetworkConfig.rsyslog_server": 32, "ChannelSettings.name": 11, "ChannelSettings.psk": 32,
    "SecurityConfig.private_key": 32, "SecurityConfig.public_key": 32, "SecurityConfig.admin_key": 32,
    "MQTTConfig.address": 63, "MQTTConfig.username": 63, "MQTTConfig.password": 31, "MQTTConfig.root": 31,
    "RemoteHardwarePin.name": 14, "CannedMessageConfig.allow_input_source": 15,
    "DetectionSensorConfig.name": 19, "StatusMessageConfig.node_status": 79,
    "DeviceUIConfig.calibration_data": 16, "NodeFilter.node_name": 15, "NodeHighlight.node_name": 15, "Map.style": 19,
}
LIMITS = {
    "hop_limit": (0, 7), "tx_power": (-128, 127), "channel_num": (0, 65535),
    "spread_factor": (0, 12), "coding_rate": (0, 8), "bandwidth": (0, 65535),
    "position_precision": (0, 32), "fixed_pin": (0, 999999),
    "red": (0, 255), "green": (0, 255), "blue": (0, 255), "screen_brightness": (0, 255),
    **dict.fromkeys(("ptt_pin", "i2s_ws", "i2s_sd", "i2s_din", "i2s_sck", "output_vibra", "output_buzzer",
                     "gpio_pin", "current", "monitor_pin", "device_battery_ina_address", "ring_tone_id",
                     "compass_mode", "gps_format", "hops_away", "zoom"), (0, 255)),
    "nag_timeout": (0, 65535), "screen_timeout": (0, 65535),
}
COUNTS = {"ignore_incoming": 3, "admin_key": 3, "available_pins": 4}
FLAG_ENUMS = {"position_flags": "PositionFlags", "enabled_protocols": "ProtocolFlags"}


def editable(section: Section, msg: Message, prefix: str = ""):
    for field in msg.DESCRIPTOR.fields:
        key = prefix + field.name
        if section.key == "owner" and key not in OWNER:
            continue
        if section.key == "fixed" and key not in POSITION:
            continue
        if (section.group == "Channels" and key == "index") or (section.key == "ui" and key == "version"):
            continue
        if field.message_type and not field.is_repeated:
            yield from editable(section, getattr(msg, field.name), key + ".")
        else:
            yield key, field, msg


def kind(key, field):
    if field.is_repeated:
        return "list"
    if key in IP_FIELDS:
        return "ipv4"
    if field.enum_type:
        return "enum"
    if field.type in WIDE:
        return "integer64"
    if field.type in FLOAT or key in {"latitude_i", "longitude_i"}:
        return "number"
    return {Field.TYPE_BOOL: "boolean", Field.TYPE_STRING: "text", Field.TYPE_BYTES: "bytes"}.get(field.type, "integer")


def field_value(parent, field):
    value = getattr(parent, field.name)
    if field.has_presence and not field.is_repeated and not parent.HasField(field.name):
        return None

    def encode(item):
        if field.message_type:
            return MessageToDict(item, preserving_proto_field_name=True)
        if field.enum_type:
            choice = field.enum_type.values_by_number.get(item)
            return choice.name if choice else item
        if field.type == Field.TYPE_BYTES:
            return base64.b64encode(item).decode("ascii")
        if field.type in WIDE:
            return str(item)
        return item

    return [encode(v) for v in value] if field.is_repeated else encode(value)


def describe(section, message):
    result = []
    for key, field, parent in editable(section, message):
        item = {"key": key, "kind": kind(key, field), "secret": field.name in SECRET,
                "optional": field.has_presence, "legacy": field.GetOptions().deprecated}
        if field.enum_type:
            item["choices"] = [v.name for v in field.enum_type.values]
        if field.name in FLAG_ENUMS:
            flags = field.containing_type.enum_types_by_name[FLAG_ENUMS[field.name]]
            item["flags"] = {v.name: v.number for v in flags.values if v.number}
        if field.name in LIMITS:
            item["min"], item["max"] = LIMITS[field.name]
        if field.is_repeated:
            item["item_type"] = (field.message_type.name if field.message_type else
                                 "base64" if field.type == Field.TYPE_BYTES else "integer")
            if field.message_type:
                item["item_fields"] = [f.name for f in field.message_type.fields]
        value = field_value(parent, field)
        if item["secret"]:
            item["configured"] = bool(value)
        elif key in IP_FIELDS:
            item["value"] = str(ipaddress.IPv4Address(int(value).to_bytes(4, "little")))
        elif section.key == "fixed" and key in ("latitude_i", "longitude_i"):
            item["value"] = None if value is None else value / 1e7
        else:
            item["value"] = value
        result.append(item)
    return result


def decode_value(section, key, field, value):
    if value is None:
        return None
    identity = f"{field.containing_type.name}.{field.name}"
    limit = LENGTHS.get(identity)
    if section.key in ("canned", "ringtone"):
        limit = 200 if section.key == "canned" else 230
    if key in IP_FIELDS:
        return int.from_bytes(ipaddress.IPv4Address(value).packed, "little")
    if section.key == "fixed" and key in ("latitude_i", "longitude_i"):
        bound = 90 if key == "latitude_i" else 180
        if type(value) not in (float, int) or not -bound <= value <= bound:
            raise ValueError("Coordinate outside its valid range")
        return round(value * 1e7)
    if field.is_repeated:
        if not isinstance(value, list) or len(value) > COUNTS.get(field.name, 256):
            raise ValueError("Invalid list length")
        values = value
    else:
        values = [value]
    for v in values:
        if field.enum_type:
            if not isinstance(v, str) or v not in field.enum_type.values_by_name:
                raise ValueError("Unknown choice")
        elif field.type == Field.TYPE_BYTES:
            if not isinstance(v, str):
                raise ValueError("Expected base64")
            raw = base64.b64decode(v, validate=True)
            if limit is not None and len(raw) > limit:
                raise ValueError("Key or byte string too long")
            if identity == "ChannelSettings.psk" and len(raw) not in (0, 1, 16, 32):
                raise ValueError("Channel keys take 0, 1, 16 or 32 bytes")
            if field.name in {"private_key", "public_key", "admin_key"} and len(raw) not in (0, 32):
                raise ValueError("A radio key is 32 bytes")
        elif field.type == Field.TYPE_STRING:
            if not isinstance(v, str) or "\0" in v or (limit is not None and len(v.encode()) > limit):
                raise ValueError("Invalid text or byte length")
            if section.key == "owner" and not v.strip():
                raise ValueError("Station names cannot be empty")
        elif field.type == Field.TYPE_BOOL:
            if type(v) is not bool:
                raise ValueError("Expected a switch value")
        elif field.type in FLOAT:
            if type(v) not in (int, float) or not math.isfinite(v):
                raise ValueError("Expected a finite number")
        elif field.message_type:
            if not isinstance(v, dict):
                raise ValueError("Expected a record")
            for name, subvalue in v.items():
                subfield = field.message_type.fields_by_name[name]
                decode_value(section, key + "." + name, subfield, subvalue)
        elif field.type in WIDE:
            if not isinstance(v, str) or not v.lstrip("-").isdigit():
                raise ValueError("Expected an integer in decimal")
        elif type(v) is not int:
            raise ValueError("Expected a whole number")
        if field.name in LIMITS and type(v) in (int, float):
            low, high = LIMITS[field.name]
            if not low <= v <= high:
                raise ValueError(f"Allowed range is {low} to {high}")
        if section.key == "radio.lora" and field.name in ("spread_factor", "coding_rate") and v:
            if v < 5:
                raise ValueError("Invalid LoRa modulation parameter")
    return value


def apply_patch(section, original, changes, bench):
    if not isinstance(changes, dict) or not changes:
        raise ValueError("Choose at least one setting")
    proposed = type(original)()
    proposed.CopyFrom(original)
    fields = {k: (f, p) for k, f, p in editable(section, proposed)}
    if not changes.keys() <= fields.keys():
        raise ValueError("Unknown or read-only setting")
    for key, value in changes.items():
        field, parent = fields[key]
        try:
            parsed = decode_value(section, key, field, value)
            if parsed is None:
                if section.key == "owner" and key in ("long_name", "short_name"):
                    raise ValueError("Station names cannot be empty")
                parent.ClearField(field.name)
            else:
                ParseDict({field.name: parsed}, parent)
        except (ValueError, KeyError, TypeError, OverflowError, ParseError, binascii.Error) as exc:
            # Protobuf parsing errors can include the rejected value (including a password).
            raise ValueError(f"Invalid value for {key}. Check its type, range and length.") from exc
    if section.key == "radio.lora":
        if not bench and ((changes.get("override_duty_cycle") is True) or changes.get("override_frequency")):
            raise ValueError("Select the isolated-bench control to apply a transmit override")
    return proposed
