/* 明暗双主题对比度探针（2026-12-06）
   · 逐层合成真实背景色（元素自身 → 祖先链，alpha 混合），跳过 svg
   · 先注入 *{transition:none!important} 避开中间帧
   · WCAG 相对亮度 + 对比度；正文阈值 4.5:1，大字(≥18.66px bold / ≥24px) 3:1 */
(() => {
  const st = document.createElement('style');
  st.textContent = '*{transition:none!important;animation:none!important}';
  document.head.appendChild(st);

  function parseC(s) {
    if (!s) return null;
    s = String(s).trim();
    let m = s.match(/^rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[,/\s]+([\d.]+%?))\)?/);
    if (m) {
      let a = m[5] == null ? 1 : (String(m[5]).endsWith('%') ? parseFloat(m[5])/100 : parseFloat(m[5]));
      return [parseFloat(m[1]), parseFloat(m[2]), parseFloat(m[3]), isNaN(a)?1:a];
    }
    if (s.startsWith('#')) {
      let h = s.slice(1);
      if (h.length === 3) h = h.split('').map(c=>c+c).join('');
      if (h.length >= 6) return [parseInt(h.slice(0,2),16), parseInt(h.slice(2,4),16), parseInt(h.slice(4,6),16), h.length>=8?parseInt(h.slice(6,8),16)/255:1];
    }
    return null;
  }
  function lum(c) {
    const f = (v) => { v /= 255; return v <= 0.03928 ? v/12.92 : Math.pow((v+0.055)/1.055, 2.4); };
    return 0.2126*f(c[0]) + 0.7152*f(c[1]) + 0.0722*f(c[2]);
  }
  function ratio(a, b) {
    const l1 = lum(a), l2 = lum(b);
    return (Math.max(l1,l2)+0.05)/(Math.min(l1,l2)+0.05);
  }
  /* 合成：从根往下逐层 alpha 混合 */
  function effBg(el) {
    const layers = [];
    let p = el;
    while (p && p.nodeType === 1) {
      const cs = getComputedStyle(p);
      const c = parseC(cs.backgroundColor);
      if (c && c[3] > 0) layers.push(c);
      if (cs.backgroundImage !== 'none') break;   // 有图就停（保守：当不透明底）
      p = p.parentElement;
    }
    let acc = [255,255,255,1];                     // 纸白兜底
    for (let i = layers.length-1; i >= 0; i--) {
      const L = layers[i], a = L[3];
      acc = [L[0]*a + acc[0]*(1-a), L[1]*a + acc[1]*(1-a), L[2]*a + acc[2]*(1-a), 1];
    }
    return acc;
  }

  const results = [];
  const all = document.querySelectorAll('body *');
  for (const el of all) {
    if (el.closest('svg')) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    // 只看「有直接文字子节点」的元素
    let direct = '';
    for (const n of el.childNodes) if (n.nodeType === 3) direct += n.nodeValue;
    direct = direct.trim();
    if (!direct) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    const fg = parseC(cs.color);
    if (!fg) continue;
    const bg = effBg(el);
    const size = parseFloat(cs.fontSize) || 16;
    const bold = parseInt(cs.fontWeight, 10) >= 700;
    const large = size >= 24 || (bold && size >= 18.66);
    const need = large ? 3 : 4.5;
    // fg 自身带 alpha 时先合到 bg 上
    let fgEff = fg[3] < 1 ? [fg[0]*fg[3]+bg[0]*(1-fg[3]), fg[1]*fg[3]+bg[1]*(1-fg[3]), fg[2]*fg[3]+bg[2]*(1-fg[3]), 1] : fg;
    const cr = ratio(fgEff, bg);
    results.push({ sel: (el.className && typeof el.className === 'string' ? '.'+el.className.trim().split(/\s+/).slice(0,2).join('.') : el.tagName.toLowerCase()),
                   txt: direct.slice(0, 16), size: +size.toFixed(1), cr: +cr.toFixed(2), need, pass: cr >= need });
  }
  const fails = results.filter(x => !x.pass);
  return { theme: document.documentElement.dataset.theme || '(none)',
           checked: results.length, failCount: fails.length,
           worst: fails.sort((a,b)=>a.cr-b.cr).slice(0, 12) };
})()
