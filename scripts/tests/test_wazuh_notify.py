import importlib.util
import json
from pathlib import Path
import sqlite3
import unittest

spec = importlib.util.spec_from_file_location("notify", Path(__file__).parents[1] / "security-wazuh-notify.py")
notify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notify)


class NotificationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        notify.initialize(self.db)
        self.records = [dict(agent_id="1", host="host", package="pkg", version="1", severity="High",
                             cve="CVE-2026-1234", condition="less than 2", key="old", detected_at="now")]
        self.groups = notify.package_issues(self.records)
        self.key = next(iter(self.groups))
        self.calls = []

    def ensure(self, record):
        self.calls.append(record)
        return {"issue_key": record["issue_key"], "ticket_id": "task1", "url": "https://app.notion.com/p/task1"}

    def tickets(self, status="To Do"):
        return [dict(issue_key=self.key, id="task1", url="https://app.notion.com/p/task1", status=status)]

    def test_create_once_and_open_ticket_suppresses_repeat(self):
        self.assertEqual(notify.reconcile(self.db, self.groups, [], self.ensure), (1, 0))
        self.assertEqual(notify.reconcile(self.db, self.groups, self.tickets(), self.ensure), (0, 0))
        self.assertEqual(len(self.calls), 1)

    def test_done_requires_clearance_then_reappearance(self):
        notify.reconcile(self.db, self.groups, [], self.ensure)
        self.assertEqual(notify.reconcile(self.db, self.groups, self.tickets("Done"), self.ensure), (0, 0))
        notify.reconcile(self.db, {}, self.tickets("Done"), self.ensure)
        self.assertEqual(notify.reconcile(self.db, self.groups, self.tickets("Done"), self.ensure), (1, 0))
        self.assertEqual(len(self.calls), 2)

    def test_changed_versions_and_cves_refresh_open_ticket(self):
        notify.reconcile(self.db, self.groups, [], self.ensure)
        self.records[0]["version"] = "2"
        self.records.append({**self.records[0], "cve": "CVE-2026-5678"})
        groups = notify.package_issues(self.records)
        self.assertEqual(list(groups), [self.key])
        self.assertEqual(notify.reconcile(self.db, groups, self.tickets(), self.ensure), (0, 1))
        self.assertTrue(self.calls[-1]["refresh"])

    def test_lost_create_ack_recovers_without_second_create(self):
        def fail(record):
            raise RuntimeError("response lost after task created")
        with self.assertRaises(RuntimeError):
            notify.reconcile(self.db, self.groups, [], fail)
        notify.reconcile(self.db, self.groups, self.tickets(), self.ensure)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.db.execute("SELECT pending FROM package_issues").fetchone()[0], 1)

    def test_one_digest_per_day_pending_rolls_forward(self):
        notify.reconcile(self.db, self.groups, [], self.ensure)
        calls = []
        def send(record):
            calls.append(record)
            return dict(delivered=True, key=record["key"], message_id=106)
        self.assertTrue(notify.digest(self.db, "2026-12-07", send, 1))
        self.db.execute("UPDATE package_issues SET pending=1")
        self.assertFalse(notify.digest(self.db, "2026-12-07", send, 1))
        self.assertTrue(notify.digest(self.db, "2026-12-08", send, 1))
        self.assertEqual(len(calls), 2)

    def test_failed_digest_keeps_pending(self):
        notify.reconcile(self.db, self.groups, [], self.ensure)
        with self.assertRaises(RuntimeError):
            notify.digest(self.db, "2026-12-07", lambda r: {}, 1)
        self.assertEqual(self.db.execute("SELECT pending FROM package_issues").fetchone()[0], 1)

    def test_archived_task_does_not_silently_duplicate(self):
        notify.reconcile(self.db, self.groups, [], self.ensure)
        with self.assertRaises(RuntimeError):
            notify.reconcile(self.db, self.groups, [], self.ensure)

    def test_scan_time_does_not_refresh_ticket(self):
        before = self.groups[self.key]["fingerprint"]
        self.records[0]["detected_at"] = "later"
        self.assertEqual(notify.package_issues(self.records)[self.key]["fingerprint"], before)

    def test_pilot_does_not_clear_unselected_present_packages(self):
        notify.reconcile(self.db, self.groups, [], self.ensure)
        notify.reconcile(self.db, {}, self.tickets(), self.ensure, present_keys={self.key})
        self.assertEqual(self.db.execute("SELECT cleared FROM package_issues").fetchone()[0], 0)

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
