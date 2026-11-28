// Run in Figma with the JSON returned by `promo.py figma-data` as `input`.
const { activity, draft, brand } = input;
const existing = figma.currentPage.findOne(node => node.name === activity);
if (existing) {
  const hero = existing.findOne(node => node.name === '主图 · hero');
  return { pageId: figma.currentPage.id, frameId: existing.id, heroId: hero?.id,
    hasImage: Array.isArray(hero?.fills) && hero.fills.some(fill => fill.type === 'IMAGE') };
}

const color = hex => ({
  r: parseInt(hex.slice(1, 3), 16) / 255,
  g: parseInt(hex.slice(3, 5), 16) / 255,
  b: parseInt(hex.slice(5, 7), 16) / 255,
});
const fill = hex => [{ type: 'SOLID', color: color(hex) }];
const label = (name, characters, fontSize, ink, style = 'Regular') => $fig.text({
  name, characters, fontName: { family: 'Noto Sans SC', style }, fontSize, fills: fill(ink),
});
const hero = $fig.rectangle({ name: '主图 · hero', width: 600, height: 360, fills: fill(brand.canvas) });
const button = $fig.autoLayout({
  name: '按钮', layoutMode: 'HORIZONTAL', fills: fill(brand.accent), cornerRadius: 4,
  paddingLeft: 22, paddingRight: 22, paddingTop: 11, paddingBottom: 11,
}, [label('按钮文字 · button', draft.button, 16, '#FFFFFF', 'Bold')]);
const body = $fig.autoLayout({
  name: '邮件正文', layoutMode: 'VERTICAL', width: 600, itemSpacing: 16,
  paddingLeft: 32, paddingRight: 32, paddingTop: 28, paddingBottom: 32,
}, [
  label('邮件标题 · headline', draft.headline, 30, brand.accent, 'Bold').set({layoutSizingHorizontal: 'FILL'}),
  label('正文 · body', draft.body, 17, '#222820').set({layoutSizingHorizontal: 'FILL'}),
  label('活动条件 · 来自简报', `${draft.offer}\n${draft.terms}\n${draft.deadline}`, 14, '#41483F').set({layoutSizingHorizontal: 'FILL'}),
  button,
]);
const top = $fig.autoLayout({
  name: '品牌栏', layoutMode: 'HORIZONTAL', width: 600,
  paddingLeft: 32, paddingRight: 32, paddingTop: 20, paddingBottom: 20,
}, [label('品牌', brand.name, 19, brand.accent, 'Bold')]);
const bottom = $fig.autoLayout({
  name: '页脚', layoutMode: 'HORIZONTAL', width: 600, fills: fill(brand.canvas),
  paddingLeft: 32, paddingRight: 32, paddingTop: 16, paddingBottom: 16,
}, [label('示例品牌页脚', brand.footer, 13, '#41483F')]);
const x = Math.max(0, ...figma.currentPage.children.map(node => node.x + node.width + 80));
const frame = $fig.autoLayout({
  name: activity, x, y: 0, width: 600, layoutMode: 'VERTICAL', fills: fill(brand.paper),
}, [top, hero, body, bottom]);
await $fig.done();
return { pageId: figma.currentPage.id, frameId: frame.node.id, heroId: hero.node.id };
