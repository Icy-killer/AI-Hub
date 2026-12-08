/* ============================================================
   本地漫剧 · 流水线可视化 + 新建项目 + 生图联动
   —— 独立文件，不动 index.html 里已有的逻辑
   ============================================================ */
(function () {
  "use strict";

  // ---------------------------------------------------------- 常量

  // ★ 与后端 store.PIPELINE_ORDER 对齐（7 阶段，含配音）
  const STAGES = [
    { id: "script",     name: "生成剧本",   icon: "notebook",  desc: "主题 → 人物/场景/节拍" },
    { id: "storyboard", name: "生成分镜表", icon: "list",      desc: "剧本 → 逐镜脚本" },
    { id: "assets",     name: "生成资产层", icon: "users",     desc: "角色锚点 / 风格圣经" },
    { id: "keyframes",  name: "关键帧出图", icon: "palette",   desc: "逐镜画面（可调生图引擎）" },
    { id: "video",      name: "视频生成",   icon: "film",      desc: "关键帧 → 动态片段" },
    { id: "audio",      name: "配音 / 音轨", icon: "karaoke",  desc: "对白与音轨" },
    { id: "assemble",   name: "成片装配",   icon: "stack",     desc: "片段 → 完整视频" },
  ];

  const STAGE_ICON = {
    script: "notebook", storyboard: "list", assets: "users",
    keyframes: "palette", video: "film", audio: "karaoke",
    assemble: "stack",
  };

  const STATUS_TONE = {
    pending: "wait", running: "run", ok: "done", failed: "fail",
    truncated: "warn", degraded: "warn", unimplemented: "wait",
  };

  const STATUS_TEXT = {
    pending: "未开始", running: "进行中", ok: "已完成", failed: "失败",
    truncated: "已截断", degraded: "部分完成", unimplemented: "未实现",
  };

  // 题材预设（新建项目表单用）
  const GENRES = ["都市悬疑", "科幻", "言情", "古装", "悬疑犯罪", "奇幻",
                  "历史", "校园", "职场", "家庭", "喜剧", "恐怖"];
  const TONES = ["写实、克制、有温度", "写实、克制、紧张", "热血燃爽",
                 "暗黑压抑", "轻快明亮", "荒诞黑色幽默", "温柔治愈",
                 "史诗厚重", "悬疑冷冽"];

  const ASPECTS = [
    { id: "vertical", name: "竖屏", size: "1080×1920", hint: "短视频 / 抖音 / 快手" },
    { id: "horizontal", name: "横屏", size: "1920×1080", hint: "B 站 / 视频号 / YouTube" },
  ];

  // ---------------------------------------------------------- 状态

  const S = {
    slug: "",
    pipeline: null,
    projects: [],
    styles: [],
    styleOk: false,
    tiers: null,
    curTier: "standard",
    curStyle: "",
    gen: { title: "", theme: "", genre: "", tone: "", seconds: 60,
           aspect: "vertical", characters: "", conflict: "" },
    pollTimer: null,
    igJobs: {},      // 生图任务：key → {job_id, shot, tier, started}
  };

  // ---------------------------------------------------------- 工具

  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, c => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function ico(key, size, cls) {
    if (typeof window.iconSvg === "function") return window.iconSvg(key, size, cls);
    return "";
  }

  function bytes(n) {
    n = +n || 0;
    if (n < 1024) return n + " B";
    if (n < 1048576) return (n / 1024).toFixed(1) + " KB";
    if (n < 1073741824) return (n / 1048576).toFixed(1) + " MB";
    return (n / 1073741824).toFixed(2) + " GB";
  }

  function secs(n) {
    n = +n || 0;
    if (!n) return "";
    if (n < 60) return Math.round(n) + " 秒";
    const m = Math.floor(n / 60), s = Math.round(n % 60);
    return m + " 分" + (s ? " " + s + " 秒" : "");
  }

  function toast(msg, bad) {
    const t = $("#toast");
    if (!t) return;
    t.textContent = msg;
    t.className = "toast on" + (bad ? " bad" : "");
    clearTimeout(t._h);
    t._h = setTimeout(() => { t.className = "toast"; }, 4600);
  }

  async function api(path, opts) {
    const r = await fetch(path, opts);
    if (!r.ok) {
      let msg = "HTTP " + r.status;
      try { const j = await r.json(); if (j.error) msg = j.error; } catch (e) { /* noop */ }
      throw new Error(msg);
    }
    return r.json();
  }

  async function post(path, body) {
    return api(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
  }

  // ---------------------------------------------------------- 新建项目

  function openCreate(prefill) {
    const g = S.gen;
    if (prefill) {
      if (prefill.title) g.title = prefill.title;
      if (prefill.theme) g.theme = prefill.theme;
    }
    const body = $("#newProjectForm");
    if (!body) return;
    $("#npTitle").value = g.title || "";
    $("#npTheme").value = g.theme || "";
    $("#npGenre").value = g.genre || "";
    $("#npTone").value = g.tone || "";
    $("#npSeconds").value = g.seconds || 60;
    $("#npAspect").value = g.aspect || "vertical";
    $("#npCharacters").value = g.characters || "";
    $("#npConflict").value = g.conflict || "";
    renderAspectPick();
    // ★ 显隐在外层遮罩 #npBackdrop 上（.on 才 display:grid）
    const bd = $("#npBackdrop");
    if (bd) bd.classList.add("on");
    body.classList.add("on");
    const t = $("#npTitle");
    if (t) setTimeout(() => t.focus(), 60);
  }

  function closeCreate() {
    // ★ 显隐在外层遮罩 #npBackdrop 上（.on 才 display:grid）
    const bd = $("#npBackdrop");
    if (bd) bd.classList.remove("on");
    const body = $("#newProjectForm");
    if (body) body.classList.remove("on");
  }

  function renderAspectPick() {
    const box = $("#npAspectPick");
    if (!box) return;
    box.innerHTML = ASPECTS.map(a => `
      <button type="button" class="asp ${S.gen.aspect === a.id ? "on" : ""}"
              data-asp="${a.id}">
        <span class="an">${esc(a.name)}</span>
        <span class="as">${esc(a.size)}</span>
        <span class="ah">${esc(a.hint)}</span>
      </button>`).join("");
    $$("#npAspectPick .asp").forEach(b => {
      b.onclick = () => {
        S.gen.aspect = b.dataset.asp;
        $("#npAspect").value = b.dataset.asp;
        renderAspectPick();
      };
    });
  }

  function collectForm() {
    const g = S.gen;
    g.title = ($("#npTitle") && $("#npTitle").value || "").trim();
    g.theme = ($("#npTheme") && $("#npTheme").value || "").trim();
    g.genre = ($("#npGenre") && $("#npGenre").value || "").trim();
    g.tone = ($("#npTone") && $("#npTone").value || "").trim();
    g.characters = ($("#npCharacters") && $("#npCharacters").value || "").trim();
    g.conflict = ($("#npConflict") && $("#npConflict").value || "").trim();
    const s = parseInt(($("#npSeconds") && $("#npSeconds").value) || "60", 10);
    g.seconds = (s > 0 && s <= 1800) ? s : 60;
    g.aspect = ($("#npAspect") && $("#npAspect").value) || "vertical";
    return g;
  }

  async function submitCreate() {
    const g = collectForm();
    if (!g.title && !g.theme) {
      toast("至少填「标题」或「主题」", true);
      return;
    }
    const btn = $("#npSubmit");
    if (btn) { btn.disabled = true; btn.textContent = "创建中…"; }
    try {
      const r = await post("/api/projects/create", {
        title: g.title, theme: g.theme, genre: g.genre, tone: g.tone,
        total_seconds: g.seconds, aspect: g.aspect,
        characters: g.characters, conflict: g.conflict,
      });
      if (!r.ok) throw new Error(r.error || "创建失败");
      closeCreate();
      toast("已创建项目：" + (r.project.title || r.project.slug));
      await refreshProjects();
      await selectProject(r.project.slug);
      if (typeof window.manjuRefresh === "function") window.manjuRefresh();
    } catch (e) {
      toast("创建失败：" + e.message, true);
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = "创建项目"; }
    }
  }

  // ---------------------------------------------------------- 项目列表

  async function refreshProjects() {
    try {
      const d = await api("/api/projects");
      S.projects = d.projects || [];
      renderProjects();
      return S.projects;
    } catch (e) {
      toast("项目列表载入失败：" + e.message, true);
      return [];
    }
  }

  function stageChip(p) {
    const done = Object.keys(p.progress || {}).filter(k => p.progress[k]).length;
    const total = STAGES.length;
    return `<span class="chip">${done}/${total} 阶段</span>`;
  }

  function renderProjects() {
    const grid = $("#projectGrid");
    if (!grid) return;
    if (!S.projects.length) {
      grid.innerHTML = `
        <div class="empty big">
          <div class="ei">${ico("film", 30)}</div>
          <div class="et">还没有漫剧项目</div>
          <div class="ed">从一个想法开始：新建项目 → 生成剧本 → 细化到每个镜头 → 出关键帧 → 生成漫剧 → 拼成成片。</div>
          <button class="btn primary" id="emptyCreate">${ico("plus", 15)} 新建第一个项目</button>
        </div>`;
      const b = $("#emptyCreate");
      if (b) b.onclick = () => openCreate();
      return;
    }
    grid.innerHTML = S.projects.map(p => {
      const cover = p.cover
        ? `<img src="${esc(p.cover)}" alt="" loading="lazy">`
        : `<div class="ph">${ico("film", 22)}</div>`;
      const prog = p.progress || {};
      const done = Object.keys(prog).filter(k => prog[k]).length;
      const pct = Math.round(done / STAGES.length * 100);
      const tags = [];
      if (p.genre) tags.push(`<span class="tag">${esc(p.genre)}</span>`);
      if (p.aspect) tags.push(`<span class="tag">${p.aspect === "vertical" ? "竖屏" : "横屏"}</span>`);
      if (p.total_seconds) tags.push(`<span class="tag">${Math.round(p.total_seconds)} 秒</span>`);
      return `
      <article class="pcard ${S.slug === p.slug ? "on" : ""}" data-slug="${esc(p.slug)}">
        <div class="pcover">${cover}<div class="ppct">${pct}%</div></div>
        <div class="pbody">
          <h4 title="${esc(p.title)}">${esc(p.title)}</h4>
          <div class="tags">${tags.join("")}</div>
          <div class="pmeta">
            <span class="ms">${ico(stageChipIcon(p), 12)} ${esc(p.stage_name || "剧本")}</span>
            <span class="ms">${ico("clock", 12)} ${esc(p.created_at || "")}</span>
          </div>
        </div>
      </article>`;
    }).join("");
    $$("#projectGrid .pcard").forEach(el => {
      el.onclick = () => selectProject(el.dataset.slug);
    });
  }

  function stageChipIcon(p) {
    const prog = p.progress || {};
    for (const s of STAGES) { if (prog[s.id]) continue; return STAGE_ICON[s.id]; }
    return "checkcircle";
  }

  // ---------------------------------------------------------- 流水线视图

  async function selectProject(slug) {
    if (!slug) return;
    S.slug = slug;
    renderProjects();
    showPane("pipeline");
    await loadPipeline();
  }

  async function loadPipeline() {
    if (!S.slug) return;
    const box = $("#pipeStages");
    try {
      const d = await api("/api/pipeline?slug=" + encodeURIComponent(S.slug));
      S.pipeline = d;
      renderPipeline();
    } catch (e) {
      if (box) box.innerHTML = `<div class="empty">载入失败：${esc(e.message)}</div>`;
      toast("流水线载入失败：" + e.message, true);
    }
  }

  function renderPipeline() {
    const d = S.pipeline;
    if (!d) return;
    renderPipeHead(d);
    renderStageBar(d);
    renderStageDetail(d);
    renderArtifacts(d);
  }

  function renderPipeHead(d) {
    const p = d.project || {};
    const el = $("#pipeTitle");
    if (el) el.textContent = p.title || p.slug || "项目";
    const meta = $("#pipeMeta");
    if (meta) {
      const bits = [];
      if (p.theme) bits.push(p.theme);
      if (p.aspect) bits.push(p.aspect === "vertical" ? "竖屏 1080×1920" : "横屏 1920×1080");
      if (p.total_seconds) bits.push(Math.round(p.total_seconds) + " 秒");
      meta.textContent = bits.join(" · ");
    }
    const hint = $("#pipeSlug");
    if (hint) hint.textContent = p.slug || "";
  }

  function renderStageBar(d) {
    const box = $("#pipeStages");
    if (!box) return;
    const stages = d.stages || [];
    const cur = stages.find(s => s.status === "running")
              || stages.find(s => s.status === "failed")
              || stages.find(s => s.status === "degraded")
              || stages.find(s => s.status === "truncated")
              || stages.find(s => s.status === "pending");
    box.innerHTML = stages.map(s => {
      const tone = STATUS_TONE[s.status] || "wait";
      const isCur = cur && cur.stage === s.stage;
      const pct = s.total ? Math.round((s.done || 0) / s.total * 100) : null;
      const bits = [];
      if (s.total) bits.push(`${s.done || 0}/${s.total}`);
      if (s.artifact_count) bits.push(s.artifact_count + " 个产物");
      if (s.elapsed) bits.push(secs(s.elapsed));
      return `
      <button class="pstage ${tone} ${isCur ? "cur" : ""}" data-stage="${esc(s.stage)}">
        <span class="pn">${s.total ? pct + "%" : (STATUS_TEXT[s.status] || s.status_name || "")}</span>
        <span class="pi">${ico(STAGE_ICON[s.stage] || "dot", 17)}</span>
        <span class="pt">${esc(s.stage_name)}</span>
        <span class="pb">${esc(bits.join(" · "))}</span>
        <span class="pmark">${ico(markIcon(s.status), 13)}</span>
      </button>`;
    }).join("");
    $$("#pipeStages .pstage").forEach(b => {
      b.onclick = () => { S.curStage = b.dataset.stage; renderStageDetail(S.pipeline); };
    });
  }

  function markIcon(status) {
    switch (status) {
      case "ok": return "checkcircle";
      case "running": return "refresh";
      case "failed": return "redcircle";
      case "truncated": return "warning";
      case "degraded": return "circlewarn";
      default: return "circle";
    }
  }

  function renderStageDetail(d) {
    const box = $("#pipeStageDetail");
    if (!box) return;
    const stageId = S.curStage || (d.stages && d.stages[0] && d.stages[0].stage);
    const s = (d.stages || []).find(x => x.stage === stageId);
    if (!s) { box.innerHTML = `<div class="empty">选择阶段</div>`; return; }
    const tone = STATUS_TONE[s.status] || "wait";
    const st = STAGES.find(x => x.id === s.stage) || { desc: "" };
    const warn = [];
    if (s.error_count) warn.push(`${s.error_count} 处截断错误`);
    if (s.warning_count) warn.push(`${s.warning_count} 处提醒`);
    const tierLabel = s.tier ? (S.tiers && S.tiers[s.tier] ? S.tiers[s.tier].name : s.tier) : "";

    box.innerHTML = `
      <div class="sd-head">
        <div class="sd-ico ${tone}">${ico(STAGE_ICON[s.stage] || "dot", 20)}</div>
        <div class="sd-meta">
          <div class="sd-t">${esc(s.stage_name)} <span class="sd-s ${tone}">${ico(markIcon(s.status), 12)} ${esc(STATUS_TEXT[s.status] || s.status_name || "")}</span></div>
          <div class="sd-d">${esc(st.desc || "")}</div>
        </div>
        <div class="sd-actions">
          <button class="btn tiny" id="stRerun">${ico("refresh", 13)} 重跑</button>
          <button class="btn tiny primary" id="stRun">${ico("play", 13)} 执行</button>
        </div>
      </div>
      <div class="sd-facts">
        <span class="fact">产物 ${s.artifact_count} 个</span>
        ${s.total ? `<span class="fact">进度 ${s.done || 0}/${s.total}</span>` : ""}
        ${s.elapsed ? `<span class="fact">耗时 ${secs(s.elapsed)}</span>` : ""}
        ${tierLabel ? `<span class="fact">档位 ${esc(tierLabel)}</span>` : ""}
        ${warn.map(w => `<span class="fact warn">${esc(w)}</span>`).join("")}
      </div>
      ${s.stage === "keyframes" ? renderKeyframeTools(d) : ""}`;
    const rb = $("#stRerun"), rb2 = $("#stRun");
    if (rb) rb.onclick = () => runStage(s.stage, true);
    if (rb2) rb2.onclick = () => runStage(s.stage, false);
    bindKeyframeTools(d);
  }

  // ---------------------------------------------------------- 阶段执行

  async function runStage(stage, force) {
    if (!S.slug) { toast("先选一个项目", true); return; }
    const params = { force: !!force };
    if (stage === "keyframes" || stage === "video") {
      params.tier = (stage === "keyframes" ? S.curTier : (S.videoTier || "standard"));
      const p = S.pipeline && S.pipeline.project;
      if (p && p.aspect) params.aspect = p.aspect;
    }
    if (stage === "script") {
      const p = S.pipeline && S.pipeline.project;
      params.aspect = (p && p.aspect) || "vertical";
    }
    try {
      const r = await post("/api/jobs/enqueue", {
        kind: "run", slug: S.slug, stage, params,
      });
      if (r.duplicate) toast("同样的任务已在队列里");
      else toast("已派发：" + (r.title || stage));
      startPolling();
    } catch (e) {
      toast("派发失败：" + e.message, true);
    }
  }

  function startPolling() {
    if (S.pollTimer) return;
    S.pollTimer = setInterval(async () => {
      let busy = false;
      try {
        const d = await api("/api/jobs?slug=" + encodeURIComponent(S.slug));
        const js = d.jobs || [];
        busy = js.some(j => j.status === "running" || j.status === "queued");
        await loadPipeline();
        renderJobStrip(js);
      } catch (e) { /* 忽略单次失败 */ }
      if (!busy) {
        clearInterval(S.pollTimer);
        S.pollTimer = null;
        await loadPipeline();
      }
    }, 2600);
  }

  function renderJobStrip(js) {
    const box = $("#pipeJobs");
    if (!box) return;
    const live = (js || []).filter(j => j.status === "running" || j.status === "queued");
    if (!live.length) {
      const last = (js || [])[0];
      box.innerHTML = last
        ? `<span class="js-done">${ico("checkcircle", 13)} 最近：${esc(last.title || last.stage)} · ${esc(last.status_name || last.status)}</span>`
        : "";
      return;
    }
    box.innerHTML = live.map(j => `
      <span class="js-live">${ico("refresh", 13)} ${esc(j.title || j.stage)}
        <b>${esc(j.progress_text || j.note || "进行中")}</b></span>`).join("");
  }

  // ---------------------------------------------------------- 产物区

  function renderArtifacts(d) {
    const box = $("#pipeArtifacts");
    if (!box) return;
    const stageId = S.curStage || (d.stages && d.stages[0] && d.stages[0].stage);
    const s = (d.stages || []).find(x => x.stage === stageId);
    if (!s) { box.innerHTML = `<div class="empty">选择阶段</div>`; return; }
    const arts = s.artifacts || [];
    if (!arts.length) {
      box.innerHTML = `<div class="empty">这一阶段还没有产出<br><span class="dim">点「执行」跑这一阶段</span></div>`;
      return;
    }
    const imgs = arts.filter(a => a.kind === "image");
    const vids = arts.filter(a => a.kind === "video");
    const files = arts.filter(a => a.kind !== "image" && a.kind !== "video");
    const out = [];
    if (vids.length) {
      out.push(`<div class="ag-title">视频 ${vids.length} 个</div><div class="agrid vids">` +
        vids.map(a => `
          <figure class="aitem">
            <video src="${esc(a.url)}" controls preload="metadata"></video>
            <figcaption><a href="${esc(a.url)}" download>${esc(a.name)}</a></figcaption>
          </figure>`).join("") + `</div>`);
    }
    if (imgs.length) {
      out.push(`<div class="ag-title">图片 ${imgs.length} 张</div><div class="agrid imgs">` +
        imgs.map(a => `
          <figure class="aitem">
            <img src="${esc(a.url)}" alt="" loading="lazy">
            <figcaption><a href="${esc(a.url)}" target="_blank">${esc(a.name)}</a></figcaption>
          </figure>`).join("") + `</div>`);
    }
    if (files.length) {
      out.push(`<div class="ag-title">文件 ${files.length} 个</div><div class="flist">` +
        files.map(a => `
          <a class="frow" href="${esc(a.url)}" target="_blank">
            ${ico("file", 14)}<span class="fn">${esc(a.rel || a.name)}</span>
            <span class="fs">${bytes(a.size)}</span>
          </a>`).join("") + `</div>`);
    }
    box.innerHTML = out.join("");
  }

  // ---------------------------------------------------------- 生图联动

  function renderKeyframeTools(d) {
    const tier = S.tiers && S.tiers[S.curTier];
    const timeHint = tier ? tier.time_label : "约 5 分钟/张";
    const styles = S.styleOk ? S.styles : [];
    return `
      <div class="igt">
        <div class="igt-head">
          ${ico("palette", 15)} <b>用生图模块出关键帧</b>
          <span class="igt-note">每张约 ${esc(timeHint)}　·　先生成剧本与分镜才有画面提示词</span>
        </div>
        <div class="igt-row">
          <label class="fl"><span>引擎 / 档位</span>
            <select id="igTier">${tierOptions()}</select>
          </label>
          <label class="fl"><span>风格 LoRA</span>
            <select id="igStyle">
              <option value="">不用风格</option>
              ${styles.map(s => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join("")}
            </select>
          </label>
          <label class="fl"><span>角色参考图</span>
            <select id="igAnchor"><option value="">不用参考图</option></select>
          </label>
        </div>
        <div class="igt-foot">
          <button class="btn tiny" id="igReload">${ico("refresh", 13)} 刷新风格</button>
          <span class="igt-hint" id="igHint">出图走本地生图模块（8916），全程本地，不消耗额度。</span>
        </div>
      </div>`;
  }

  function tierOptions() {
    const list = S.tiers ? S.tiers.list : [];
    if (!list.length) {
      return `<option value="standard">标准 · 约 8 分钟/张</option>`;
    }
    return list.map(t =>
      `<option value="${esc(t.id)}" ${t.id === S.curTier ? "selected" : ""}>` +
      `${esc(t.name)} · ${esc(t.time_label)} · ${esc(t.quality)}</option>`).join("");
  }

  function bindKeyframeTools(d) {
    const tsel = $("#igTier");
    if (tsel) {
      tsel.onchange = () => {
        S.curTier = tsel.value;
        renderStageDetail(S.pipeline);
      };
    }
    const ssel = $("#igStyle");
    if (ssel) {
      ssel.value = S.curStyle || "";
      ssel.onchange = () => { S.curStyle = ssel.value; };
    }
    const asel = $("#igAnchor");
    if (asel) {
      const anchors = (d && d.anchors) || [];
      asel.innerHTML = `<option value="">不用参考图</option>` +
        anchors.map(a => `<option value="${esc(a.path)}">${esc(a.name)}</option>`).join("");
      asel.value = S.curAnchor || "";
      asel.onchange = () => { S.curAnchor = asel.value; };
    }
    const rb = $("#igReload");
    if (rb) rb.onclick = async () => { await loadStyles(); renderStageDetail(S.pipeline); };
    const sb = $("#shotGenBar");
    if (sb) sb.onclick = () => generateShots();
  }

  async function loadStyles() {
    try {
      const d = await api("/api/imagegen/styles");
      S.styles = d.styles || [];
      S.styleOk = true;
      if (!S.styles.length) toast("生图模块没返回风格列表");
    } catch (e) {
      S.styleOk = false;
      toast("风格列表载入失败：" + e.message, true);
    }
  }

  async function generateShots() {
    const d = S.pipeline;
    if (!d) { toast("先选项目", true); return; }
    const shots = d.shots || [];
    if (!shots.length) {
      toast("还没有镜头脚本 —— 先跑「生成分镜表」", true);
      return;
    }
    const tier = S.curTier;
    const t = S.tiers && S.tiers[tier];
    const timeLabel = t ? t.time_label : "约 5 分钟/张";
    const total = shots.length;
    const eta = t ? Math.round((t.minutes || 5) * total) : total * 5;

    const bar = $("#shotGenBar");
    if (bar) {
      bar.disabled = true;
      bar.innerHTML = `${ico("refresh", 13)} 已派发 ${total} 张 · 预计 ${eta} 分钟`;
    }
    const hint = $("#igHint");
    if (hint) hint.textContent = `正在逐张生成 ${total} 张关键帧，预计 ${eta} 分钟（${timeLabel}）。可以离开页面，任务在后台跑。`;

    let ok = 0, fail = 0;
    for (const s of shots) {
      const prompt = s.image_prompt || "";
      if (!prompt) { fail++; continue; }
      try {
        const r = await post("/api/imagegen/generate", {
          slug: S.slug, shot_id: s.id, prompt,
          tier, style_id: S.curStyle, ref_path: S.curAnchor || "",
        });
        if (r.ok) {
          ok++;
          S.igJobs[s.id] = { job_id: r.job_id, shot: s.id, tier };
        } else { fail++; }
      } catch (e) { fail++; }
    }
    if (bar) {
      bar.disabled = false;
      bar.innerHTML = `${ico("palette", 13)} 逐张生成（${total} 张）`;
    }
    if (hint) {
      hint.textContent = fail
        ? `已提交 ${ok} 张，${fail} 张失败（无提示词或提交出错）。到「本地生图」模块看进度。`
        : `已提交 ${ok} 张到本地生图模块，预计 ${eta} 分钟。出图后手动回填到关键帧目录，或用「执行」跑关键帧阶段。`;
    }
    toast(fail ? `已提交 ${ok} 张，${fail} 张失败` : `已提交 ${ok} 张关键帧到生图模块`, fail > 0);
  }

  // ---------------------------------------------------------- 页签切换

  function showPane(id) {
    const panes = $$(".pane");
    panes.forEach(p => p.classList.remove("on"));
    const target = document.getElementById("pane-" + id);
    if (target) target.classList.add("on");
    const tabs = $$("nav.tabs button");
    tabs.forEach(b => b.classList.toggle("on", b.dataset.pane === id));
  }

  // ---------------------------------------------------------- 装配

  function mount() {
    // ESC 关闭新建表单
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        const bd = $("#npBackdrop");
        if (bd && bd.classList.contains("on")) closeCreate();
      }
    });
    // 「新建项目」按钮（顶栏 + 项目页 + 空状态）
    const nb = $("#btnNewProject");
    if (nb) nb.onclick = () => openCreate();
    const nb2 = $("#btnNewProject2");
    if (nb2) nb2.onclick = () => openCreate();
    // 关闭 / 取消 / 提交
    const cl = $("#npClose");
    if (cl) cl.onclick = closeCreate;
    const cc = $("#npCancel");
    if (cc) cc.onclick = closeCreate;
    const sb = $("#npSubmit");
    if (sb) sb.onclick = submitCreate;
    const bg = $("#npBackdrop");
    if (bg) bg.onclick = closeCreate;
    // 题材 / 基调下拉的预设值
    const gsel = $("#npGenre");
    if (gsel) {
      gsel.innerHTML = `<option value="">不指定</option>` +
        GENRES.map(g => `<option value="${esc(g)}">${esc(g)}</option>`).join("");
    }
    const tsel = $("#npTone");
    if (tsel) {
      tsel.innerHTML = `<option value="">不指定</option>` +
        TONES.map(t => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
    }
    renderAspectPick();

    // 档位
    loadTiers();

    // 舞台标签
    const tabs = $$("nav.tabs button");
    tabs.forEach(b => {
      b.onclick = () => {
        showPane(b.dataset.pane);
        if (b.dataset.pane === "pipeline" && S.slug) loadPipeline();
        if (b.dataset.pane === "projects") refreshProjects();
      };
    });
  }

  async function loadTiers() {
    try {
      const d = await api("/api/tiers");
      const list = (d.image && d.image.tiers) || [];
      S.tiers = { list };
      const m = {};
      list.forEach(t => { m[t.id] = t; });
      S.tierMap = m;
      S.tiers = { list, map: m };
      if (!S.curTier && list.length) S.curTier = list[0].id;
    } catch (e) { /* 用默认档位 */ }
  }

  // 档位 map 便捷访问
  Object.defineProperty(S.tiers || {}, "x", { value: 1 });

  window.manjuPipeline = {
    openCreate, closeCreate, selectProject, refreshProjects, loadPipeline,
    showPane, loadStyles, renderProjects,
    state: S,
  };

  // ★ 档位 map 快捷
  function tierOf(id) {
    return (S.tiers && S.tiers.map && S.tiers.map[id]) || null;
  }
  S.tierOf = tierOf;

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }

  async function boot() {
    mount();
    await refreshProjects();
    loadStyles();
    // 预选第一个项目（不自动切页签，避免打断用户）
    if (S.projects.length && !S.slug) {
      S.slug = S.projects[0].slug;
    }
    if (S.slug) { await loadPipeline(); }

    // ★ 从别的模块带提示词过来（预填新建表单）：
    //   /?new=1&title=...&theme=...&prompt=...
    try {
      const q = new URLSearchParams(location.search);
      if (q.get("new") || q.get("prompt") || q.get("theme")) {
        const pre = {
          title: q.get("title") || "",
          theme: q.get("theme") || q.get("prompt") || "",
        };
        if (pre.theme) pre.title = pre.title || pre.theme.slice(0, 24);
        openCreate(pre);
      }
    } catch (e) { /* URL 解析失败就忽略 */ }
  }
})();
