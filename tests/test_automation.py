import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from automation.api import create_app
from automation.models import Draft, InputEvent
from automation.settings import Endpoint, Settings
from automation.storage import Store

WHOLESALE = "برای فروشگاهم ۲۰ بسته ۵۰۰ گرمی می‌خوام. عمده هم می‌فروشید؟"
EVENTS = "/api/v1/events"
LEADS = "/api/v1/leads"
TOKEN = {"Authorization": "Bearer operator-test"}


class AutomationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "tests.sqlite3"
        self.event = {"event_id": str(uuid4()), "message": WHOLESALE}

    def client(self, handler=None):
        config = Settings(database=self.database)
        if handler:
            config = Settings(
                database=self.database,
                operator_token="operator-test",
                openclaw=Endpoint("http://router.test/v1", "openclaw/test", "router-test"),
                hermes=Endpoint("http://writer.test/v1", "hermes-agent", "writer-test"),
            )
        return TestClient(create_app(config, transport=httpx.MockTransport(handler) if handler else None))

    def test_wholesale_is_created_as_lead_only_after_approval(self):
        with self.client() as client:
            response = client.post(EVENTS, json=self.event)
            case = response.json()
            self.assertEqual(response.status_code, 200)
            self.assertEqual(case["status"], "review")
            self.assertEqual(case["intent"], "wholesale")
            self.assertEqual(case["details"], {"quantity": 20, "package_weight_grams": 500})
            self.assertEqual(client.get(LEADS).json(), [])
            review_url = f"/api/v1/cases/{self.event['event_id']}/review"
            for _ in range(2):
                response = client.post(review_url, json={"decision": "approve"})
                self.assertEqual(response.json()["status"], "approved")
            leads = client.get(LEADS).json()
            self.assertEqual(len(leads), 1)
            self.assertEqual(leads[0]["approved_reply"], case["draft"])
            self.assertEqual(leads[0]["details"], case["details"])
            self.assertEqual(client.post(review_url, json={"decision": "reject"}).status_code, 409)

    def test_duplicate_request_is_reused_and_conflicting_replay_is_rejected(self):
        with self.client() as client:
            first = client.post(EVENTS, json=self.event)
        with self.client() as client:
            replay = client.post(EVENTS, json=self.event)
            conflict = client.post(EVENTS, json={**self.event, "message": "یک پیام متفاوت"})
            self.assertEqual(first.json(), replay.json())
            self.assertEqual(conflict.status_code, 409)
            self.assertEqual(len(client.get("/api/v1/cases").json()), 1)

    def test_support_approval_creates_no_sales_lead(self):
        with self.client() as client:
            case = client.post(EVENTS, json={**self.event, "message": "کد رهگیری سفارش من چیست؟"}).json()
            self.assertEqual(case["intent"], "order_status")
            self.assertIn("شماره سفارش", case["draft"])
            response = client.post(f"/api/v1/cases/{case['event_id']}/review", json={"decision": "approve"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(client.get(LEADS).json(), [])

    def test_rejecting_wholesale_creates_no_lead(self):
        with self.client() as client:
            client.post(EVENTS, json=self.event)
            response = client.post(
                f"/api/v1/cases/{self.event['event_id']}/review", json={"decision": "reject"}
            )
            self.assertEqual(response.json()["status"], "rejected")
            self.assertEqual(client.get(LEADS).json(), [])

    def test_two_live_http_agents_and_operator_auth(self):
        called = []

        def handler(request):
            payload = json.loads(request.content)
            called.append(request.url.host)
            self.assertEqual(request.url.path, "/v1/chat/completions")
            if request.url.host == "router.test":
                self.assertEqual(request.headers["Authorization"], "Bearer router-test")
                self.assertEqual(payload["model"], "openclaw/test")
                return self.completion({"intent": "wholesale"})
            self.assertEqual(request.headers["Authorization"], "Bearer writer-test")
            user_data = json.loads(payload["messages"][-1]["content"])
            self.assertEqual(user_data["message"], WHOLESALE)
            self.assertIn("کارشناس", user_data["playbook"])
            return self.completion({"reply": "سلام، لطفاً نام محصول را بفرمایید."})

        with self.client(handler) as client:
            self.assertEqual(client.post(EVENTS, json=self.event).status_code, 401)
            self.assertEqual(client.get(LEADS).status_code, 401)
            response = client.post(EVENTS, json=self.event, headers=TOKEN)
            self.assertEqual(response.json()["status"], "review")
            client.post(EVENTS, json=self.event, headers=TOKEN)
            self.assertEqual(called, ["router.test", "writer.test"])

    def test_router_failure_can_retry_same_id_without_duplicate(self):
        routed = []

        def handler(request):
            if request.url.host == "writer.test":
                return self.completion({"reply": "سلام، بررسی می‌کنیم."})
            routed.append(request.url.host)
            return self.completion({"intent": "invalid"}) if len(routed) == 1 else self.completion({"intent": "other"})

        with self.client(handler) as client:
            first = client.post(EVENTS, json=self.event, headers=TOKEN)
            self.assertEqual(first.status_code, 502)
            self.assertEqual(first.json()["error"], "routing_unavailable")
            second = client.post(EVENTS, json=self.event, headers=TOKEN)
            self.assertEqual(second.json()["status"], "review")
            self.assertEqual(len(client.get("/api/v1/cases", headers=TOKEN).json()), 1)

    def test_drafting_failure_keeps_intent_and_no_lead(self):
        def handler(request):
            if request.url.host == "router.test":
                return self.completion({"intent": "wholesale"})
            return httpx.Response(503)

        with self.client(handler) as client:
            result = client.post(EVENTS, json=self.event, headers=TOKEN)
            self.assertEqual(result.status_code, 502)
            self.assertEqual(result.json()["intent"], "wholesale")
            self.assertEqual(result.json()["error"], "drafting_unavailable")
            self.assertEqual(client.get(LEADS, headers=TOKEN).json(), [])

    def test_expired_worker_cannot_overwrite_reclaimed_case(self):
        store = Store(self.database)
        event = InputEvent.model_validate(self.event)
        _, active = store.claim(event)
        _, duplicate = store.claim(event)
        self.assertIsNone(duplicate)
        with sqlite3.connect(self.database) as database:
            database.execute("UPDATE cases SET lease_until = 0")
        _, fresh = store.claim(event)
        self.assertNotEqual(active, fresh)
        outdated = store.finish(str(event.event_id), active, intent="other", error="drafting_unavailable")
        self.assertEqual(outdated.status, "processing")
        result = store.finish(str(event.event_id), fresh, intent="wholesale", draft=Draft(reply="سلام، درخواست ثبت شد."))
        self.assertEqual(result.status, "review")

    def test_static_ui_and_bad_input(self):
        with self.client() as client:
            self.assertEqual(client.get("/").status_code, 200)
            self.assertEqual(client.get("/app.js").status_code, 200)
            self.assertEqual(client.post(EVENTS, json={"message": "x"}).status_code, 422)

    @staticmethod
    def completion(content):
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(content)}}]})


if __name__ == "__main__":
    unittest.main()
