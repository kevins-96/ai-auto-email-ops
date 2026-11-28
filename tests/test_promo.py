from pathlib import Path
from copy import deepcopy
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
        self.variation = None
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
                self.variation = deepcopy(payload["data"]["attributes"]["messages"][0]["variations"][0]["definition"])
                self.saved_campaign = {"id": "CampaignA", "attributes": {"definition": {"name": name}}}
                if self.timeout_after_create:
                    raise promo.APIError("timeout", uncertain=True)
                return {"data": self.saved_campaign}
        if method == "PATCH" and path_only == "/api/templates/TemplateA":
            self.template_payload["data"]["attributes"].update(deepcopy(payload["data"]["attributes"]))
            return {"data": {"id": "TemplateA"}}
        if method == "PATCH" and path_only == "/api/campaign-variations/VariationA":
            self.variation = deepcopy(payload["data"]["attributes"]["definition"])
            return {"data": {"id": "VariationA"}}
        if path_only == "/api/templates/TemplateA":
            return {"data": {"id": "TemplateA", "attributes": deepcopy(self.template_payload["data"]["attributes"])}}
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
                "included": [{"type": "campaign-variation", "id": "VariationA",
                              "attributes": {"definition": deepcopy(self.variation)}}],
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
        self.assertEqual(result["campaign_url"], "https://www.klaviyo.com/campaign/MessageA/wizard/1")
        self.assertEqual(result["template_editor_url"], "https://www.klaviyo.com/email-template-editor/TemplateA")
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

    def test_figma_import_keeps_brief_and_requires_new_confirmation(self):
        approval = promo.make_preview(self.folder, confirm=True)
        original, _, _ = promo.load_draft(self.folder)
        promo.bind_figma(self.folder, "ExampleFile", "1:2")
        path = self.folder / "content.json"
        promo.save_json(path, promo.read_json(path) | {"headline": "本地已经改过的标题"})
        result = promo.import_figma(self.folder, {
            "headline": original["headline"], "body": "本周末{offer}。", "button": "看看随行杯",
            "destination": "https://other.example.com/",
        }, promo.DEMO / "lifestyle.png", "阳光下的随行杯")
        revised, _, _ = promo.load_draft(self.folder)
        self.assertEqual(revised["headline"], "本地已经改过的标题")
        self.assertEqual(revised["destination"], original["destination"])
        self.assertEqual(revised["deadline"], original["deadline"])
        self.assertNotEqual(approval["hero"], result["hero"])
        self.assertFalse(result["confirmed"])

    def test_update_keeps_same_campaign_and_resolves_only_conflicting_field(self):
        api = FakeKlaviyo()
        promo.make_preview(self.folder, confirm=True)
        original = promo.publish(self.folder, api, "TestA", self.sender, "EmptyList")
        blocks = api.template_payload["data"]["attributes"]["definition"]["body"]["sections"][0]["rows"][0]["columns"][0]["blocks"]
        blocks[2]["data"]["content"] = blocks[2]["data"]["content"].replace("<h1>", "<h1>后台编辑 ")
        blocks[4]["data"]["content"] += "<p>后台页脚备注</p>"
        api.variation["details"]["preview_text"] = "后台预览文字"
        content_path = self.folder / "content.json"
        content = promo.read_json(content_path)
        promo.save_json(content_path, content | {"headline": "本地标题", "subject": "本地主题", "body": "本地正文"})
        with self.assertRaisesRegex(promo.WorkflowError, "先确认"):
            promo.update_draft(self.folder, api, "TestA")
        promo.make_preview(self.folder, confirm=True)
        reviewed = promo.update_draft(self.folder, api, "TestA", check=True)
        self.assertEqual(list(reviewed["conflicts"]), ["headline"])
        self.assertEqual(set(reviewed["changes"]), {"body", "subject"})
        self.assertFalse(any(method == "PATCH" for method, _ in api.calls))
        result = promo.update_draft(self.folder, api, "TestA", choices={
            "review": reviewed["review"], "fields": {"headline": "klaviyo"},
        })
        updated = api.template_payload["data"]["attributes"]["definition"]["body"]["sections"][0]["rows"][0]["columns"][0]["blocks"]
        self.assertEqual(result["id"], original["id"])
        self.assertIn("后台编辑", updated[2]["data"]["content"])
        self.assertIn("本地正文", updated[2]["data"]["content"])
        self.assertIn("后台页脚备注", updated[4]["data"]["content"])
        self.assertEqual(api.variation["details"]["preview_text"], "后台预览文字")
        self.assertEqual(api.variation["details"]["subject"], "本地主题")
        self.assertEqual(promo.update_draft(self.folder, api, "TestA")["updated"], [])
        self.assertEqual(api.calls.count(("POST", "/api/campaigns")), 1)
        self.assertEqual(api.calls.count(("PATCH", "/api/templates/TemplateA")), 1)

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
