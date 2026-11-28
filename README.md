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

3. 确认样稿后告诉 Codex「在我已配置的 Klaviyo 测试账号创建这期草稿」。它会校验账号 ID，回读草稿状态，交付活动和模板编辑器的直达链接。同一期再次提交会返回原草稿。

受众留空时，活动向导要求选择名单才能进入下一步。可以从模板编辑器直接切换桌面和手机预览、改字或换图。通过活动入口查看受众和投递设置。

每期的文件保存在 `runs/`。其中的 `brief.json`、`content.json` 和 `approval.json` 分别保存活动事实、当前稿和最后一次确认的内容。若网络在创建时中断，可重新发出同一期建稿请求，程序会先查找已有资源。结果仍不明确时，按提示到测试账号中按活动编号核对。

## Figma 和 Klaviyo 改稿

你可以直接说「把这期正文再短一点」。想在画板上改，就说「把这期放到 Figma」。Codex 会交付可编辑画板。修改画板的邮件标题、正文、按钮文字，或在「主图 · hero」图层替换 JPG / PNG 图片，然后说「按 Figma 这版更新邮件」。Codex 只带回自上次同步后在画板改过的字段，并给你看修改摘要和本地预览。折扣、截止时间和按钮目标从活动简报取得。邮件主题、收件箱预览文字在 Codex 里改。

看过差异后可以说「确认，更新这期 Klaviyo 测试草稿」。同一期会更新原有活动中的邮件。Klaviyo 手动调整过其他字段时会保留调整。同一项在两边都改过时，按弹窗选用其中一版。选用 Klaviyo 的内容会保存在远端版本，Codex 会在结果里标明采用了哪一版。

想用另一套素材练习，可以说「用晚照烛房的示例活动做一封促销邮件」。晚照烛房包含虚构品牌、活动和用 ChatGPT 生图生成的琥珀杯蜡烛商品图。

### 供 Codex 执行

1. 使用 `new-demo --brand candle` 开始晚照烛房演练，青岚器物使用 `new-demo`。试用其他品牌时参考它们的 `brand.json`、`example.json` 和商品素材。
2. 使用 `figma-data 活动编号` 取得活动数据和 `board` 关联。已有画板时返回直达链接，原样保留运营编辑。新画板优先复用本项目已有的演练文件，也可以用用户指定的可编辑 Figma Design 文件。按 Figma 官方插件相应 Skill 运行 `templates/figma-board.js`，把命令的 JSON 设为 `input`。用 `upload_assets` 把本期主图填到 `heroId`，确认可见后运行 `figma-bind 活动编号 文件编号 画板编号`。若重试时发现画板已创建，先检查现有主图，只有空图层才补图。不能写入时交付本地预览，保留当前稿。
3. 导入前，读取绑定画板并运行 `templates/figma-read.js`，把绑定的节点编号设为 `frameId`。将结果的 `content` 保存为 JSON。用 `download_assets` 取主图节点的原图，按 `imageHash` 匹配 `rawImages`。如果当前 Windows 终端下载的是空响应，用浏览器打开工具返回的临时图片地址，或用 Python `urllib.request.Request` 加浏览器的 `User-Agent` 下载。对照简报核对改写文案里的优惠、日期和商品条件。发现冲突先指出，请运营在简报或画板中修正。然后运行 `figma-import 活动编号 文案.json`，换图时附带 `--image 图片路径 --alt '图片描述'`，交付差异、预览和文案链接。保留指定图层名称。
4. 用户确认当前版本后运行 `confirm 活动编号`。获得更新测试草稿的授权后运行 `klaviyo-update 活动编号 --test-account --check`。若有 `conflicts`，用弹窗让用户选择各冲突字段，写入 `{"review": "返回的 review 值", "fields": {"字段名": "codex 或 klaviyo"}}`。然后运行 `klaviyo-update 活动编号 --test-account`，需要传入选择时附带 `--choices 选择文件.json`。复核更新结果，交付活动、模板编辑器和本地预览链接。需要创建首份草稿的活动继续用 `klaviyo-draft`。

维护时运行 `python -B -m unittest discover -s tests -v`。测试使用本地文件和模拟的 Klaviyo 响应。
