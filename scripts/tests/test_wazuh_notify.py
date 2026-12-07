import importlib.util
from pathlib import Path
import sqlite3
import unittest

spec = importlib.util.spec_from_file_location("notify", Path(__file__).parents[1] / "security-wazuh-notify.py")
notify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notify)


class NotificationTests(unittest.TestCase):
    def database(self):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE delivered (key TEXT PRIMARY KEY, message_id INTEGER)")
        return db

    def test_delivery_is_deduplicated_after_ack(self):
        db, calls = self.database(), []
        send = lambda r: calls.append(r) or {"message_id": 123}
        record = {"key": "finding"}
        self.assertEqual(notify.process(db, [record], send), (1, 0))
        self.assertEqual(notify.process(db, [record], send), (0, 1))
        self.assertEqual(len(calls), 1)

    def test_failed_delivery_can_retry(self):
        db = self.database()
        def fail(record):
            raise RuntimeError("delivery failed")
        with self.assertRaises(RuntimeError):
            notify.process(db, [{"key": "retry"}], fail)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM delivered").fetchone()[0], 0)
        self.assertEqual(notify.process(db, [{"key": "retry"}], lambda r: {"message_id": 1}), (1, 0))

    def test_baseline_and_rate_limit(self):
        db = self.database()
        records = [{"key": str(i)} for i in range(12)]
        self.assertEqual(notify.process(db, records[:1], None, baseline=True), (1, 0))
        self.assertEqual(notify.process(db, records, lambda r: {"message_id": 1}), (10, 1))
        self.assertEqual(notify.process(db, records, lambda r: {"message_id": 1}), (1, 11))

    def test_identity_ignores_scan_time_but_tracks_escalation(self):
        source = {"agent": {"id": "1", "name": "host"},
                  "package": {"name": "pkg", "version": "1"},
                  "vulnerability": {"id": "CVE-2026-1234", "severity": "High"}}
        before = notify.finding(source)["key"]
        source["vulnerability"]["detected_at"] = "later"
        self.assertEqual(notify.finding(source)["key"], before)
        source["vulnerability"]["severity"] = "Critical"
        self.assertNotEqual(notify.finding(source)["key"], before)

    def test_partial_inventory_is_rejected_and_scroll_closed(self):
        calls = []
        def request(path, body, method="POST"):
            calls.append(method)
            if len(calls) == 1:
                return {"_scroll_id": "cursor", "hits": {"total": {"value": 2}, "hits": [{"_source": {}}]}}
            return {"hits": {"hits": []}}
        with self.assertRaises(RuntimeError):
            notify.inventory(request)
        self.assertEqual(calls[-1], "DELETE")


if __name__ == "__main__":
    unittest.main()
