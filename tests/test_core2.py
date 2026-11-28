import os
import tempfile
import time
import unittest

from core import safety_manager as sm
from core import windows_optimizer as wo
from core.alert_manager import AlertManager
from core.cleaner_engine import Category, CleanerEngine, CleanRule
from core.game_detection import GameManager, graphics_recommendation
from core.optimization_engine import OptimizationEngine
from core.process_engine import ProcessSampler, heavy_processes, terminate
from core.restore_manager import RestoreManager


class FakeBackend:
    def __init__(self, data=None):
        self.data = dict(data or {})
    def read(self, key): return self.data.get(key)
    def write(self, key, value):
        if value is None:
            self.data.pop(key, None)
        else:
            self.data[key] = value


def touch(path, size=10, age_days=5):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"x" * size)
    t = time.time() - age_days * 86400
    os.utime(path, (t, t))


class SafetyTests(unittest.TestCase):
    def test_process_classes(self):
        self.assertEqual(sm.classify_process("lsass.exe", 500), "Essencial")
        self.assertEqual(sm.classify_process("svchost.exe", 600), "Sistema")
        self.assertEqual(sm.classify_process("OneDrive.exe", 700), "Potencialmente dispensável")
        self.assertEqual(sm.classify_process("game.exe", 800), "Aplicativo")
        self.assertEqual(sm.classify_process("x.exe", 42, own_pid=42), "Essencial")
        self.assertFalse(sm.can_terminate("winlogon.exe", 1)[0])
        self.assertTrue(sm.can_terminate("game.exe", 2)[0])

    def test_protected_paths(self):
        home = "/home/u"
        self.assertTrue(sm.is_path_protected("/home/u/Documents/a.txt", home))
        self.assertTrue(sm.is_path_protected("/home/u/Downloads/x.iso", home))
        self.assertTrue(sm.is_path_protected("/games/steamapps/common/g/save.dat", home))
        self.assertTrue(sm.is_path_protected("/x/Saved Games/a", home))
        self.assertFalse(sm.is_path_protected("/home/u/AppData/Local/Temp/a.tmp", home))


class CleanerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "home")
        self.t = os.path.join(self.tmp, "temp")
        touch(os.path.join(self.t, "old.tmp"), 100, 5)
        touch(os.path.join(self.t, "sub", "old2.tmp"), 50, 5)
        touch(os.path.join(self.t, "new.tmp"), 30, 0)           # recente: não pode apagar
        touch(os.path.join(self.t, "Documents", "keep.doc"), 10, 9)  # pasta protegida dentro da raiz
        self.docs = os.path.join(self.home, "Documents", "a.txt")
        touch(self.docs)
        self.cats = [Category("t", "Temp", "", [CleanRule(self.t)]),
                     Category("auth", "Cache", "", [CleanRule(self.t, "*.cache", True, 0)], requires_auth=True)]
        touch(os.path.join(self.t, "x.cache"), 7, 1)
        self.c = CleanerEngine(self.cats, home=self.home)

    def test_scan_and_clean(self):
        s = self.c.scan()
        row = next(r for r in s["categories"] if r["id"] == "t")
        self.assertEqual(row["files"], 3)  # old.tmp, old2.tmp, x.cache (>1 dia)
        self.assertTrue(any("keep.doc" in p for p in s["protected"]))
        res = self.c.clean(s, ["t"])
        self.assertEqual(res["deleted_files"], 3)
        self.assertTrue(os.path.exists(os.path.join(self.t, "new.tmp")))
        self.assertTrue(os.path.exists(os.path.join(self.t, "Documents", "keep.doc")))
        self.assertTrue(os.path.exists(self.docs))

    def test_requires_authorization(self):
        s = self.c.scan()
        res = self.c.clean(s, ["auth"])
        self.assertEqual(res["skipped_unauthorized"], ["auth"])
        self.assertEqual(res["deleted_files"], 0)
        self.assertTrue(os.path.exists(os.path.join(self.t, "x.cache")))

    def test_symlink_not_followed(self):
        outside = os.path.join(self.tmp, "outside", "precious.txt")
        touch(outside)
        link = os.path.join(self.t, "link")
        try:
            os.symlink(os.path.dirname(outside), link)
        except (OSError, NotImplementedError):
            self.skipTest("symlink indisponível")
        self.c.clean(self.c.scan(), ["t"])
        self.assertTrue(os.path.exists(outside))


