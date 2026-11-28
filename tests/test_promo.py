from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import promo


class FakeKlaviyo:
    def __init__(self, timeout_after_create=False, reject_campaign=False):
        self.calls = []
        self.saved_campaign = None
        self.template_payload = None
        self.campaign_payload = None
        self.timeout_after_create = timeout_after_create
        self.reject_campaign = reject_campaign

    def request(self, method, path, payload=None, *, form=None):
        path_only = urlsplit(path).path
        self.calls.append((method, path_only))
        if method == "POST":
            if path_only == "/api/image-upload":
                assert form[0].startswith("multipart/form-data; boundary=")
                assert b'Content-Disposition: form-data; name="file";' in form[1]
                return {"data": {"id": "AssetA", "attributes": {"image_url": "https://cdn.example.com/hero.png"}}}
            if path_only == "/api/templates":
                self.template_payload = payload
                return {"data": {"id": "TemplateA", "attributes": {"editor_type": "SYSTEM_DRAGGABLE"}}}
            if path_only == "/api/campaigns":
                self.campaign_payload = payload
                if self.reject_campaign:
                    raise promo.APIError("空受众被拒绝", uncertain=False)
                assert not self.saved_campaign, "duplicate campaign creation"
                name = payload["data"]["attributes"]["definition"]["name"]
                self.saved_campaign = {"id": "CampaignA", "attributes": {"definition": {"name": name}}}
                if self.timeout_after_create:
                    raise promo.APIError("timeout", uncertain=True)
                return {"data": self.saved_campaign}
        if path_only == "/api/accounts":
            return {"data": [{"id": "TestA"}]}
        if path_only in ("/api/images", "/api/templates"):
            return {"data": []}
        if path_only == "/api/campaigns":
            return {"data": [self.saved_campaign] if self.saved_campaign else []}
        if path_only == "/api/campaigns/CampaignA":
            return {"data": self.saved_campaign, "included": [{"type": "campaign-message", "id": "MessageA"}]}
        if path_only == "/api/campaign-messages/MessageA":
            return {
                "data": {"id": "MessageA", "attributes": {"definition": {"status": "draft"}}},
                "included": [{"type": "campaign-variation",
                              "attributes": {"definition": {"details": {
                                  "channel": "email", "template_id": "TemplateA",
                              }}}}],
            }
        raise AssertionError(f"Unexpected API call: {method} {path}")


