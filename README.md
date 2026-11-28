# 青岚器物促销邮件演练

在 Codex 中打开本项目，发一句 **用示例活动做一封促销邮件**。项目自带虚构品牌、商品图和活动资料，可以直接做第一次演练。

## 在对话里操作

1. 先看 Codex 给出的文案和主图。可以说「用场景图」「换回商品图」或拖入 ChatGPT Images 的成图。
2. 点开 Codex 返回的 `邮件预览.html`。在浏览器中可以切换「桌面」和「手机」。预览中标注的按钮指向示例网站。
3. 试着说「把折扣改成九折，正文再短一点」。看完更新后的预览，发一句「确认这一版」即可保存确认版本。

**活动简报**是商品、折扣、截止时间和链接的来源。**待审稿**是当前文案和图片。**Klaviyo 草稿**是在测试账号里创建后，可以继续拖拽编辑的邮件。

示例包含由 OpenAI 内置生图生成的[商品图](demo/product.png)和[场景图](demo/lifestyle.png)，以及[图片提示词](demo/图片提示词.md)。活动按照温哥华时区生成未来的周末日期。时区数据取自 Python 的 `tzdata 2026.6`，随项目附带，因此也可在 Windows 的标准 Python 中运行。

## Klaviyo 测试账号联调

本地演练可以独立使用。需要检查 Klaviyo 原生编辑时，先准备一个你有权限使用的独立测试账号，并确认它允许使用 API 和测试发件身份。[Klaviyo 测试账号说明](https://developers.klaviyo.com/en/docs/create_a_test_account)

1. 在测试账号创建限域私钥。权限需要 `accounts:read`，以及 `images`、`templates`、`campaigns` 各自的 `read` 和 `write`。[Klaviyo API 入门](https://developers.klaviyo.com/en/docs/get_started)
2. 在 Windows 开始菜单搜索「编辑帐户的环境变量」，添加下面的用户变量，然后重开 Codex。密钥只填在本机设置里。

   | 变量 | 填写内容 |
   |---|---|
   | `KLAVIYO_TEST_API_KEY` | 独立测试账号私钥 |
   | `KLAVIYO_TEST_ACCOUNT_ID` | 独立测试账号的账号 ID |
   | `KLAVIYO_TEST_FROM_EMAIL` | 测试账号允许使用的发件地址 |
   | `KLAVIYO_TEST_FROM_NAME` | 测试发件人显示名称 |
   | `KLAVIYO_TEST_EMPTY_LIST_ID` | 仅当账号拒绝空受众时，填一个专用空名单的 ID |

3. 确认样稿后告诉 Codex「在我已配置的 Klaviyo 测试账号创建这期草稿」。它会校验账号 ID，回读草稿状态，交付活动列表入口和搜索用的活动名。进入草稿可以改文字、换图和检查测试受众。同一期再次提交会返回原草稿。

每期的文件保存在 `runs/`。其中的 `brief.json`、`content.json` 和 `approval.json` 分别保存活动事实、当前稿和最后一次确认的内容。若网络在创建时中断，可重新发出同一期建稿请求，程序会先查找已有资源。结果仍不明确时，按提示到测试账号中按活动编号核对。

维护时运行 `python -B -m unittest discover -s tests -v`。测试使用本地文件和模拟的 Klaviyo 响应。
