import json
import unittest

from core import adaptive_engine as ae
from core import hardware_detection as hd
from core.restore_manager import RestoreManager


def fake_runner_ref_pc(script: str) -> str:
    """Respostas simuladas de CIM para o PC de referência (SOMENTE TESTE)."""
    if "Win32_Processor" in script:
        return json.dumps({"Name": "Intel(R) Xeon(R) CPU E5-2620", "Manufacturer": "GenuineIntel",
                           "NumberOfCores": 6, "NumberOfLogicalProcessors": 12,
                           "MaxClockSpeed": 2000, "CurrentClockSpeed": 2000,
                           "L2CacheSize": 1536, "L3CacheSize": 15360, "Architecture": 9})
    if "Win32_VideoController" in script:
        return json.dumps({"Name": "AMD Radeon RX 550", "AdapterCompatibility": "Advanced Micro Devices, Inc.",
                           "AdapterRAM": 4293918720, "DriverVersion": "31.0.1"})
    if "HardwareInformation" in script:
        return json.dumps({"DriverDesc": "AMD Radeon RX 550", "HardwareInformation.qwMemorySize": 4294967296})
    if "Win32_PhysicalMemory" in script:
        return json.dumps([{"Capacity": 8 << 30, "ConfiguredClockSpeed": 2133, "SMBIOSMemoryType": 26}] * 2)
    if "Get-PhysicalDisk" in script:
        return json.dumps([{"FriendlyName": "NVMe X", "MediaType": "SSD", "BusType": "NVMe",
                            "Size": 256 * 10**9, "HealthStatus": "Healthy"},
                           {"FriendlyName": "SATA Y", "MediaType": "Unspecified", "BusType": "SATA",
                            "Size": 480 * 10**9, "HealthStatus": "Healthy"}])
    if "Win32_OperatingSystem" in script:
        return json.dumps({"Caption": "Microsoft Windows 10 Pro", "Version": "10.0.19045",
                           "BuildNumber": "19045", "OSArchitecture": "64 bits"})
    return ""


class DetectionTests(unittest.TestCase):
    def setUp(self):
        self.snap = hd.collect_snapshot(fake_runner_ref_pc, is_windows=True)

    def test_cpu(self):
        self.assertEqual(self.snap["cpu"]["threads"], 12)
        self.assertEqual(self.snap["cpu"]["vendor"], "Intel")

    def test_gpu_uses_64bit_vram_and_vendor(self):
        g = self.snap["gpus"][0]
        self.assertEqual(g["vendor"], "AMD")
        self.assertEqual(g["vram_mb"], 4096)
        self.assertIn("registro", g["vram_source"])

    def test_unknown_media_type_is_not_guessed(self):
        kinds = [d["kind"] for d in self.snap["storage"]["disks"]]
        self.assertEqual(kinds, ["nvme", None])

    def test_missing_data_shown_as_na(self):
        self.assertEqual(hd.show(self.snap["board"]["chipset"]), hd.NA)
        self.assertEqual(hd.show(self.snap["temperatures"]["cpu_c"]), hd.NA)

    def test_runner_failure_does_not_crash(self):
        def boom(_): raise RuntimeError("sem powershell")
        snap = hd.collect_snapshot(boom, is_windows=True)
        self.assertIsNone(snap["cpu"]["name"])
        self.assertEqual(snap["gpus"], [])

    def test_non_windows_snapshot_runs(self):
        snap = hd.collect_snapshot(lambda s: "", is_windows=False)
        self.assertIn("cpu", snap)


class EngineTests(unittest.TestCase):
    def ids(self, result, status=None):
        return {r["id"] for r in result["recommendations"] if status in (None, r["status"])}

    def test_reference_pc(self):
        snap = hd.collect_snapshot(fake_runner_ref_pc, is_windows=True)
        snap["ram"]["total_gb"] = 16.0  # psutil local não representa o PC de referência
        res = ae.analyze(snap)
        self.assertEqual(res["profile"]["tier"], "intermediário")  # RX 550 limita o tier
        self.assertIn("no_mem_limits", self.ids(res, "preservar"))
        self.assertIn("trim_keep", self.ids(res, "preservar"))
        self.assertIn("gfx_settings", self.ids(res))
        self.assertNotIn("pagefile_keep", self.ids(res))

    def test_4gb_ram_rules(self):
        res = ae.analyze({"ram": {"total_gb": 4}, "cpu": {"threads": 2}, "gpus": [],
                          "storage": {"disks": [{"kind": "hdd"}]}, "os": {}, "temperatures": {}})
        self.assertIn("pagefile_keep", self.ids(res, "preservar"))
        self.assertIn("hdd_care", self.ids(res))
        self.assertNotIn("trim_keep", self.ids(res))
        self.assertEqual(res["profile"]["tier"], "baixo desempenho")

    def test_high_temp_only_alerts(self):
        res = ae.analyze({"ram": {"total_gb": 16}, "cpu": {}, "gpus": [], "storage": {"disks": []},
                          "os": {}, "temperatures": {"cpu_c": 95}})
        self.assertEqual(len(res["alerts"]), 1)
        self.assertFalse(any("volt" in r["id"] or "power_limit" in r["id"] for r in res["recommendations"]))

    def test_insufficient_data_is_indeterminate(self):
        res = ae.analyze({})
        self.assertEqual(res["profile"]["tier"], "indeterminado")

    def test_nothing_marked_implemented_yet(self):
        res = ae.analyze(hd.collect_snapshot(fake_runner_ref_pc, is_windows=True))
        self.assertTrue(all(r["implemented"] is False for r in res["recommendations"]))


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.state = {"transparency": 1, "visual": "auto"}
        self.read = lambda k: self.state[k]
        self.write = lambda k, v: self.state.__setitem__(k, v)
        self.rm = RestoreManager()

    def test_apply_and_restore_one(self):
        cid = self.rm.apply_change("windows_boost", "transparency", 0, self.read, self.write)
        self.assertEqual(self.state["transparency"], 0)
        self.assertTrue(self.rm.restore(cid, self.write))
        self.assertEqual(self.state["transparency"], 1)
        self.assertFalse(self.rm.restore(cid, self.write))  # não restaura duas vezes

    def test_restore_all_reverse_order(self):
        self.rm.apply_change("m", "visual", "a", self.read, self.write)
        self.rm.apply_change("m", "visual", "b", self.read, self.write)
        res = self.rm.restore_all(self.write)
        self.assertEqual(res, {"restauradas": 2, "falhas": 0})
        self.assertEqual(self.state["visual"], "auto")

    def test_failed_write_is_not_marked_applied(self):
        def bad(k, v): raise PermissionError("sem admin")
        with self.assertRaises(PermissionError):
            self.rm.apply_change("m", "transparency", 0, self.read, bad)
        self.assertEqual(self.rm.history()[0]["status"], "falha_aplicacao")
        self.assertEqual(self.rm.restore_all(self.write)["restauradas"], 0)

    def test_pending_reboot(self):
        self.rm.apply_change("m", "visual", "x", self.read, self.write, requires_reboot=True)
        self.assertEqual(len(self.rm.pending_reboot()), 1)


if __name__ == "__main__":
    unittest.main()
