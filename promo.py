"""Local preview and Klaviyo test-draft workflow for one promo email."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
from html import escape
import json
import os
from pathlib import Path
import re
from string import Template
import sys
from tempfile import gettempdir
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
DEMO = ROOT / "demo"
RUNS = ROOT / "runs"
TEMPLATES = ROOT / "templates"
DEMO_ZONE = "America/Vancouver"
DEMO_LINK = "https://example.com/"
API = "https://a.klaviyo.com"
API_REVISION = "2026-10-15"
CAMPAIGNS_PAGE = "https://www.klaviyo.com/campaigns"
JSON_API = "application/vnd.api+json"
ACTIVITY_ID = re.compile(r"demo-\d{8}-[a-f0-9]{8}")
IMAGE_NAME = re.compile(r"images/[a-f0-9]{64}\.(jpg|png)")
MAIL_CONTENT = re.compile(
    r"<h1\b[^>]*>(?P<headline>.*?)</h1>\s*<p\b[^>]*>(?P<body>.*?)</p>\s*"
    r"<p\b[^>]*>(?P<offer_details>.*?)</p>", re.DOTALL
)
COPY_FIELDS = ("subject", "preheader", "headline", "body", "button", "alt")
FIGMA_FIELDS = ("headline", "body", "button")
CONFIRMATION = "approval.json"
PUBLISH_STATE = "klaviyo.json"
FIGMA_BOARD = "figma.json"


class WorkflowError(Exception):
    """A problem the operator can resolve."""


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")


def read_json(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise WorkflowError(f"无法读取 {path.name}，请检查文件是否存在、格式是否正确。") from None
    if not isinstance(data, dict):
        raise WorkflowError(f"{path.name} 需要保存为 JSON 对象。")
    return data


def save(path, data):
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temp.write_bytes(data)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def save_json(path, data):
    save(path, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


@contextmanager
def activity_lock(folder):
    # Keep the lock on the current machine, outside the synced activity folder.
    identity = os.path.normcase(str(folder.resolve())).encode("utf-8")
    token = hashlib.sha256(identity).hexdigest()
    lock_path = Path(gettempdir()) / f"promo-email-{token}.lock"
    with lock_path.open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise WorkflowError("这期活动正在处理，请等当前操作结束再试。") from None
        yield


def activity_folder(activity_id):
    if not ACTIVITY_ID.fullmatch(activity_id):
        raise WorkflowError("活动编号无效。可先查看已有活动。")
    folder = RUNS / activity_id
    if not folder.is_dir() or folder.resolve().parent != RUNS.resolve():
        raise WorkflowError("找不到这期活动。可先查看已有活动。")
    return folder


def vancouver():
    # Windows may have no system IANA time-zone database.
    with (DEMO / "America-Vancouver.tzif").open("rb") as source:
        return ZoneInfo.from_file(source, key=DEMO_ZONE)


def image_bytes(source):
    try:
        with source.open("rb") as file:
            raw = file.read(5_000_001)
    except OSError:
        raise WorkflowError("找不到图片。请从 Codex 附加或拖入 JPG / PNG 文件。") from None
    if len(raw) > 5_000_000:
        raise WorkflowError("图片超过 5 MB，请用较小的 JPG 或 PNG。")
    if raw.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") and raw.endswith(
        b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
    ):
        return raw, "png"
    if len(raw) > 24 and raw.startswith(b"\xff\xd8\xff") and raw.endswith(b"\xff\xd9"):
        return raw, "jpg"
    raise WorkflowError("图片不是可使用的 JPG 或 PNG，请换一张图。")


def stage_image(folder, content, source, alt):
    public_text("图片描述", alt)
    raw, kind = image_bytes(source)
    relative = f"images/{hashlib.sha256(raw).hexdigest()}.{kind}"
    target = folder / relative
    target.parent.mkdir(exist_ok=True)
    if not target.exists():
        save(target, raw)
    content.update(image=relative, alt=alt)


def pick_image(folder, content, source, alt):
    stage_image(folder, content, source, alt)
    save_json(folder / "content.json", content)


def new_demo(profile="tumbler"):
    assets = DEMO / "candle" if profile == "candle" else DEMO
    sample = read_json(assets / "example.json")
    now = datetime.now(vancouver())
    days_until_saturday = (5 - now.weekday()) % 7 or 7
    saturday = (now + timedelta(days=days_until_saturday)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    sunday = (saturday + timedelta(days=1)).replace(hour=23, minute=59)
    activity_id = f"demo-{now:%Y%m%d}-{uuid4().hex[:8]}"
    folder = RUNS / activity_id
    folder.mkdir(parents=True)
    brief = {field: sample[field] for field in ("name", "product", "discount_percent", "terms", "destination")}
    brief.update(start=saturday.isoformat(timespec="minutes"), deadline=sunday.isoformat(timespec="minutes"),
                 timezone=DEMO_ZONE, demo=True, demo_profile=profile)
    save_json(folder / "brief.json", brief)
    save_json(folder / "brand.json", read_json(assets / "brand.json"))
    pick_image(folder, sample["copy"], assets / "product.png", sample["product_alt"])
    return {"activity": activity_id, "folder": str(folder), **make_preview(folder)}


def public_text(label, value):
    if not isinstance(value, str) or not value.strip():
        raise WorkflowError(f"需要补充{label}。")
    if any(mark in value for mark in ("{{", "{%", "{#")):
        raise WorkflowError(f"{label}含有模板指令，请改成普通文字。")
    return value.strip()


def valid_https(value):
    if not isinstance(value, str) or any(character.isspace() or character == "\\" for character in value):
        return False
    try:
        url = urlsplit(value)
        if url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None:
            return False
        if url.port == 0:
            return False
        host = url.hostname.rstrip(".").encode("idna").decode("ascii")
        labels = host.split(".")
        return len(labels) > 1 and all(
            re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
            for label in labels
        )
    except ValueError:
        return False


def check_brief(brief):
    for key, label in (("name", "活动名称"), ("product", "商品"), ("terms", "优惠适用条件")):
        public_text(label, brief.get(key))
    discount = brief.get("discount_percent")
    if type(discount) is not int or not 1 <= discount <= 99:
        raise WorkflowError("请确认折扣。八折填写 20，九折填写 10。")
    if not valid_https(brief.get("destination")):
        raise WorkflowError("请提供以 https:// 开头的有效活动链接。")
    if brief.get("timezone") != DEMO_ZONE:
        raise WorkflowError(f"请将活动时区设为 {DEMO_ZONE}。")
    times = []
    for key, label in (("start", "活动开始时间"), ("deadline", "活动截止时间")):
        try:
            time_value = datetime.fromisoformat(brief.get(key) or "")
        except (TypeError, ValueError):
            raise WorkflowError(f"请补充{label}，并注明时区。") from None
        if time_value.utcoffset() is None or time_value.utcoffset() != time_value.astimezone(vancouver()).utcoffset():
            raise WorkflowError(f"请确认{label}的太平洋时区偏移。")
        times.append(time_value)
    if times[1] <= times[0]:
        raise WorkflowError("截止时间需要晚于开始时间。")
    return discount, times[1]


def offer_text(discount, language):
    if language == "en":
        return f"{discount}% off"
    rate = (100 - discount) / 10
    labels = "零一二三四五六七八九"
    return f"{labels[int(rate)] if rate.is_integer() else f'{rate:g}'}折"


def load_draft(folder):
    brief = read_json(folder / "brief.json")
    brand = read_json(folder / "brand.json")
    content = read_json(folder / "content.json")
    discount, deadline = check_brief(brief)
    for key, label in (("name", "品牌名称"), ("footer", "品牌页脚")):
        public_text(label, brand.get(key))
    if brand.get("language") not in ("zh-CN", "en"):
        raise WorkflowError("品牌语言请选择 zh-CN 或 en。")
    for key in ("accent", "paper", "canvas"):
        if not re.fullmatch(r"#[a-fA-F0-9]{6}", str(brand.get(key))):
            raise WorkflowError(f"请检查品牌色 {key}，格式示例为 #28483D。")

    english = brand["language"] == "en"
    offer = offer_text(discount, brand["language"])
    if english:
        deadline_text = f"{deadline:%Y-%m-%d %H:%M} Pacific Time"
    else:
        deadline_text = f"{deadline.year}年{deadline.month}月{deadline.day}日 {deadline:%H:%M}（太平洋时间）"
    labels = ("邮件主题", "收件箱预览文字", "邮件标题", "正文", "按钮文字", "图片描述")
    copy = {}
    for key, label in zip(COPY_FIELDS, labels):
        value = public_text(label, content.get(key))
        copy[key] = value.replace("{offer}", offer).replace("{deadline}", deadline_text)
    if not IMAGE_NAME.fullmatch(str(content.get("image"))):
        raise WorkflowError("请在场景图和商品图中选一张主图。")
    image = folder / content["image"]
    if not image.resolve().is_relative_to(folder.resolve()):
        raise WorkflowError("主图需要保存在活动文件夹内。")
    raw, kind = image_bytes(image)
    if image.name != f"{hashlib.sha256(raw).hexdigest()}.{kind}":
        raise WorkflowError("主图文件有变动，请重新选图。")

    data = dict(copy, offer=offer, deadline=deadline_text, terms=brief["terms"],
                destination=brief["destination"], activity=brief["name"], image=content["image"],
                demo=brief.get("demo") is True)
    digest = hashlib.sha256(encode([brief, brand, data])).hexdigest()
    return data, brand, digest


def is_confirmed(folder, digest):
    file = folder / CONFIRMATION
    return file.exists() and read_json(file).get("digest") == digest


def make_preview(folder, confirm=False):
    draft, brand, digest = load_draft(folder)
    if confirm:
        remember_delivered_version(folder, brand)
    confirmed = confirm or is_confirmed(folder, digest)
    status = "演示样稿" if draft["demo"] else "邮件样稿"
    status += " · 已确认" if confirmed else " · 待审"
    params = {key: escape(str(value)) for key, value in (draft | brand).items()}
    params.update(status=status, brand=escape(brand["name"]), demo_link=(
        '<span class="demo-link">示例链接 · example.com</span>'
        if draft["demo"] and draft["destination"] == DEMO_LINK else ""
    ))
    html = Template((TEMPLATES / "preview.html").read_text(encoding="utf-8-sig")).substitute(params)
    copy_text = (
        f"{status}\n{draft['activity']}\n\n"
        f"主题　{draft['subject']}\n收件箱预览　{draft['preheader']}\n\n"
        f"{draft['headline']}\n\n{draft['body']}\n\n"
        f"{draft['offer']}\n{draft['terms']}\n活动截止　{draft['deadline']}\n"
        f"按钮　{draft['button']}\n链接　{draft['destination']}\n"
        f"主图　{draft['image']}\n图片描述　{draft['alt']}\n"
    )
    preview_path = folder / "邮件预览.html"
    copy_path = folder / "文案.txt"
    save(preview_path, html.encode("utf-8"))
    save(copy_path, copy_text.encode("utf-8"))
    if confirm:
        save_json(folder / CONFIRMATION, {"digest": digest, "draft": draft,
                                          "confirmed_at": datetime.now(timezone.utc).isoformat()})
    return dict(preview=str(preview_path), copy=str(copy_path), hero=str(folder / draft["image"]),
                confirmed=confirmed)


def remember_delivered_version(folder, brand):
    path = folder / PUBLISH_STATE
    if not path.exists():
        return
    state = read_json(path)
    if state.get("draft") and not state.get("delivered"):
        approval = read_json(folder / CONFIRMATION)
        if approval["digest"] != state["digest"]:
            raise WorkflowError("缺少上次交接的版本，请先核对 Klaviyo 草稿。")
        state["delivered"] = {"draft": approval["draft"], "language": brand["language"]}
        save_json(path, state)


def figma_data(folder):
    draft, brand, _ = load_draft(folder)
    binding = folder / FIGMA_BOARD
    return {"activity": folder.name, "draft": draft, "brand": brand,
            "hero": str(folder / draft["image"]),
            "board": read_json(binding) if binding.exists() else None}


def bind_figma(folder, file_key, frame_id):
    if not valid_id(file_key) or not re.fullmatch(r"\d+[:-]\d+", frame_id):
        raise WorkflowError("Figma 文件或画板编号无效。")
    path = folder / FIGMA_BOARD
    node = frame_id.replace("-", ":")
    board = read_json(path) if path.exists() else {}
    if board.get("file_key") == file_key and board.get("frame_id") == node and "last_copy" in board:
        return board
    draft, _, _ = load_draft(folder)
    board = {"file_key": file_key, "frame_id": node,
             "url": f"https://www.figma.com/design/{file_key}?node-id={node.replace(':', '-')}",
             "last_copy": {field: draft[field] for field in FIGMA_FIELDS}, "last_image": draft["image"]}
    save_json(path, board)
    return board


def import_figma(folder, transcript, image=None, alt=None):
    binding = folder / FIGMA_BOARD
    if not binding.exists():
        raise WorkflowError("请先将这期与 Figma 画板关联。")
    board = read_json(binding)
    last_copy = board.get("last_copy", {})
    current, _, _ = load_draft(folder)
    path = folder / "content.json"
    content = read_json(path)
    changed = {}
    for field, label in zip(FIGMA_FIELDS, ("邮件标题", "正文", "按钮文字")):
        value = public_text(label, transcript.get(field))
        if value != current[field] and value != last_copy.get(field):
            changed[field] = {"before": current[field], "after": value}
            content[field] = value.replace(current["deadline"], "{deadline}").replace(current["offer"], "{offer}")
        last_copy[field] = value
    if image:
        candidate = content.copy()
        stage_image(folder, candidate, image, alt)
        if candidate["image"] != board.get("last_image"):
            for field in ("image", "alt"):
                if current[field] != candidate[field]:
                    changed[field] = {"before": current[field], "after": candidate[field]}
            content = candidate
        board["last_image"] = candidate["image"]
    if changed:
        save_json(path, content)
    board["last_copy"] = last_copy
    save_json(binding, board)
    return {"changes": changed, **make_preview(folder)}


class APIError(WorkflowError):
    def __init__(self, message, uncertain=False):
        super().__init__(message)
        self.uncertain = uncertain


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Klaviyo:
    def __init__(self, key):
        self.key = key
        self.opener = build_opener(NoRedirect())

    def request(self, method, path, payload=None, *, form=None):
        headers = {"Authorization": f"Klaviyo-API-Key {self.key}", "revision": API_REVISION,
                   "Accept": JSON_API}
        if form is not None:
            headers["Content-Type"], data = form
        elif payload is not None:
            headers["Content-Type"] = JSON_API
            data = encode(payload)
        else:
            data = None
        request = Request(API + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=25) as response:
                document = json.load(response)
                if not isinstance(document, dict) or "data" not in document:
                    raise ValueError
                return document
        except HTTPError as error:
            code = error.code
            detail = ""
            try:
                info = json.loads(error.read(8192)).get("errors", [])[0]
                if isinstance(info.get("detail"), str):
                    detail = " · " + info["detail"].replace(self.key, "[已隐藏]")[:200]
            except (OSError, ValueError, IndexError, TypeError, AttributeError):
                pass
            raise APIError(f"Klaviyo 返回 HTTP {code}{detail}。", uncertain=code >= 500 or code == 408) from None
        except (URLError, OSError, ValueError) as error:
            raise APIError("Klaviyo 请求超时、连接中断或返回无法读取的结果。",
                           uncertain=method == "POST") from error


def resource(document):
    item = document["data"]
    if not isinstance(item, dict) or not valid_id(item.get("id")):
        raise WorkflowError("Klaviyo 未返回有效的资源编号，请核对测试账号后重试。")
    return item


def valid_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value))


def multipart_image(image, name):
    raw, kind = image_bytes(image)
    boundary = uuid4().hex
    media = "image/jpeg" if kind == "jpg" else "image/png"
    data = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="name"\r\n\r\n{name}\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}.{kind}"\r\n'
        f"Content-Type: {media}\r\n\r\n"
    ).encode("ascii") + raw + f"\r\n--{boundary}--\r\n".encode("ascii")
    return (f"multipart/form-data; boundary={boundary}", data)


def native_template(name, draft, brand, image):
    source = image["attributes"].get("image_url")
    if not valid_https(source):
        raise WorkflowError("Klaviyo 尚未返回 HTTPS 图片地址，请稍后再试。")
    definition = read_json(TEMPLATES / "klaviyo.json")
    blocks = definition["body"]["sections"][0]["rows"][0]["columns"][0]["blocks"]
    heading, hero, text, button, footer = (block["data"] for block in blocks)
    heading["content"] = f"<p>{escape(brand['name'])}</p>"
    hero["properties"].update(src=source, asset_id=image["id"], alt_text=draft["alt"])
    parts = email_parts(draft, brand["language"])
    text["content"] = (
        f"<h1>{parts['headline']}</h1><p>{parts['body']}</p><p>{parts['offer_details']}</p>"
    )
    button.update(content=draft["button"], properties={"href": draft["destination"]})
    button["styles"]["background_color"] = brand["accent"]
    footer["content"] = (
        "<p>" + escape(brand["footer"]) + "<br>{{ organization.full_address }}<br>{% unsubscribe %}</p>"
    )
    return {"data": {"type": "template", "attributes": {
        "name": name, "editor_type": "SYSTEM_DRAGGABLE", "definition": definition,
    }}}


def email_parts(draft, language):
    deadline_label = "Offer ends" if language == "en" else "活动截止"
    return {
        "headline": escape(draft["headline"]),
        "body": escape(draft["body"]).replace("\n", "<br>"),
        "offer_details": (f"<strong>{escape(draft['offer'])}</strong><br>{escape(draft['terms'])}"
                          f"<br>{deadline_label} {escape(draft['deadline'])}"),
    }


def campaign_payload(name, draft, sender, template_id, audience_id):
    attributes = {
        "definition": {"name": name, "builder": "wizard"},
        "audiences": [{
            "name": "测试受众", "temporary_id": "review-audience",
            "included": [audience_id] if audience_id else [], "excluded": [],
        }],
        "messages": [{
            "audience_temporary_id": "review-audience", "name": "促销邮件",
            "variations": [{"definition": {"name": "促销邮件", "details": {
                "channel": "email", "subject": draft["subject"], "preview_text": draft["preheader"],
                "from_email": sender[0], "from_label": sender[1], "template_id": template_id,
            }}}],
        }],
    }
    return {"data": {"type": "campaign", "attributes": attributes}}


def existing_resource(api, path, name, match_marker=None):
    comparison = "contains" if match_marker else "equals"
    expression = f"{comparison}(name,{json.dumps(match_marker or name)})"
    response = api.request("GET", path + "?" + urlencode({"filter": expression}))
    items = response["data"]
    matches = []
    for item in items:
        attributes = item.get("attributes", {})
        actual_name = attributes.get("definition", {}).get("name") if match_marker else attributes.get("name")
        if actual_name == name:
            matches.append(item)
    if len(matches) > 1 or (response.get("links") or {}).get("next"):
        raise WorkflowError(f"发现多条可能相关的 Klaviyo 记录，请先核对 {name}。")
    return resource({"data": matches[0]}) if matches else None


def ensure_resource(api, path, state_path, state, stage, name, create, *, marker=None):
    resources = state["resources"]
    progress = resources.get(stage)
    if progress and "id" in progress:
        return progress
    previous = existing_resource(api, path, name, match_marker=marker)
    if previous is None and progress:
        raise WorkflowError(f"上次写入 {name} 的结果暂未查明。请到 Klaviyo 核对后重新运行；程序会先查找已有资源。")
    if previous is None:
        resources[stage] = {"pending": True}
        save_json(state_path, state)
        try:
            previous = resource(create())
        except APIError as error:
            if error.uncertain:
                raise WorkflowError(f"{error} 已保存进度，再运行时会先查找 {name}。") from None
            del resources[stage]
            save_json(state_path, state)
            raise
    resources[stage] = {"id": previous["id"], "attributes": previous.get("attributes", {})}
    save_json(state_path, state)
    return resources[stage]


def verify_draft(api, campaign_id, template_id, *, for_update=False):
    result = api.request("GET", f"/api/campaigns/{campaign_id}?include=campaign-messages")
    messages = [item for item in result.get("included", []) if item.get("type") == "campaign-message"]
    if not messages:
        relationships = resource(result).get("relationships", {})
        ids = (relationships.get("campaign-messages") or {}).get("data") or []
        if len(ids) == 1 and valid_id(ids[0].get("id")):
            messages = [resource(api.request("GET", f"/api/campaign-messages/{ids[0]['id']}"))]
    if len(messages) != 1 or not valid_id(messages[0].get("id")):
        raise WorkflowError("活动已创建，暂未查到唯一的邮件消息。请在 Klaviyo 核对后再试。")
    message_id = messages[0]["id"]
    response = api.request("GET", f"/api/campaign-messages/{message_id}?include=campaign-variations")
    message = resource(response)
    status = message.get("attributes", {}).get("definition", {}).get("status")
    if str(status).lower() != "draft":
        raise WorkflowError("Klaviyo 尚未确认草稿状态，请到活动列表核对。")
    variations = [item for item in response.get("included", []) if item.get("type") == "campaign-variation"]
    if not variations:
        relationships = message.get("relationships", {})
        ids = (relationships.get("campaign-variations") or {}).get("data") or []
        if len(ids) == 1 and valid_id(ids[0].get("id")):
            variations = [resource(api.request("GET", f"/api/campaign-variations/{ids[0]['id']}"))]
    if len(variations) != 1:
        raise WorkflowError("活动已创建，暂未确认其中的邮件内容。请核对后再试。")
    details = variations[0].get("attributes", {}).get("definition", {}).get("details") or {}
    attached_id = details.get("template_id")
    if details.get("channel") != "email" or not valid_id(attached_id):
        raise WorkflowError("活动已创建，暂未确认原生邮件模板已绑定。请在 Klaviyo 核对。")
    if attached_id != template_id:
        attached = resource(api.request("GET", f"/api/templates/{attached_id}"))
        if attached.get("attributes", {}).get("editor_type") != "SYSTEM_DRAGGABLE":
            raise WorkflowError("活动已创建，但绑定模板无法确认为原生拖拽模板。")
    if for_update:
        if not valid_id(variations[0].get("id")):
            raise WorkflowError("Klaviyo 未返回邮件版本编号。")
        return message_id, attached_id, variations[0]
    return message_id, attached_id


def draft_links(draft):
    result = {**draft, "campaign_url": f"https://www.klaviyo.com/campaign/{draft['message_id']}/wizard/1"}
    template_id = draft.get("template_id")
    if template_id:
        result["template_editor_url"] = f"https://www.klaviyo.com/email-template-editor/{template_id}"
    return result


def publish(folder, api, account_id, sender, audience_id=None):
    state_path = folder / PUBLISH_STATE
    state = read_json(state_path) if state_path.exists() else {}
    if state.get("account_id", account_id) != account_id:
        raise WorkflowError("这期活动已关联另一个测试账号。请使用原账号或新建演练。")
    if state.get("draft"):
        return draft_links(state["draft"])
    draft, brand, digest = load_draft(folder)
    if not draft["demo"]:
        raise WorkflowError("联调只接受演示样稿。")
    if not is_confirmed(folder, digest):
        raise WorkflowError("请先确认当前版本的文案与图片。")
    if state.get("digest", digest) != digest:
        raise WorkflowError("这期已经开始联调。请恢复原确认版本后重试，或为修改版新建一轮演练。")
    accounts = api.request("GET", "/api/accounts")["data"]
    if [item.get("id") for item in accounts] != [account_id]:
        raise WorkflowError("API 密钥与指定的 Klaviyo 测试账号不匹配。")

    if not state:
        state = {"account_id": account_id, "digest": digest, "resources": {}}
    activity_id = folder.name
    draft_name = f"[演示 {activity_id}] {draft['activity']}"
    image_name = f"{activity_id}-hero"
    template_name = f"{activity_id}-template"
    image_form = multipart_image(folder / draft["image"], image_name)
    image = ensure_resource(api, "/api/images", state_path, state, "image", image_name,
                            lambda: api.request("POST", "/api/image-upload", form=image_form))
    if not valid_https(image["attributes"].get("image_url")):
        image = resource(api.request("GET", f"/api/images/{image['id']}"))
    template_body = native_template(template_name, draft, brand, image)
    template = ensure_resource(api, "/api/templates", state_path, state, "template", template_name,
                               lambda: api.request("POST", "/api/templates", template_body))
    if template["attributes"].get("editor_type") != "SYSTEM_DRAGGABLE":
        remote = resource(api.request("GET", f"/api/templates/{template['id']}"))
        if remote.get("attributes", {}).get("editor_type") != "SYSTEM_DRAGGABLE":
            raise WorkflowError("Klaviyo 未确认原生拖拽模板类型。")
    campaign_body = campaign_payload(draft_name, draft, sender, template["id"], audience_id)
    campaign = ensure_resource(api, "/api/campaigns", state_path, state, "campaign", draft_name,
                               lambda: api.request("POST", "/api/campaigns", campaign_body),
                               marker=activity_id)
    message_id, attached_id = verify_draft(api, campaign["id"], template["id"])
    state["draft"] = {"status": "draft", "name": draft_name, "id": campaign["id"],
                      "message_id": message_id, "template_id": attached_id, "campaigns_page": CAMPAIGNS_PAGE}
    state["delivered"] = {"draft": draft, "language": brand["language"]}
    save_json(state_path, state)
    return draft_links(state["draft"])


def remote_email(api, state):
    delivery = state["draft"]
    _, template_id, variation = verify_draft(api, delivery["id"], delivery["template_id"], for_update=True)
    if template_id != delivery["template_id"]:
        raise WorkflowError("活动绑定的模板已被更换，请先在 Klaviyo 核对模板。")
    attrs = resource(api.request("GET", f"/api/templates/{template_id}?additional-fields%5Btemplate%5D=definition"))["attributes"]
    if attrs["editor_type"] != "SYSTEM_DRAGGABLE":
        raise WorkflowError("这期草稿需要使用原生拖拽模板。")
    definition = attrs["definition"]
    blocks = [block for section in definition["body"]["sections"] for row in section["rows"]
              for column in row["columns"] for block in column["blocks"]]
    managed = {}
    previous_ids = state["delivered"].get("block_ids", {})
    for role, kind in (("copy", "text"), ("hero", "image"), ("button", "button")):
        candidates = [block for block in blocks if block["type"] == kind and (
            role != "copy" or MAIL_CONTENT.search(block["data"].get("content", ""))
        )]
        block_id = previous_ids.get(role)
        matches = [block for block in candidates if block_id and block.get("id") == block_id]
        if not matches and len(candidates) > 1 and role == "hero":
            asset_id = state["delivered"].get("remote", {}).get("hero", {}).get("asset_id")
            asset_id = asset_id or state["resources"]["image"]["id"]
            matches = [block for block in candidates if block["data"]["properties"].get("asset_id") == asset_id]
        if not matches:
            matches = candidates
        if len(matches) != 1:
            raise WorkflowError(f"Klaviyo 中无法定位原来的邮件区块（{role}）。请先在编辑器核对结构。")
        managed[role] = matches[0]
    body = MAIL_CONTENT.search(managed["copy"]["data"]["content"])
    hero = managed["hero"]["data"]["properties"]
    button = managed["button"]["data"]
    details = variation["attributes"]["definition"]["details"]
    fields = body.groupdict() | {
        "button": button["content"], "destination": button["properties"].get("href"),
        "hero": {key: hero.get(key) for key in ("asset_id", "src", "alt_text")},
        "subject": details.get("subject"), "preheader": details.get("preview_text"),
    }
    return template_id, definition, managed, body, variation, fields


def delivery_fields(draft, language):
    return email_parts(draft, language) | {key: draft[key] for key in (
        "button", "destination", "subject", "preheader"
    )} | {"hero": {"image": draft["image"], "alt_text": draft["alt"]}}


def hero_fields(asset, alt):
    return {"asset_id": asset["id"], "src": asset["attributes"]["image_url"], "alt_text": alt}


def update_draft(folder, api, account_id, *, check=False, choices=None):
    path = folder / PUBLISH_STATE
    state = read_json(path) if path.exists() else {}
    if not state.get("draft") or state["account_id"] != account_id:
        raise WorkflowError("请先在当前 Klaviyo 测试账号创建这期草稿。")
    draft, brand, digest = load_draft(folder)
    if not draft["demo"] or not is_confirmed(folder, digest):
        raise WorkflowError("请先确认当前演示文案与图片。")
    if [item.get("id") for item in api.request("GET", "/api/accounts")["data"]] != [account_id]:
        raise WorkflowError("API 密钥与指定的 Klaviyo 测试账号不匹配。")
    if not state.get("delivered"):
        remember_delivered_version(folder, brand)
        state = read_json(path)

    delivered = state["delivered"]
    previous = delivery_fields(delivered["draft"], delivered["language"])
    desired = delivery_fields(draft, brand["language"])
    observed = delivered.get("remote") or (previous | {
        "hero": hero_fields(state["resources"]["image"], delivered["draft"]["alt"]),
    })
    template_id, definition, blocks, body, variation, current = remote_email(api, state)
    signature = hashlib.sha256(encode([digest, template_id, current])).hexdigest()
    if choices and choices.get("review") != signature:
        raise WorkflowError("草稿或确认稿有新变动，请重新查看差异后选择。")

    updates, conflicts, preserved = {}, {}, {}
    choices_by_field = (choices or {}).get("fields", {})
    source = folder / draft["image"]
    image_stage = f"hero-{source.stem}"
    reuse = state["resources"].get(image_stage)
    if draft["image"] == delivered["draft"]["image"]:
        plan_hero = observed["hero"] | {"alt_text": draft["alt"]}
    elif reuse and reuse.get("id"):
        plan_hero = hero_fields(reuse, draft["alt"])
    else:
        plan_hero = desired["hero"]
    targets = desired | {"hero": plan_hero}
    for field, value in targets.items():
        from_brief = field in ("offer_details", "destination")
        if current[field] == value:
            continue
        if desired[field] == previous[field] and not from_brief:
            preserved[field] = current[field]
            continue
        choice = choices_by_field.get(field)
        if current[field] == observed[field] or from_brief or choice == "codex":
            updates[field] = value
        elif choice == "klaviyo":
            preserved[field] = current[field]
        else:
            conflicts[field] = {"klaviyo": current[field], "codex": value}

    result = draft_links(state["draft"] | {"template_id": template_id})
    if check or conflicts:
        return result | {"review": signature, "changes": updates, "conflicts": conflicts, "preserved": preserved}

    if "hero" in updates and "image" in updates["hero"]:
        name = f"{folder.name}-{image_stage}"
        asset = ensure_resource(api, "/api/images", path, state, image_stage, name,
                                lambda: api.request("POST", "/api/image-upload", form=multipart_image(source, name)))
        updates["hero"] = hero_fields(asset, draft["alt"])

    uses_template = updates.keys() & {"headline", "body", "offer_details", "hero", "button", "destination"}
    if uses_template:
        text = body.string
        for field in reversed(("headline", "body", "offer_details")):
            if field in updates:
                start, end = body.span(field)
                text = text[:start] + updates[field] + text[end:]
        blocks["copy"]["data"]["content"] = text
        if "hero" in updates:
            blocks["hero"]["data"]["properties"].update(updates["hero"])
        if "button" in updates:
            blocks["button"]["data"]["content"] = updates["button"]
        if "destination" in updates:
            blocks["button"]["data"]["properties"]["href"] = updates["destination"]
        api.request("PATCH", f"/api/templates/{template_id}", {"data": {
            "type": "template", "id": template_id, "attributes": {"definition": definition},
        }})

    inbox = {key: updates[field] for field, key in (("subject", "subject"), ("preheader", "preview_text"))
             if field in updates}
    if inbox:
        variation_id = variation["id"]
        variation_body = variation["attributes"]["definition"]
        variation_body["details"].update(inbox)
        api.request("PATCH", f"/api/campaign-variations/{variation_id}", {"data": {
            "type": "campaign-variation", "id": variation_id, "attributes": {"definition": variation_body},
        }})

    if updates:
        template_id, _, blocks, _, _, current = remote_email(api, state)
        if any(current[field] != value for field, value in updates.items()):
            raise WorkflowError("Klaviyo 回读结果与本次确认有差异，请核对草稿。")
    state["digest"] = digest
    state["draft"]["template_id"] = template_id
    state["delivered"] = {"draft": draft, "language": brand["language"], "remote": current,
                          "block_ids": {role: block.get("id") for role, block in blocks.items()}}
    save_json(path, state)
    return draft_links(state["draft"]) | {"updated": list(updates), "preserved": preserved}


def klaviyo_from_env(folder, action="draft", *, check=False, choices=None):
    options = {name: os.environ.get(f"KLAVIYO_TEST_{name}", "").strip()
               for name in ("API_KEY", "ACCOUNT_ID", "FROM_EMAIL", "FROM_NAME", "EMPTY_LIST_ID")}
    if not options["API_KEY"] or not valid_id(options["ACCOUNT_ID"]):
        raise WorkflowError("请先在 Windows 配置独立测试账号的 API 密钥和账号 ID。")
    api = Klaviyo(options["API_KEY"])
    if action == "update":
        return update_draft(folder, api, options["ACCOUNT_ID"], check=check, choices=choices)
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", options["FROM_EMAIL"]):
        raise WorkflowError("请设置测试账号可以使用的发件地址。")
    sender_name = public_text("测试发件人名称", options["FROM_NAME"])
    audience_id = options["EMPTY_LIST_ID"] or None
    if audience_id is not None and not valid_id(audience_id):
        raise WorkflowError("测试空名单 ID 格式无效。")
    return publish(folder, api, options["ACCOUNT_ID"],
                   (options["FROM_EMAIL"], sender_name), audience_id)


def cli():
    parser = argparse.ArgumentParser(description="青岚器物促销邮件演练")
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("new-demo", help="用内置资料开始演练")
    demo.add_argument("--brand", choices=("tumbler", "candle"), default="tumbler")
    commands.add_parser("list", help="查看演练活动")
    for name in ("preview", "confirm", "select-image", "figma-data", "figma-bind", "figma-import",
                 "klaviyo-draft", "klaviyo-update"):
        command = commands.add_parser(name)
        command.add_argument("activity")
        if name == "select-image":
            selection = command.add_mutually_exclusive_group(required=True)
            selection.add_argument("image", nargs="?", type=Path)
            selection.add_argument("--product", action="store_true")
            selection.add_argument("--lifestyle", action="store_true")
            command.add_argument("--alt")
        if name in ("klaviyo-draft", "klaviyo-update"):
            command.add_argument("--test-account", action="store_true", required=True)
        if name == "klaviyo-update":
            command.add_argument("--check", action="store_true")
            command.add_argument("--choices", type=Path)
        if name == "figma-bind":
            command.add_argument("file_key")
            command.add_argument("frame_id")
        if name == "figma-import":
            command.add_argument("transcript", type=Path)
            command.add_argument("--image", type=Path)
            command.add_argument("--alt")
    args = parser.parse_args()
    if args.command == "new-demo":
        return new_demo(args.brand)
    if args.command == "list":
        return {"activities": [path.name for path in sorted(RUNS.glob("demo-*"), reverse=True)
                               if path.is_dir() and ACTIVITY_ID.fullmatch(path.name)]}
    folder = activity_folder(args.activity)
    with activity_lock(folder):
        if args.command == "klaviyo-draft":
            return klaviyo_from_env(folder)
        if args.command == "klaviyo-update":
            choices = read_json(args.choices) if args.choices else None
            return klaviyo_from_env(folder, "update", check=args.check, choices=choices)
        if args.command == "figma-data":
            return figma_data(folder)
        if args.command == "figma-bind":
            return bind_figma(folder, args.file_key, args.frame_id)
        if args.command == "figma-import":
            return import_figma(folder, read_json(args.transcript), args.image, args.alt)
        if args.command == "select-image":
            profile = read_json(folder / "brief.json").get("demo_profile")
            assets = DEMO / "candle" if profile == "candle" else DEMO
            sample = read_json(assets / "example.json")
            source, alt = args.image, args.alt
            if args.product:
                source, alt = assets / "product.png", sample["product_alt"]
            if args.lifestyle:
                if "lifestyle_alt" not in sample:
                    raise WorkflowError("这套演练只有自带商品图。可以用商品图，或在 Codex 生成新的场景图。")
                source, alt = assets / "lifestyle.png", sample["lifestyle_alt"]
            content = read_json(folder / "content.json")
            pick_image(folder, content, source, alt)
            return {"activity": args.activity, "hero": str(folder / content["image"])}
        return {"activity": args.activity, **make_preview(folder, confirm=args.command == "confirm")}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(cli(), ensure_ascii=False, indent=2))
    except WorkflowError as error:
        print(error, file=sys.stderr)
        sys.exit(1)
    except OSError:
        print("无法读取或保存文件。请检查项目目录权限，再运行当前步骤。", file=sys.stderr)
        sys.exit(1)