class OptimizerTests(unittest.TestCase):
    def setUp(self):
        self.reg = FakeBackend({"HKCU|Software\\Microsoft\\GameBar|AutoGameModeEnabled|REG_DWORD": 0})
        self.pc = FakeBackend({"powercfg|active": "381b4222-f694-41f0-9685-ff5bb260df2e"})
        self.rm = RestoreManager()
        self.opt = wo.WindowsOptimizer(self.rm, self.reg, self.pc, build=19045)

    def test_apply_and_restore_value_that_did_not_exist(self):
        key = "HKCU|Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize|EnableTransparency|REG_DWORD"
        self.assertIsNone(self.reg.read(key))
        self.opt.apply("transparency")
        self.assertEqual(self.reg.read(key), 0)
        self.assertEqual(self.opt.restore_tweak("transparency"), 1)
        self.assertIsNone(self.reg.read(key))   # voltou a "não existir"

    def test_state_and_game_mode(self):
        self.assertFalse(self.opt.state("game_mode")["applied"])
        self.opt.apply("game_mode")
        self.assertTrue(self.opt.state("game_mode")["applied"])
        self.opt.restore_all()
        self.assertFalse(self.opt.state("game_mode")["applied"])

    def test_power_plan_restores_original_guid(self):
        self.opt.apply("power_plan_high")
        self.assertEqual(self.pc.read("powercfg|active"), wo.HIGH_PERF_GUID)
        self.opt.restore_tweak("power_plan_high")
        self.assertEqual(self.pc.read("powercfg|active"), "381b4222-f694-41f0-9685-ff5bb260df2e")

    def test_build_incompatibility(self):
        old = wo.WindowsOptimizer(self.rm, self.reg, self.pc, build=14393)
        self.assertFalse(old.compatible(wo.BY_ID["game_mode"])[0])
        with self.assertRaises(RuntimeError):
            old.apply("game_mode")
        win11 = wo.WindowsOptimizer(self.rm, self.reg, self.pc, build=22631)
        self.assertFalse(win11.compatible(wo.BY_ID["background_apps"])[0])

    def test_no_dangerous_targets(self):
        blob = " ".join(s.path.lower() for t in wo.TWEAKS for s in t.settings)
        for bad in ("defender", "firewall", "windowsupdate", "memory management", "services"):
            self.assertNotIn(bad, blob)


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.rm = RestoreManager()
        self.reg = FakeBackend()
        opt = wo.WindowsOptimizer(self.rm, self.reg, FakeBackend({"powercfg|active": "aaa"}), build=19045)
        snap = {"cpu": {"threads": 4}, "ram": {"total_gb": 4}, "gpus": [{"name": "g", "vram_mb": 1024}],
                "storage": {"disks": [{"kind": "hdd"}]}, "os": {"is_windows": True, "build": 19045},
                "temperatures": {}, "board": {}}
        self.eng = OptimizationEngine(self.rm, opt, CleanerEngine([]), snapshot_fn=lambda: snap)

    def test_plan_modes(self):
        self.eng.analyze()
        seg = {a["id"] for a in self.eng.plan("segura")}
        pers = {a["id"] for a in self.eng.plan("personalizada")}
        adv = {a["id"] for a in self.eng.plan("avancada")}
        self.assertIn("game_mode", seg)
        self.assertNotIn("transparency", seg)
        self.assertIn("transparency", pers)
        self.assertIn("power_plan_high", adv)
        self.assertNotIn("power_plan_high", pers)

    def test_execute_only_authorized_and_report(self):
        self.eng.analyze()
        plan = self.eng.plan("personalizada")
        rep = self.eng.execute(plan, ["game_mode"])
        self.assertEqual([a["id"] for a in rep["applied"]], ["game_mode"])
        self.assertIn("transparency", rep["skipped"])
        self.assertEqual(len(self.rm.history()), 1)
        self.assertIn("ram_used_gb", rep["delta"])

    def test_nothing_applied_without_authorization(self):
        self.eng.analyze()
        rep = self.eng.execute(self.eng.plan("segura"), [])
        self.assertEqual(rep["applied"], [])
        self.assertEqual(self.rm.history(), [])


