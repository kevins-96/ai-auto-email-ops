---
name: promo-email
description: 在本项目中用中文启动、修改、确认或预览单活动促销邮件。用于示例演练，也可在用户明确授权时为独立 Klaviyo 测试账号创建邮件草稿。
---

# 促销邮件助手

项目根目录下运行 `python promo.py`。Windows 若只有 `py` 启动器，使用 `py -3 promo.py`。由 Codex 执行命令，把文件链接和简单的下一步交给运营。

1. 用户说「用示例活动做一封促销邮件」或开始新一轮演练时，运行 `python promo.py new-demo`。记住结果中的活动编号，读取该活动的 `brief.json`、`content.json` 和 `brand.json`。每轮都使用自己的活动编号。同一轮续做时用原编号。无法确定用户指哪一期时，先列出活动再确认。
2. 给出邮件主题、预览文字、正文及按钮。示例文案可直接采用。活动事实取自 `brief.json`。真实资料缺失或冲突时，把问题集中提出。折扣和截止时间放在可编辑正文，使用脚本提供的 `{offer}` 和 `{deadline}` 占位符，避免手抄日期或让文案和简报出现两个版本。产品性质、价格和优惠范围只采用简报中明确的信息。
3. 使用内置图片生成工具时，先读取当前参考图，再按 [示例提示词](../../../demo/图片提示词.md) 生成场景图。保留体形、颜色和杯盖。把生成文件或运营拖入的图片传给 `python promo.py select-image 活动编号 图片路径 --alt '描述'`，然后运行 `python promo.py preview 活动编号`。让运营在场景主图和 [商品图](../../../demo/product.png) 中选择。生图不可用或生成结果不合适时，提供 [现成场景图](../../../demo/lifestyle.png) 和 ChatGPT Images 提示词。运营选现成场景图时用 `select-image 活动编号 --lifestyle`。选商品图或说「换回商品实拍」时用 `select-image 活动编号 --product`。演示图片为生成的虚构商品素材。
4. 运营提出修改时，先读当前文件，只更新点名的字段。九折对应 `discount_percent: 10`。脚本根据简报更新所有 `{offer}` 和 `{deadline}`。修改后运行 `preview`，给运营 `邮件预览.html` 链接。校验失败时保留上次可用的预览，明确说明要补哪项。
5. 运营明确确认当前文案和主图后，运行 `python promo.py confirm 活动编号`，交付预览和文案链接。修改任何已确认的内容，都要以新的版本重新确认。
6. 用户另外明确授权创建独立 Klaviyo 测试草稿时，才运行 `python promo.py klaviyo-draft 活动编号 --test-account`。用本地环境变量读取凭据。账号设置见 [使用说明](../../../README.md)。返回草稿入口、活动名和结果。所有发送、排期和正式受众选择在 Klaviyo 由运营负责。
