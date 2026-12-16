import os
import tempfile
import unittest
from unittest.mock import patch

from app.monitor_accounts import credentials_for_paper, migrate_accounts, save_account
from app.monitor_web import Store


class AccountTests(unittest.TestCase):
    def test_old_shared_account_migration_is_idempotent(self):
        cfg = {"username": "old-user", "password": "old-password", "papers": ["one", "two"]}
        self.assertTrue(migrate_accounts(cfg))
        account_id = cfg["default_account_id"]
        self.assertEqual(cfg["paper_accounts"], {"one": account_id, "two": account_id})
        self.assertFalse(migrate_accounts(cfg))
        self.assertEqual(len(cfg["accounts"]), 1)

    def test_worker_loads_the_assigned_account_and_public_access_from_encrypted_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            cfg = {"username": "old-user", "password": "old-password", "papers": ["one"]}
            store.data["config"] = cfg
            store.save()
            second = save_account(cfg, "second-user", "second-password")
            cfg["papers"] += ["two", "public"]
            cfg["paper_accounts"].update(two=second, public=None)
            store.save()
            env = store.environment()
            self.assertEqual(env["OPENREVIEW_USERNAME"], "")
            self.assertEqual(env["OPENREVIEW_PASSWORD"], "")
            with patch.dict(os.environ, env):
                self.assertEqual(credentials_for_paper("one"), ("old-user", "old-password"))
                self.assertEqual(credentials_for_paper("two"), ("second-user", "second-password"))
                self.assertEqual(credentials_for_paper("public"), (None, None))
                with self.assertRaises(ValueError):
                    credentials_for_paper("missing")
                cfg["accounts"].pop(second)
                store.save()
                with self.assertRaises(ValueError):
                    credentials_for_paper("two")


if __name__ == "__main__":
    unittest.main()
