import json
import tempfile
import unittest
from pathlib import Path

from gpubnb_agent.companion_setup import companion_config, forget_code, needs_link, read_host_file

WIN = "c" + "a" * 24


class CompanionSetupTest(unittest.TestCase):
    def write(self, data):
        directory = Path(tempfile.mkdtemp())
        path = directory / "host.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_reads_and_validates_host_file(self):
        host = read_host_file(self.write({"windowsMachineId": WIN, "apiUrl": "https://api.gpubnb.com/", "linkCode": "ABCDEF0123"}))
        self.assertEqual(host, {"windowsMachineId": WIN, "apiUrl": "https://api.gpubnb.com", "linkCode": "ABCDEF0123"})
        for bad in (
            {"windowsMachineId": "x", "apiUrl": "https://a.b"},
            {"windowsMachineId": WIN, "apiUrl": "http://a.b"},
            {"windowsMachineId": WIN, "apiUrl": "https://a.b", "linkCode": "abc"},
            {"windowsMachineId": WIN, "apiUrl": "https://a.b/$(reboot)"},
        ):
            with self.assertRaises(RuntimeError):
                read_host_file(self.write(bad))
        big = self.write({"windowsMachineId": WIN, "apiUrl": "https://a.b", "pad": "x" * 5000})
        with self.assertRaises(RuntimeError):
            read_host_file(big)

    def test_config_attaches_windows_and_card(self):
        host = {"windowsMachineId": WIN, "apiUrl": "https://a.b", "linkCode": "ABCDEF0123"}
        config = companion_config({"vmGpu": {"memoryMib": 8192}}, host, "0000:01:00.0")
        self.assertEqual(config["bootSwitch"], {"companionMachineId": WIN})
        self.assertEqual(config["vmGpu"], {"memoryMib": 8192, "enabled": True, "gpu": "0000:01:00.0"})
        self.assertEqual(config["apiUrl"], "https://a.b")
        with self.assertRaises(RuntimeError):
            companion_config({}, host, "01:00.0; rm")
        self.assertNotIn("vmGpu", companion_config({}, host, None))

    def test_link_only_once(self):
        host = {"windowsMachineId": WIN, "apiUrl": "https://a.b", "linkCode": "ABCDEF0123"}
        self.assertTrue(needs_link({}, host))
        self.assertFalse(needs_link({"machineId": "c" + "b" * 24}, host))
        self.assertFalse(needs_link({}, {**host, "linkCode": None}))

    def test_used_code_is_erased(self):
        path = self.write({"windowsMachineId": WIN, "apiUrl": "https://a.b", "linkCode": "ABCDEF0123"})
        forget_code(path, read_host_file(path))
        self.assertEqual(json.loads(path.read_text()), {"windowsMachineId": WIN, "apiUrl": "https://a.b"})


if __name__ == "__main__":
    unittest.main()