class AlertGameProcessTests(unittest.TestCase):
    def sample(self, **kw):
        s = {"cpu": {"percent": 10, "temp_c": None}, "ram": {"percent": 10},
             "gpu": {"percent": None, "temp_c": None}, "disk": {"free_gb": 100, "total_gb": 500}}
        for k, v in kw.items():
            a, b = k.split("__")
            s[a][b] = v
        return s

    def test_alerts_and_cooldown(self):
        t = [1000.0]
        am = AlertManager(now=lambda: t[0])
        self.assertEqual(am.check(self.sample()), [])
        out = am.check(self.sample(cpu__temp_c=95, ram__percent=95))
        self.assertEqual(len(out), 2)
        am.check(self.sample(cpu__temp_c=95))
        self.assertEqual(len([a for a in am.log if a["key"] == "temp_CPU"]), 1)  # cooldown
        t[0] += 400
        am.check(self.sample(cpu__temp_c=95))
        self.assertEqual(len([a for a in am.log if a["key"] == "temp_CPU"]), 2)
        self.assertTrue(am.check(self.sample(disk__free_gb=5)))

    def test_game_manager_lifecycle(self):
        gm = GameManager(os.path.join(tempfile.mkdtemp(), "p.json"))
        gm.add_game("MyGame.exe", "My Game", "dx11")
        self.assertIn("mygame.exe", gm.catalog())
        gm2 = GameManager(gm.profiles_path)
        self.assertIn("mygame.exe", gm2.catalog())   # persistiu
        log = []
        gm.running_games = lambda: [{"pid": 1, "exe": "mygame.exe", "name": "My Game", "profile": "dx11"}]
        self.assertEqual(gm.poll(lambda: log.append("on") or [7], lambda ids: log.append(("off", ids)) or 1), "start")
        self.assertEqual(gm.poll(lambda: [], lambda ids: 1), None)
        gm.running_games = lambda: []
        self.assertEqual(gm.poll(lambda: [], lambda ids: log.append(("off", ids)) or 1), "stop")
        self.assertEqual(log, ["on", ("off", [7])])
        with self.assertRaises(ValueError):
            gm.add_game("a.exe", "A", "inexistente")

    def test_graphics_tips_do_not_promise_fps(self):
        tips = " ".join(graphics_recommendation({"gpus": [{"vram_mb": 4096}], "ram": {"total_gb": 16}}, "dx11", (1366, 768)))
        self.assertIn("4 GB", tips)
        self.assertNotIn("FPS garantido", tips)

    def test_processes(self):
        rows = ProcessSampler().sample()
        self.assertTrue(rows)
        me = next(r for r in rows if r["pid"] == os.getpid())
        self.assertEqual(me["class"], "Essencial")   # o próprio app nunca é encerrável
        self.assertFalse(terminate(os.getpid(), True)["ok"])
        self.assertFalse(terminate(1, False)["ok"])  # sem confirmação
        for h in heavy_processes(rows):
            self.assertNotIn(h["class"], ("Essencial", "Sistema"))


if __name__ == "__main__":
    unittest.main()
