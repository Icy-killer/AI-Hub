/* ★★★ 粉碎动画引擎（★ 删除时点击项炸成碎片）
 *
 * 用户诉求（2026-12-06）：
 *   「或者做一些非常酷炫的动画，比如哪儿些可以删除，点一下就整个粉碎动画效果启动」
 *
 * ★ 设计
 *   · 纯 Canvas，**不依赖任何库**
 *   · 把被删元素**按像素采样**切成若干碎片 → 每个碎片是一个小多边形
 *   · 碎片带**初速度 + 角速度 + 重力 + 旋转**，★ 落地后淡出
 *   · 碎片颜色取自**原元素该处的实际像素**（★ 所以看起来就是「它碎了」）
 *   · 同步：碎片飞散的同时，原元素**缩小消失**
 *
 * ★ 用法
 *   V5Shatter.shatter(el, { pieces: 26, duration: 1100 })
 *   V5Shatter.confetti(el, { count: 40 })     // 更轻的彩带式
 */
(function (global) {
  'use strict';

  var DPR = Math.min(global.devicePixelRatio || 1, 2);

  function ensureCanvas() {
    var c = document.getElementById('v5shatterCanvas');
    if (c) return c;
    c = document.createElement('canvas');
    c.id = 'v5shatterCanvas';
    c.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;' +
      'pointer-events:none;z-index:9999;';
    document.body.appendChild(c);
    return c;
  }

  function sizeCanvas(c) {
    var w = global.innerWidth, h = global.innerHeight;
    if (c.width !== w * DPR || c.height !== h * DPR) {
      c.width = w * DPR; c.height = h * DPR;
    }
    var ctx = c.getContext('2d');
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    return ctx;
  }

  /* ★★ 从元素取色：draw 到一张离屏 canvas 再取像素 */
  function sampleColors(el, count) {
    var r = el.getBoundingClientRect();
    var w = Math.max(1, Math.round(r.width));
    var h = Math.max(1, Math.round(r.height));
    var out = [];
    var off = document.createElement('canvas');
    var small = Math.max(1, Math.round(Math.min(w, h)));
    off.width = small; off.height = small;
    var octx = off.getContext('2d');
    try {
      octx.drawImage(el, 0, 0, small, small);
      var d = octx.getImageData(0, 0, small, small).data;
      var step = Math.max(1, Math.floor((small * small) / Math.max(1, count)));
      for (var i = 0; i < count; i++) {
        var idx = Math.min(small * small - 1, i * step) * 4;
        var a = d[idx + 3];
        if (a < 12) continue;
        out.push([d[idx], d[idx + 1], d[idx + 2], a / 255]);
      }
    } catch (e) {
      // ★ 跨域/安全策略 → 退回主题色
      var cs = getComputedStyle(el);
      var m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(cs.backgroundColor || cs.color || '');
      out.push(m ? [ +m[1], +m[2], +m[3], 1 ] : [140, 150, 160, 1]);
    }
    return out.length ? out : [[140, 150, 160, 1]];
  }

  function rand(a, b) { return a + Math.random() * (b - a); }

  /* ★★ 主动画：粉碎 */
  function shatter(el, opt) {
    opt = opt || {};
    if (!el || !el.getBoundingClientRect) return;
    var r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return;

    var pieces = opt.pieces || 26;
    var duration = opt.duration || 1100;
    var canvas = ensureCanvas();
    var ctx = sizeCanvas(canvas);
    var colors = sampleColors(el, pieces * 2);

    // ★ 碎片网格
    var cols = Math.max(2, Math.round(Math.sqrt(pieces * (r.width / Math.max(1, r.height)))));
    var rows = Math.max(2, Math.ceil(pieces / cols));
    var pw = r.width / cols, ph = r.height / rows;

    var ps = [];
    for (var y = 0; y < rows; y++) {
      for (var x = 0; x < cols; x++) {
        var cx = r.left + (x + 0.5) * pw;
        var cy = r.top + (y + 0.5) * ph;
        var col = colors[(y * cols + x) % colors.length];
        // ★ 初速度：中心向外 + 随机
        var ang = Math.atan2(cy - (r.top + r.height / 2), cx - (r.left + r.width / 2));
        var spd = rand(2.2, 7.5);
        ps.push({
          x: cx - pw / 2, y: cy - ph / 2, w: pw, h: ph,
          vx: Math.cos(ang) * spd + rand(-2, 2),
          vy: Math.sin(ang) * spd - rand(1.5, 5),   // ★ 略向上
          rot: 0, vr: rand(-0.22, 0.22),
          col: col, life: 1,
        });
      }
    }

    // ★ 原元素缩小消失
    var clone = el.cloneNode(true);
    clone.style.cssText += ';position:fixed;left:' + r.left + 'px;top:' + r.top + 'px;' +
      'width:' + r.width + 'px;height:' + r.height + 'px;margin:0;pointer-events:none;' +
      'transition:transform .42s cubic-bezier(.4,0,.2,1),opacity .42s ease;' +
      'transform-origin:50% 50%;z-index:9998;';
    document.body.appendChild(clone);
    requestAnimationFrame(function () {
      clone.style.transform = 'scale(.82)';
      clone.style.opacity = '0';
    });
    setTimeout(function () { clone.remove(); }, 460);

    el.style.transition = 'opacity .2s ease';
    el.style.opacity = '0';

    var t0 = performance.now();
    function frame(now) {
      var dt = Math.min(48, now - t0) / 16.67;   // ★ 帧率无关
      t0 = now;
      var e = (now - (frame._t0 || (frame._t0 = now))) ;
      ctx.clearRect(0, 0, canvas.width / DPR, canvas.height / DPR);
      var alive = 0;
      for (var i = 0; i < ps.length; i++) {
        var p = ps[i];
        p.vy += 0.42 * dt;          // ★ 重力
        p.vx *= 0.992;              // ★ 空气阻力
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.rot += p.vr * dt;
        p.life -= 0.012 * dt;
        if (p.life <= 0 || p.y > global.innerHeight + 120) continue;
        alive++;
        ctx.save();
        ctx.translate(p.x + p.w / 2, p.y + p.h / 2);
        ctx.rotate(p.rot);
        ctx.globalAlpha = Math.max(0, p.life);
        ctx.fillStyle = 'rgba(' + p.col[0] + ',' + p.col[1] + ',' + p.col[2] + ',' +
          (p.col[3] * Math.max(0, p.life)).toFixed(3) + ')';
        ctx.fillRect(-p.w / 2, -p.h / 2, p.w + 1, p.h + 1);
        ctx.restore();
      }
      if (alive > 0 && (now - (frame._s || (frame._s = now))) < duration) {
        requestAnimationFrame(frame);
      } else {
        ctx.clearRect(0, 0, canvas.width / DPR, canvas.height / DPR);
      }
    }
    requestAnimationFrame(frame);
    setTimeout(function () { el.style.opacity = ''; el.style.transition = ''; }, 300);
  }

  /* ★★ 轻量版：彩带飞散（成功提示用） */
  function confetti(el, opt) {
    opt = opt || {};
    var r = el.getBoundingClientRect();
    var canvas = ensureCanvas();
    var ctx = sizeCanvas(canvas);
    var count = opt.count || 34;
    var colors = opt.colors || ['#0E9F5B', '#1F7AE0', '#E8A33D', '#D9534F', '#8E5BD8'];
    var ps = [];
    var cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    for (var i = 0; i < count; i++) {
      var a = (i / count) * Math.PI * 2 + rand(-0.2, 0.2);
      var sp = rand(4, 11);
      ps.push({
        x: cx, y: cy,
        vx: Math.cos(a) * sp, vy: Math.sin(a) * sp - 3,
        w: rand(4, 9), h: rand(3, 6),
        rot: rand(0, 6.28), vr: rand(-0.3, 0.3),
        c: colors[i % colors.length], life: 1,
      });
    }
    var t0 = performance.now();
    function frame(now) {
      var dt = Math.min(48, now - t0) / 16.67;
      t0 = now;
      ctx.clearRect(0, 0, canvas.width / DPR, canvas.height / DPR);
      var alive = 0;
      for (var i = 0; i < ps.length; i++) {
        var p = ps[i];
        p.vy += 0.38 * dt; p.x += p.vx * dt; p.y += p.vy * dt; p.rot += p.vr * dt;
        p.life -= 0.011 * dt;
        if (p.life <= 0) continue;
        alive++;
        ctx.save();
        ctx.translate(p.x, p.y); ctx.rotate(p.rot);
        ctx.globalAlpha = Math.max(0, p.life);
        ctx.fillStyle = p.c;
        ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
        ctx.restore();
      }
      if (alive > 0) requestAnimationFrame(frame);
      else ctx.clearRect(0, 0, canvas.width / DPR, canvas.height / DPR);
    }
    requestAnimationFrame(frame);
  }

  global.V5Shatter = { shatter: shatter, confetti: confetti };
})(window);
