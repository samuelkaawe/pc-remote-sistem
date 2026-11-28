import os
import tempfile
import unittest

from server.authentication import AuthError, AuthService, hash_token
from server.device_manager import DeviceManager
from server.remote_actions import ALLOWED, CHANGING, RemoteController
from server.tls import ensure_cert, fingerprint


class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.dm = DeviceManager(now=self.clock)
        self.approve = True
        self.auth = AuthService(self.dm, approve_cb=lambda n, ip: self.approve, now=self.clock)

    def pair(self, code=None, name="Galaxy A15"):
        return self.auth.pair(code or self.auth.new_pairing_code(), name, "192.168.0.9")

    def test_pair_and_authenticate(self):
        res = self.pair()
        d = self.auth.authenticate(res["token"], "monitor")
        self.assertEqual(d["name"], "Galaxy A15")
        self.assertIsNone(self.dm.by_hash(res["token"]))          # token em claro nunca é guardado
        self.assertIsNotNone(self.dm.by_hash(hash_token(res["token"])))

    def test_code_is_single_use_and_expires(self):
        code = self.auth.new_pairing_code()
        self.auth.pair(code, "A", "1.1.1.1")
        with self.assertRaises(AuthError):
            self.auth.pair(code, "B", "1.1.1.1")
        code2 = self.auth.new_pairing_code()
        self.clock.t += 121
        with self.assertRaises(AuthError):
            self.auth.pair(code2, "C", "1.1.1.1")

    def test_pairing_denied_on_pc(self):
        self.approve = False
        with self.assertRaises(AuthError) as cm:
            self.pair()
        self.assertEqual(cm.exception.status, 403)
        self.assertEqual(self.dm.list(), [])

    def test_no_approve_callback_denies(self):
        a = AuthService(self.dm, approve_cb=None, now=self.clock)
        with self.assertRaises(AuthError):
            a.pair(a.new_pairing_code(), "X", "1.1.1.1")

    def test_lockout_after_failures(self):
        self.auth.new_pairing_code()
        for _ in range(5):
            with self.assertRaises(AuthError):
                self.auth.pair("errado", "X", "6.6.6.6")
        with self.assertRaises(AuthError) as cm:
            self.auth.pair(self.auth.new_pairing_code(), "X", "6.6.6.6")
        self.assertEqual(cm.exception.status, 429)
        self.clock.t += 301
        self.auth.pair(self.auth.new_pairing_code(), "X", "6.6.6.6")  # destravou

    def test_control_requires_permission_and_expiry_and_revoke(self):
        res = self.pair()
        with self.assertRaises(AuthError) as cm:
            self.auth.authenticate(res["token"], "control")
        self.assertEqual(cm.exception.status, 403)           # controle desligado por padrão
        self.dm.set_permissions(res["device_id"], True, True)
        self.auth.authenticate(res["token"], "control")
        self.dm.revoke(res["device_id"])
        with self.assertRaises(AuthError):
            self.auth.authenticate(res["token"], "monitor")
        res2 = self.pair()
        self.clock.t += 31 * 86400
        with self.assertRaises(AuthError):
            self.auth.authenticate(res2["token"], "monitor")

    def test_missing_or_garbage_token(self):
        for tok in (None, "", "abc"):
            with self.assertRaises(AuthError):
                self.auth.authenticate(tok)


class TlsTests(unittest.TestCase):
    def test_cert_created_once_with_stable_fingerprint(self):
        d = tempfile.mkdtemp()
        c1, k1, fp1 = ensure_cert(d, ["192.168.0.10"])
        c2, k2, fp2 = ensure_cert(d, ["192.168.0.99"])   # não regenera
        self.assertEqual(fp1, fp2)
        self.assertEqual(len(fp1), 64)
        self.assertEqual(fp1, fingerprint(c1))


class FakeCtx:
    def __init__(self):
        self.calls = []
        self.engine = self.optimizer = self.cleaner = self.monitor = self
    def game_boost_on(self): self.calls.append("on"); return [1]
    def game_boost_off(self): self.calls.append("off"); return 1
    def restore_all(self): self.calls.append("restore_all"); return {"restauradas": 0, "falhas": 0}
    def start(self): self.calls.append("mon_start")
    def stop(self): self.calls.append("mon_stop")


class RemoteTests(unittest.TestCase):
    dev = {"name": "Galaxy A15"}

    def test_unknown_actions_rejected(self):
        rc = RemoteController(FakeCtx(), confirm_cb=lambda n, d: True)
        for bad in ("cmd", "powershell", "delete_all", "__class__", ""):
            self.assertFalse(rc.run(self.dev, bad)["ok"])
        self.assertTrue(all(not a.startswith(("cmd", "shell", "exec")) for a in ALLOWED))

    def test_changing_actions_denied_without_confirmation(self):
        ctx = FakeCtx()
        for cb in (None, lambda n, d: False):
            rc = RemoteController(ctx, confirm_cb=cb)
            for a in CHANGING:
                self.assertFalse(rc.run(self.dev, a)["ok"], a)
        self.assertEqual(ctx.calls, [])                       # nada executou

    def test_confirmed_action_runs(self):
        ctx, asked = FakeCtx(), []
        rc = RemoteController(ctx, confirm_cb=lambda n, d: asked.append((n, d)) or True)
        self.assertTrue(rc.run(self.dev, "game_boost_on")["ok"])
        self.assertEqual(ctx.calls, ["on"])
        self.assertEqual(asked[0][0], "Galaxy A15")

    def test_readonly_actions_need_no_confirmation(self):
        ctx = FakeCtx()
        rc = RemoteController(ctx, confirm_cb=None)
        self.assertTrue(rc.run(self.dev, "monitor_start")["ok"])
        self.assertEqual(ctx.calls, ["mon_start"])


if __name__ == "__main__":
    unittest.main()