class PromoTests(unittest.TestCase):
    sender = ("team@example.com", "演示")

    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(promo, "RUNS", Path(tmp)))
        self.folder = Path(promo.new_demo()["folder"])
        self.brief_path = self.folder / "brief.json"
        self.preview_path = self.folder / "邮件预览.html"

    def test_local_review_and_discount_follow_brief(self):
        content = promo.read_json(self.folder / "content.json")
        start = promo.datetime.fromisoformat(promo.read_json(self.brief_path)["start"])
        self.assertEqual(start.weekday(), 5)
        self.assertGreater(start, promo.datetime.now(promo.vancouver()))
        first = self.preview_path.read_text(encoding="utf-8")
        self.assertIn("八折", first)
        self.assertIn("示例链接 · example.com", first)
        self.assertIn("桌面", first)
        self.assertIn("手机", first)
        self.assertIn(content["image"], first)
        promo.make_preview(self.folder, confirm=True)
        brief = promo.read_json(self.brief_path)
        brief["discount_percent"] = 10
        promo.save_json(self.brief_path, brief)
        second = promo.make_preview(self.folder)
        self.assertFalse(second["confirmed"])
        updated_html = self.preview_path.read_text(encoding="utf-8")
        self.assertIn("九折", updated_html)
        self.assertNotIn("八折", updated_html)
        approved = promo.read_json(self.folder / promo.CONFIRMATION)["draft"]
        self.assertEqual(approved["offer"], "八折")
        self.assertTrue(promo.make_preview(self.folder, confirm=True)["confirmed"])

    def test_invalid_brief_preserves_preview_and_approval(self):
        promo.make_preview(self.folder, confirm=True)
        preview_bytes = self.preview_path.read_bytes()
        approval_bytes = (self.folder / promo.CONFIRMATION).read_bytes()
        brief = promo.read_json(self.brief_path)
        for key, value, message in (("deadline", "", "活动截止时间"),
                                    ("destination", "javascript:alert(1)", "活动链接"),
                                    ("destination", "https://example..com/", "活动链接")):
            with self.subTest(key=key):
                promo.save_json(self.brief_path, brief | {key: value})
                with self.assertRaisesRegex(promo.WorkflowError, message):
                    promo.make_preview(self.folder)
                self.assertEqual(self.preview_path.read_bytes(), preview_bytes)
                self.assertEqual((self.folder / promo.CONFIRMATION).read_bytes(), approval_bytes)

    def test_select_lifestyle_and_fall_back_to_product(self):
        path = self.folder / "content.json"
        product = promo.read_json(path)["image"]
        content = promo.read_json(path)
        promo.pick_image(self.folder, content, promo.DEMO / "lifestyle.png", "场景图")
        self.assertNotEqual(promo.read_json(path)["image"], product)
        with self.assertRaisesRegex(promo.WorkflowError, "JPG 或 PNG"):
            promo.pick_image(self.folder, content, self.brief_path, "错误格式")
        self.assertEqual(promo.read_json(path), content)
        promo.pick_image(self.folder, content, promo.DEMO / "product.png", "商品图")
        self.assertEqual(promo.read_json(path)["image"], product)

    def test_publication_requires_confirmation_and_correct_account(self):
        api = FakeKlaviyo()
        with self.assertRaisesRegex(promo.WorkflowError, "先确认"):
            promo.publish(self.folder, api, "Wrong", self.sender)
        self.assertEqual(api.calls, [])
        promo.make_preview(self.folder, confirm=True)
        with self.assertRaisesRegex(promo.WorkflowError, "账号不匹配"):
            promo.publish(self.folder, api, "Wrong", self.sender)
        self.assertEqual(api.calls, [("GET", "/api/accounts")])

    def test_timeout_after_campaign_creation_recovers_without_duplicate(self):
        promo.make_preview(self.folder, confirm=True)
        api = FakeKlaviyo(timeout_after_create=True)
        with self.assertRaisesRegex(promo.WorkflowError, "已保存进度"):
            promo.publish(self.folder, api, "TestA", self.sender)
        result = promo.publish(self.folder, api, "TestA", self.sender)
        self.assertEqual(result["status"], "draft")
        self.assertEqual(result["id"], "CampaignA")
        self.assertEqual(promo.publish(self.folder, api, "TestA", self.sender), result)
        self.assertEqual([call for call in api.calls if call[0] == "POST"],
                         [("POST", "/api/image-upload"), ("POST", "/api/templates"),
                          ("POST", "/api/campaigns")])
        native = api.template_payload["data"]["attributes"]
        self.assertEqual(native["editor_type"], "SYSTEM_DRAGGABLE")
        blocks = native["definition"]["body"]["sections"][0]["rows"][0]["columns"][0]["blocks"]
        self.assertEqual([block["type"] for block in blocks], ["text", "image", "text", "button", "text"])
        self.assertIn("{% unsubscribe %}", blocks[-1]["data"]["content"])
        self.assertEqual(blocks[3]["data"]["properties"]["href"], promo.DEMO_LINK)

    def test_definite_rejection_can_retry_with_empty_test_list(self):
        promo.make_preview(self.folder, confirm=True)
        api = FakeKlaviyo(reject_campaign=True)
        with self.assertRaisesRegex(promo.WorkflowError, "空受众被拒绝"):
            promo.publish(self.folder, api, "TestA", self.sender)
        api.reject_campaign = False
        result = promo.publish(self.folder, api, "TestA", self.sender, "EmptyList")
        self.assertEqual(result["id"], "CampaignA")
        request = api.campaign_payload["data"]["attributes"]
        self.assertEqual(request["audiences"][0]["included"], ["EmptyList"])
        self.assertEqual(api.calls.count(("POST", "/api/image-upload")), 1)
        self.assertEqual(api.calls.count(("POST", "/api/templates")), 1)

    def test_uncertain_upload_with_no_match_is_not_replayed(self):
        promo.make_preview(self.folder, confirm=True)
        api = FakeKlaviyo()
        original = api.request

        def fail_upload(method, path, payload=None, *, form=None):
            if (method, path) == ("POST", "/api/image-upload"):
                api.calls.append((method, path))
                raise promo.APIError("timeout", uncertain=True)
            return original(method, path, payload, form=form)

        api.request = fail_upload
        with self.assertRaisesRegex(promo.WorkflowError, "已保存进度"):
            promo.publish(self.folder, api, "TestA", self.sender)
        with self.assertRaisesRegex(promo.WorkflowError, "结果暂未查明"):
            promo.publish(self.folder, api, "TestA", self.sender)
        self.assertEqual(api.calls.count(("POST", "/api/image-upload")), 1)


if __name__ == "__main__":
    unittest.main()
