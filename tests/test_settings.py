import base64
import json
import unittest

from meshtastic.protobuf import channel_pb2, config_pb2, mesh_pb2

from settings_model import Section, apply_patch, describe


def section(key, group="Radio"):
    return Section(key, group, key, "", 0, "", "")


class RadioSettingsTests(unittest.TestCase):
    def test_bench_patch_preserves_other_radio_fields(self):
        group = section("radio.lora")
        original = config_pb2.Config.LoRaConfig(hop_limit=3, tx_enabled=True, tx_power=20)
        changes = {"hop_limit": 4, "override_duty_cycle": True}
        with self.assertRaises(ValueError):
            apply_patch(group, original, changes, False)
        result = apply_patch(group, original, changes, True)
        self.assertEqual((result.hop_limit, result.override_duty_cycle), (4, True))
        self.assertEqual((result.tx_power, result.tx_enabled, original.hop_limit), (20, True, 3))
        self.assertFalse(apply_patch(group, result, {"override_duty_cycle": False}, False).override_duty_cycle)
        for patch in ({"hop_limit": 8}, {"hop_limit": "4"}, {"region": "INVALID"}, {"spread_factor": 3}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                apply_patch(group, result, patch, False)

    def test_network_secrets_and_ipv4(self):
        group = section("radio.network")
        original = config_pb2.Config.NetworkConfig(wifi_psk="unit-test-value")
        result = apply_patch(group, original, {"ipv4_config.ip": "192.0.2.12"}, False)
        fields = {f["key"]: f for f in describe(group, result)}
        self.assertEqual(result.wifi_psk, original.wifi_psk)
        self.assertEqual(result.ipv4_config.ip, 0x0C0200C0)
        self.assertEqual(fields["ipv4_config.ip"]["value"], "192.0.2.12")
        self.assertTrue(fields["wifi_psk"]["configured"])
        self.assertNotIn("value", fields["wifi_psk"])
        self.assertNotIn(original.wifi_psk, json.dumps(fields))

    def test_admin_keys_are_write_only_and_can_be_cleared(self):
        group = section("radio.security")
        key = base64.b64encode(bytes(range(32))).decode()
        result = apply_patch(group, config_pb2.Config.SecurityConfig(), {"admin_key": [key]}, False)
        self.assertNotIn(key, json.dumps(describe(group, result)))
        self.assertEqual(list(result.admin_key), [bytes(range(32))])
        self.assertEqual(list(apply_patch(group, result, {"admin_key": None}, False).admin_key), [])
        with self.assertRaises(ValueError):
            apply_patch(group, result, {"admin_key": [key] * 4}, False)

    def test_immutable_identifiers_and_channel_keys(self):
        original = channel_pb2.Channel(index=2)
        group = section("channel.2", "Channels")
        result = apply_patch(group, original, {"role": "SECONDARY", "settings.name": "Local"}, False)
        self.assertEqual((result.index, result.settings.name), (2, "Local"))
        for changes in ({"index": 3}, {"settings.psk": "eHg="}, {"settings.name": "012345678901"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                apply_patch(group, result, changes, False)
        with self.assertRaises(ValueError):
            apply_patch(section("owner"), mesh_pb2.User(), {"id": "!00000001"}, False)

    def test_optional_coordinates_keep_zero(self):
        group = section("fixed")
        original = mesh_pb2.Position()
        coords = {"latitude_i": 0.0, "longitude_i": -3.125}
        result = apply_patch(group, original, coords, False)
        self.assertTrue(result.HasField("latitude_i"))
        self.assertEqual(result.longitude_i, -31250000)
        values = {f["key"]: f["value"] for f in describe(group, result)}
        self.assertEqual(values, {**coords, "altitude": None})
        with self.assertRaises(ValueError):
            apply_patch(group, result, {"latitude_i": 91}, False)

    def test_bit_flags_match_firmware_and_preserve_unknown_bits(self):
        group = section("radio.position")
        original = config_pb2.Config.PositionConfig(position_flags=4096)
        fields = {f["key"]: f for f in describe(group, original)}
        flags = fields["position_flags"]["flags"]
        self.assertEqual(flags["ALTITUDE"], 1)
        changed = apply_patch(group, original, {"position_flags": original.position_flags | flags["SPEED"]}, False)
        self.assertEqual(changed.position_flags, 4608)


if __name__ == "__main__":
    unittest.main()
