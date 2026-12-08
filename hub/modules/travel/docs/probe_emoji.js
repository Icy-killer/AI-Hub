/* 零 emoji 探针：扫渲染后 DOM 的可见文本（跳过 svg），数真 emoji */
(() => {
  const pat = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{1F000}-\u{1F02F}\u{1F900}-\u{1F9FF}\u{FE0F}\u{200D}]/gu;
  const hits = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = walker.nextNode())) {
    const p = n.parentElement;
    if (!p) continue;
    if (p.closest('svg')) continue;                       // svg 内部跳过
    if (p.closest('script,style,noscript')) continue;
    const t = n.nodeValue || '';
    for (const m of t.matchAll(pat)) {
      hits.push({ ch: m[0], ctx: t.trim().slice(0, 40) });
    }
  }
  return { theme: document.documentElement.dataset.theme || '(none)',
           textNodes: 'scanned', emojiCount: hits.length, hits: hits.slice(0, 20) };
})()
