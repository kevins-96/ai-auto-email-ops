// Run in Figma with the activity's saved `frameId`.
const frame = await figma.getNodeByIdAsync(frameId);
if (!frame || frame.type !== 'FRAME') throw new Error('找不到这期的 Figma 画板。');
const content = {};
for (const [key, name] of Object.entries({
  headline: '邮件标题 · headline', body: '正文 · body', button: '按钮文字 · button',
})) {
  const nodes = frame.findAll(node => node.type === 'TEXT' && node.name === name);
  if (nodes.length !== 1) throw new Error(`需要一个名为「${name}」的文字图层。`);
  content[key] = nodes[0].characters;
}
const images = frame.findAll(node => node.name === '主图 · hero');
const image = images.length === 1 && Array.isArray(images[0].fills) &&
  images[0].fills.find(fill => fill.type === 'IMAGE' && fill.visible !== false);
if (!image || !image.imageHash) throw new Error('请在「主图 · hero」图层填入一张图片。');
return { content, heroId: images[0].id, imageHash: image.imageHash };
