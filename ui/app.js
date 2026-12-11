/* AIGC创作台 — Apple 风格对标监控、精选流与 DeepSeek/ChatGPT AI 拆解仿写控制层 */

const state = {
  view: "overview",
  config: null,
  activeAccountId: "ALL",
  stats: null,
  notes: [],
  aiNoteSummary: {},
  accountReviews: {},
  live: null,
  autostart: false,
  lastDataVersion: 0,
  autoAvatarTriggered: false,
  dailyTimesDraft: ["09:00", "21:00"],
  scheduleModeDraft: "interval",
  gallery: {
    hours: 0,
    category: "全部",
    date: "全部",
    query: "",
    mode: "grid",
    sortBy: "newest",
    quickFilter: "all",
  },
  studio: {
    noteId: "",
    tab: "deconstruct",
    workspace: null,
    activeRewriteIdx: 0,
    busy: false,
  },
  importModal: {
    mode: "url",
    manualImages: [],
    busy: false,
  },
  accountReviewModal: {
    accountId: "",
    busy: false,
  },
  modal: {
    note: null,
    imgIndex: 0,
  },
  animatedNumbers: {},
};

const PAGE_TITLES = {
  overview: ["总览面板", "对标账号精选动态、本地归档与 AI 创作入口"],
  gallery: ["精选与笔记", "按热度与类别快速挑爆款，一键收藏或进入 AI 拆解"],
  studio: ["AI 拆解与仿写", "DeepSeek + ChatGPT 协同拆透爆款结构，生成不撞车的原创框架"],
  targets: ["对标与分类", "多对标账号管理、AI 账号整体思路复盘与自动智能分类"],
  settings: ["定时与 AI 设置", "配置 DeepSeek / ChatGPT 模型、低频定时巡检与小红书登录态"],
};

const SOURCE_LABELS = {
  rule: "自定义规则",
  smart_topic: "智能内容识别",
  hashtag: "话题自动归纳",
  manual: "手动导入",
  fallback: "未归类",
};

function parseCountValue(raw) {
  if (typeof raw === "number") return Math.max(0, Math.round(raw));
  const text = String(raw || "").trim().replace(/,/g, "");
  if (!text) return 0;
  const m = text.match(/([0-9]+(?:\.[0-9]+)?)\s*([万wWkK千+]*)/);
  if (!m) return 0;
  let num = parseFloat(m[1]) || 0;
  const unit = (m[2] || "").toLowerCase();
  if (unit.includes("万") || unit.includes("w")) num *= 10000;
  else if (unit.includes("千") || unit.includes("k")) num *= 1000;
  return Math.max(0, Math.round(num));
}

async function copyText(text, okMsg = "已复制到剪贴板") {
  const val = String(text || "");
  if (!val) {
    showToast("没有可复制的内容", "warn");
    return;
  }
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(val);
      showToast(okMsg, "success");
      return;
    }
  } catch (_) {}
  try {
    const ta = document.createElement("textarea");
    ta.value = val;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    showToast(okMsg, "success");
  } catch (err) {
    showToast(`复制失败：${err}`, "error");
  }
}

const $ = (id) => document.getElementById(id);

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function mediaUrl(relPath) {
  if (!relPath) return "";
  return "/media/" + relPath.split("/").map(encodeURIComponent).join("/");
}

function getAccountAvatarSrc(acc) {
  if (!acc) return "";
  if (acc.avatar_local) {
    return `/avatar/${encodeURIComponent(acc.avatar_local)}?v=${state.lastDataVersion || 1}`;
  }
  if (acc.avatar_url) {
    return acc.avatar_url;
  }
  return "";
}

function renderAccountAvatarHtml(acc, fallbackText = "号") {
  const src = getAccountAvatarSrc(acc);
  const initial = escapeHtml((acc?.name || fallbackText).trim().charAt(0) || fallbackText);
  if (src) {
    return `<img class="avatar-img" src="${escapeHtml(src)}" alt="${escapeHtml(acc?.name || "")}" referrerpolicy="no-referrer" onerror="this.remove();" />`;
  }
  return initial;
}

function formatCountdown(sec) {
  const s = Math.max(0, Number(sec) || 0);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  if (h > 0) return `${h}时${String(m).padStart(2, "0")}分`;
  return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
}

function formatScheduleSummary(cfg) {
  if (!cfg || !cfg.schedule_enabled) return "已暂停";
  if (cfg.schedule_mode === "daily_times") {
    const list = cfg.daily_times || [];
    return list.length <= 2 ? `每日 ${list.join(" / ")}` : `每日 ${list.length} 个钟点`;
  }
  const m = Number(cfg.interval_minutes) || 180;
  if (m >= 60 && m % 60 === 0) return `每 ${m / 60} 小时`;
  return `每 ${m} 分钟`;
}

function getActiveAccountObj() {
  if (!state.config || state.activeAccountId === "ALL") return null;
  return (state.config.accounts || []).find((a) => a.id === state.activeAccountId) || null;
}

/* ==================== 灵动胶囊提示 ==================== */
let toastTimer = null;
function showToast(message, type = "info") {
  const el = $("dynamicToast");
  $("toastText").textContent = message;
  el.className = `dynamic-toast ${type} show`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.classList.remove("show");
  }, 2800);
}

/* ==================== 平滑数字滚动动画 ==================== */
function animateNumber(elId, targetVal) {
  const el = $(elId);
  if (!el) return;
  const target = Number(targetVal) || 0;
  const prev = state.animatedNumbers[elId] ?? 0;
  if (prev === target) {
    el.textContent = String(target);
    return;
  }
  state.animatedNumbers[elId] = target;
  const duration = 480;
  const start = performance.now();
  function tick(now) {
    const t = Math.min(1, (now - start) / duration);
    const eased = 1 - Math.pow(1 - t, 3);
    el.textContent = String(Math.round(prev + (target - prev) * eased));
    if (t < 1) requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
}

/* ==================== 物理滑块 ==================== */
function moveNavIndicator(activeBtn) {
  const indicator = $("navIndicator");
  if (!indicator || !activeBtn) return;
  indicator.style.transform = `translateY(${activeBtn.offsetTop}px)`;
  indicator.style.height = `${activeBtn.offsetHeight}px`;
}

function moveSegmentedThumb(container, thumb, activeBtn) {
  if (!container || !thumb || !activeBtn) return;
  thumb.style.width = `${activeBtn.offsetWidth}px`;
  thumb.style.transform = `translateX(${activeBtn.offsetLeft - 3}px)`;
}

function switchView(viewName) {
  state.view = viewName;
  document.querySelectorAll(".nav-item").forEach((btn) => {
    const active = btn.dataset.view === viewName;
    btn.classList.toggle("active", active);
    if (active) moveNavIndicator(btn);
  });

  document.querySelectorAll(".view-pane").forEach((pane) => {
    pane.classList.toggle("active", pane.id === `view-${viewName}`);
  });

  const [title, caption] = PAGE_TITLES[viewName] || ["AIGC创作台", ""];
  $("pageHeading").textContent = title;
  $("pageCaption").textContent = caption;

  if (viewName === "gallery") {
    requestAnimationFrame(() => {
      const activeSeg = $("timeSegmented").querySelector(".seg-btn.active");
      moveSegmentedThumb($("timeSegmented"), $("timeThumb"), activeSeg);
    });
    renderGallery();
  } else if (viewName === "studio") {
    renderStudioView();
    requestAnimationFrame(() => {
      const activeTab = $("studioTabSegmented")?.querySelector(".seg-btn.active");
      moveSegmentedThumb($("studioTabSegmented"), $("studioTabThumb"), activeTab);
    });
  } else if (viewName === "targets") {
    renderTargetsView();
  } else if (viewName === "settings") {
    renderSettingsView();
    requestAnimationFrame(() => {
      const activeSched = $("scheduleModeSegmented").querySelector(".seg-btn.active");
      moveSegmentedThumb($("scheduleModeSegmented"), $("scheduleModeThumb"), activeSched);
    });
  }
}

/* ==================== 多监控对象侧边栏切换器 ==================== */
function renderSidebarAccountSwitcher() {
  const cfg = state.config;
  const stats = state.stats || {};
  if (!cfg) return;

  const accCounts = stats.account_counts || {};
  const globalTotal = stats.global_total_notes ?? stats.total_notes ?? 0;
  const listEl = $("sidebarAccountList");

  const itemsHtml = [
    `<button class="switcher-item ${state.activeAccountId === "ALL" ? "active" : ""}" data-switch-acc="ALL">
      <span class="sw-avatar" style="background:linear-gradient(135deg,#007aff,#5856d6)">全</span>
      <span class="sw-name">全部监控对象</span>
      <span class="sw-count">${globalTotal}</span>
    </button>`,
  ];

  (cfg.accounts || []).forEach((acc) => {
    const cnt = accCounts[acc.id] || 0;
    const hasAvatar = Boolean(getAccountAvatarSrc(acc));
    itemsHtml.push(`
      <button class="switcher-item ${state.activeAccountId === acc.id ? "active" : ""}" data-switch-acc="${escapeHtml(acc.id)}" title="${escapeHtml(acc.name)}">
        <span class="sw-avatar" style="background:${hasAvatar ? "#f2f3f7" : escapeHtml(acc.avatar_color || "#1d1d1f")}">${renderAccountAvatarHtml(acc)}</span>
        <span class="sw-name">${escapeHtml(acc.name)}</span>
        <span class="sw-state-dot ${acc.enabled ? "" : "off"}" title="${acc.enabled ? "监控中" : "已暂停"}"></span>
        <span class="sw-count">${cnt}</span>
      </button>
    `);
  });

  listEl.innerHTML = itemsHtml.join("");
  listEl.querySelectorAll("[data-switch-acc]").forEach((btn) => {
    btn.addEventListener("click", () => selectActiveAccount(btn.dataset.switchAcc));
  });

  const activeObj = getActiveAccountObj();
  $("activeScopePill").textContent = activeObj ? activeObj.name : `全部对象 (${(cfg.accounts || []).length})`;
}

async function selectActiveAccount(accountId) {
  if (accountId === state.activeAccountId) return;
  const res = await pyApi("set_active_account", accountId);
  if (res && res.ok) {
    state.activeAccountId = res.active_account_id;
    state.stats = res.stats;
    state.notes = res.notes || [];
    state.gallery.category = "全部";
    state.gallery.date = "全部";
    renderAll();
    const acc = getActiveAccountObj();
    showToast(acc ? `已切换至：${acc.name}` : "已切换至：全部监控对象汇总", "info");
  }
}

/* ==================== 渲染总控 ==================== */
function renderAll() {
  renderSidebarAccountSwitcher();
  renderOverview();
  renderGalleryFilters();
  updateNavAiBadge();
  if (state.view === "gallery") renderGallery();
  if (state.view === "studio") renderStudioView();
  if (state.view === "targets") renderTargetsView();
  if (state.view === "settings") renderSettingsView();
  renderLiveState();
}

function updateNavAiBadge() {
  const el = $("navAiCount");
  if (!el) return;
  const cnt = Object.values(state.aiNoteSummary || {}).filter((s) => s && s.has_deconstruction).length;
  el.textContent = String(cnt);
}

function renderOverview() {
  const cfg = state.config;
  const stats = state.stats;
  if (!cfg || !stats) return;

  const activeAcc = getActiveAccountObj();
  const enabledCount = (cfg.accounts || []).filter((a) => a.enabled).length;

  if (activeAcc) {
    const hasAvatar = Boolean(getAccountAvatarSrc(activeAcc));
    $("heroAvatar").innerHTML = renderAccountAvatarHtml(activeAcc, "红");
    $("heroAvatar").style.background = hasAvatar ? "#f2f3f7" : (activeAcc.avatar_color || "#1d1d1f");
    $("heroAvatar").title = "点击同步该 UP 主最新小红书头像";
    $("heroScopeBadge").textContent = activeAcc.enabled ? "正在监控" : "已暂停监控";
    $("heroScopeBadge").className = activeAcc.enabled ? "chip chip-green" : "chip chip-amber";
    $("heroRedId").textContent = activeAcc.red_id
      ? `小红书号：${activeAcc.red_id}`
      : `ID：${activeAcc.user_id || activeAcc.id}`;
    $("heroAccountName").textContent = activeAcc.name;
    $("heroAccountDesc").textContent = activeAcc.notes || activeAcc.auto_classify_hint || activeAcc.profile_url;
    $("btnHeroOpenProfile").style.display = activeAcc.profile_url ? "inline-flex" : "none";
    $("btnHeroCrawlSingle").style.display = "inline-flex";
    $("btnHeroReviewAccount").style.display = "inline-flex";
  } else {
    const singleAcc = (cfg.accounts || []).length === 1 ? cfg.accounts[0] : null;
    if (singleAcc && getAccountAvatarSrc(singleAcc)) {
      $("heroAvatar").innerHTML = renderAccountAvatarHtml(singleAcc, "全");
      $("heroAvatar").style.background = "#f2f3f7";
    } else {
      $("heroAvatar").textContent = "全";
      $("heroAvatar").style.background = "linear-gradient(135deg, #007aff, #5856d6)";
    }
    $("heroAvatar").title = "点击同步所有监控对象真实头像";
    $("heroScopeBadge").textContent = `全部对象汇总 · ${enabledCount}/${(cfg.accounts || []).length} 启用`;
    $("heroScopeBadge").className = "chip chip-blue";
    $("heroRedId").textContent = cfg.auto_smart_classify ? "已开启内容自适应智能分类" : "仅按自定义规则分类";
    $("heroAccountName").textContent =
      (cfg.accounts || []).length === 1 ? cfg.accounts[0].name : `共 ${(cfg.accounts || []).length} 个监控对象`;
    $("heroAccountDesc").textContent =
      (cfg.accounts || []).map((a) => a.name).join("  ·  ") || "请点击左侧 + 添加监控对象";
    $("btnHeroOpenProfile").style.display = (cfg.accounts || []).length === 1 ? "inline-flex" : "none";
    $("btnHeroCrawlSingle").style.display = "none";
    $("btnHeroReviewAccount").style.display = singleAcc ? "inline-flex" : "none";
  }

  $("navNotesCount").textContent = String(stats.total_notes || 0);
  animateNumber("statNotes24h", stats.notes_24h || 0);
  animateNumber("statTotalNotes", stats.total_notes || 0);
  animateNumber("statTotalImages", stats.total_images || 0);
  $("statNotesToday").textContent = `今日发布 ${stats.notes_today || 0} 篇`;
  const missingVids = Number(stats.missing_videos) || 0;
  $("statTotalVideos").textContent = missingVids > 0
    ? `含 ${stats.total_videos || 0} 个视频原件 · ${missingVids} 个待补下`
    : `含 ${stats.total_videos || 0} 个视频原件`;
  const repairBtn = $("btnHeroRepairVideos");
  if (repairBtn) {
    repairBtn.style.display = missingVids > 0 ? "inline-flex" : "none";
    repairBtn.textContent = `补下缺失视频 (${missingVids})`;
  }
  $("statScheduleInterval").textContent = formatScheduleSummary(cfg);

  // 分类占比条（动态融合自定义类别 + 智能识别出的动态类别）
  const bar = $("overviewCatBar");
  const legend = $("overviewCatLegend");
  const catCounts = stats.category_counts || {};
  const dynamicColors = stats.category_colors || {};
  const total = stats.total_notes || 0;
  const colorMap = {};
  (cfg.categories || []).forEach((c) => { colorMap[c.name] = c.color; });
  Object.entries(dynamicColors).forEach(([k, v]) => { if (!colorMap[k]) colorMap[k] = v; });
  colorMap["其他"] = "#8E8E93";

  const entries = Object.entries(catCounts).sort((a, b) => b[1] - a[1]);
  if (total === 0 || entries.length === 0) {
    bar.innerHTML = `<div class="cat-bar-seg" style="width:100%;background:rgba(120,120,128,0.16)"></div>`;
    legend.innerHTML = (cfg.categories || [])
      .map(
        (c) => `
      <button class="legend-pill" data-cat="${escapeHtml(c.name)}">
        <span class="color-dot" style="background:${escapeHtml(c.color)}"></span>
        <span>${escapeHtml(c.name)}</span>
        <span style="color:var(--text-tertiary)">0</span>
      </button>`
      )
      .join("");
  } else {
    bar.innerHTML = entries
      .map(([name, cnt]) => {
        const pct = Math.max(4, (cnt / total) * 100);
        const color = colorMap[name] || "#007AFF";
        return `<div class="cat-bar-seg" style="width:${pct}%;background:${escapeHtml(color)}" title="${escapeHtml(name)}：${cnt} 篇" data-cat="${escapeHtml(name)}"></div>`;
      })
      .join("");
    legend.innerHTML = entries
      .map(([name, cnt]) => {
        const color = colorMap[name] || "#007AFF";
        return `
        <button class="legend-pill" data-cat="${escapeHtml(name)}">
          <span class="color-dot" style="background:${escapeHtml(color)}"></span>
          <span>${escapeHtml(name)}</span>
          <strong>${cnt}</strong>
        </button>`;
      })
      .join("");
  }

  bar.querySelectorAll("[data-cat]").forEach((el) => el.addEventListener("click", () => jumpToCategory(el.dataset.cat)));
  legend.querySelectorAll("[data-cat]").forEach((el) => el.addEventListener("click", () => jumpToCategory(el.dataset.cat)));

  const recentBox = $("overviewRecentList");
  const recent = (state.notes || []).slice(0, 6);
  if (recent.length === 0) {
    recentBox.innerHTML = `
      <div class="empty-state" style="grid-column:1/-1;padding:34px 16px;">
        <div class="empty-icon">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="4" width="18" height="16" rx="3"></rect><circle cx="8.5" cy="9.5" r="1.5"></circle><path d="M21 15l-5-5L7 19"></path></svg>
        </div>
        <div class="empty-title">当前视角暂无归档笔记</div>
        <div class="empty-sub">点左下角「登录小红书」扫码一次，再点右上角「立即抓取」，新笔记与高清原图会自动按时间和内容智能分类。</div>
      </div>`;
  } else {
    recentBox.innerHTML = recent
      .map((n) => {
        const cover = n.local_images && n.local_images[0] ? mediaUrl(n.local_images[0]) : "";
        return `
        <div class="mini-note-card" data-note-id="${escapeHtml(n.note_id)}">
          ${cover ? `<img class="mini-thumb" src="${cover}" loading="lazy" />` : `<div class="mini-thumb"></div>`}
          <div class="mini-body">
            <div>
              <span class="chip" style="background:${escapeHtml(n.category_color)}1f;color:${escapeHtml(n.category_color)};margin-bottom:5px;">
                ${escapeHtml(n.category)}
              </span>
              <div class="mini-title">${escapeHtml(n.title)}</div>
            </div>
            <div class="mini-meta">
              <span>${escapeHtml(n.account_name)}</span>
              <span>·</span>
              <span>${escapeHtml((n.publish_time || "").slice(5, 16))}</span>
            </div>
          </div>
        </div>`;
      })
      .join("");
    recentBox.querySelectorAll("[data-note-id]").forEach((card) => {
      card.addEventListener("click", () => openNoteDetail(card.dataset.noteId));
    });
  }
}

function jumpToCategory(catName) {
  state.gallery.category = catName;
  switchView("gallery");
  renderGalleryFilters();
  renderGallery();
}

function renderGalleryFilters() {
  const stats = state.stats || {};
  const cfg = state.config || {};

  const dateSelect = $("dateFilterSelect");
  const dates = stats.dates || [];
  const prevDate = state.gallery.date;
  dateSelect.innerHTML =
    `<option value="全部">全部日期</option>` +
    dates
      .map((d) => `<option value="${escapeHtml(d)}">${escapeHtml(d)} (${stats.date_counts[d] || 0})</option>`)
      .join("");
  dateSelect.value = dates.includes(prevDate) ? prevDate : "全部";
  state.gallery.date = dateSelect.value;

  const pillsBox = $("galleryCategoryPills");
  const catCounts = stats.category_counts || {};
  const dynamicColors = stats.category_colors || {};

  const seen = new Set(["全部"]);
  const allCats = [{ name: "全部", color: "#1d1d1f", count: stats.total_notes || 0 }];

  // 先展示实际有笔记的智能分类与自定义分类（按数量降序）
  Object.entries(catCounts)
    .sort((a, b) => b[1] - a[1])
    .forEach(([name, count]) => {
      if (!seen.has(name)) {
        seen.add(name);
        const rule = (cfg.categories || []).find((r) => r.name === name);
        allCats.push({ name, color: rule?.color || dynamicColors[name] || "#007AFF", count });
      }
    });

  // 补上数量为 0 的自定义规则
  (cfg.categories || []).forEach((c) => {
    if (!seen.has(c.name)) {
      seen.add(c.name);
      allCats.push({ name: c.name, color: c.color, count: 0 });
    }
  });

  pillsBox.innerHTML = allCats
    .map(
      (c) => `
    <button class="cat-pill ${state.gallery.category === c.name ? "active" : ""}" data-cat="${escapeHtml(c.name)}">
      ${c.name !== "全部" ? `<span class="color-dot" style="background:${escapeHtml(c.color)}"></span>` : ""}
      <span>${escapeHtml(c.name)}</span>
      <span class="cat-pill-count">${c.count}</span>
    </button>`
    )
    .join("");

  pillsBox.querySelectorAll(".cat-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.gallery.category = btn.dataset.cat;
      renderGalleryFilters();
      renderGallery();
    });
  });
}

function getFilteredNotes() {
  const { hours, category, date, query, sortBy, quickFilter } = state.gallery;
  const nowMs = Date.now();
  const q = (query || "").trim().toLowerCase();
  const aiMap = state.aiNoteSummary || {};

  const filtered = (state.notes || []).filter((n) => {
    if (category && category !== "全部" && n.category !== category) return false;
    if (date && date !== "全部" && n.publish_date !== date) return false;
    if (hours > 0 && n.publish_timestamp_ms < nowMs - hours * 3600 * 1000) return false;
    if (quickFilter === "starred" && !n.is_starred) return false;
    if (quickFilter === "unread" && n.is_read) return false;
    if (quickFilter === "analyzed" && !(aiMap[n.note_id] && aiMap[n.note_id].has_deconstruction)) return false;
    if (quickFilter === "normal" && n.note_type === "video") return false;
    if (quickFilter === "video" && n.note_type !== "video") return false;
    if (q) {
      const hay = `${n.title} ${n.desc} ${n.category} ${n.account_name} ${(n.tags || []).join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (sortBy === "liked") {
    filtered.sort(
      (a, b) =>
        parseCountValue(b.liked_count) - parseCountValue(a.liked_count) ||
        parseCountValue(b.collected_count) - parseCountValue(a.collected_count)
    );
  } else if (sortBy === "collected") {
    filtered.sort(
      (a, b) =>
        parseCountValue(b.collected_count) - parseCountValue(a.collected_count) ||
        parseCountValue(b.liked_count) - parseCountValue(a.liked_count)
    );
  }
  return filtered;
}

function renderGallery() {
  const container = $("galleryContainer");
  const list = getFilteredNotes();
  const aiMap = state.aiNoteSummary || {};

  if (list.length === 0) {
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="11" cy="11" r="7"></circle><line x1="20" y1="20" x2="16.65" y2="16.65"></line></svg>
        </div>
        <div class="empty-title">当前筛选条件下暂无笔记</div>
        <div class="empty-sub">可在左侧切换对标账号、放宽筛选条件，或点击「+ 导入单篇爆款」直接贴一条链接进来。</div>
      </div>`;
    return;
  }

  if (state.gallery.mode === "timeline") {
    const groups = {};
    list.forEach((n) => {
      const d = n.publish_date || "未知日期";
      if (!groups[d]) groups[d] = [];
      groups[d].push(n);
    });
    const sortedDates = Object.keys(groups).sort((a, b) => b.localeCompare(a));
    container.innerHTML = sortedDates
      .map(
        (d) => `
      <div class="timeline-group">
        <div class="timeline-date-head">
          <span class="timeline-date-pill">${escapeHtml(d)}</span>
          <span class="timeline-date-count">${groups[d].length} 篇笔记</span>
        </div>
        <div class="timeline-list">
          ${groups[d]
            .map((n) => {
              const cover = n.local_images && n.local_images[0] ? mediaUrl(n.local_images[0]) : "";
              const isAnalyzed = Boolean(aiMap[n.note_id] && aiMap[n.note_id].has_deconstruction);
              return `
              <div class="timeline-row" data-note-id="${escapeHtml(n.note_id)}">
                ${cover ? `<img class="timeline-thumb" src="${cover}" loading="lazy" />` : `<div class="timeline-thumb"></div>`}
                <div class="timeline-info">
                  <div class="timeline-title">
                    <span class="chip" style="background:${escapeHtml(n.category_color)}1e;color:${escapeHtml(n.category_color)};margin-right:7px;">${escapeHtml(n.category)}</span>
                    ${isAnalyzed ? `<span class="chip chip-purple" style="margin-right:6px;">✦ 已拆解</span>` : ""}
                    ${n.is_starred ? `<span style="color:#ff9500;margin-right:4px;">★</span>` : ""}
                    ${escapeHtml(n.title)}
                  </div>
                  <div class="timeline-desc">${escapeHtml(n.account_name)} · 赞 ${escapeHtml(n.liked_count)} · 藏 ${escapeHtml(n.collected_count)} · ${escapeHtml(n.desc || "无正文摘要")}</div>
                </div>
                <div class="timeline-right" style="display:flex;align-items:center;gap:10px;">
                  <div style="text-align:right;">
                    <div>${escapeHtml((n.publish_time || "").slice(11, 16))}</div>
                    <div>${(n.local_images || []).length} 张图片${n.local_video ? " · ▶ 视频已存" : (n.note_type === "video" ? " · 视频待补下" : "")}</div>
                  </div>
                  <button class="btn btn-ai-soft btn-xs" data-open-studio="${escapeHtml(n.note_id)}">✦ AI 拆解</button>
                </div>
              </div>`;
            })
            .join("")}
        </div>
      </div>`
      )
      .join("");
  } else {
    container.innerHTML = `<div class="gallery-grid">${list
      .map((n, idx) => {
        const cover = n.local_images && n.local_images[0] ? mediaUrl(n.local_images[0]) : "";
        const imgCount = (n.local_images || []).length;
        const isAnalyzed = Boolean(aiMap[n.note_id] && aiMap[n.note_id].has_deconstruction);
        return `
        <article class="note-card ${n.is_read ? "is-read" : ""}" style="animation-delay:${Math.min(idx * 24, 240)}ms" data-note-id="${escapeHtml(n.note_id)}">
          <div class="note-cover-wrap">
            ${cover ? `<img src="${cover}" loading="lazy" alt="${escapeHtml(n.title)}" />` : `<div class="cover-placeholder">暂无图片</div>`}
            <div class="cover-badge-left">
              <span class="color-dot" style="background:${escapeHtml(n.category_color)}"></span>
              <span>${escapeHtml(n.category)}</span>
            </div>
            <div class="cover-badge-right">${n.local_video ? "▶ 视频" : (n.note_type === "video" ? "视频待补下" : `${imgCount} 图`)}</div>
            <button type="button" class="note-card-star-btn ${n.is_starred ? "starred" : ""}" data-star-note="${escapeHtml(n.note_id)}" title="${n.is_starred ? "取消收藏" : "收藏此篇"}">${n.is_starred ? "★" : "☆"}</button>
            <button type="button" class="note-card-ai-btn ${isAnalyzed ? "analyzed" : ""}" data-open-studio="${escapeHtml(n.note_id)}">${isAnalyzed ? "✦ 已拆解" : "✦ AI 拆解"}</button>
          </div>
          <div class="note-card-body">
            <div class="note-card-title">${escapeHtml(n.title)}</div>
            <div class="note-card-meta">
              <span>${escapeHtml(n.account_name || "")}</span>
              <span>赞 ${escapeHtml(n.liked_count)} · 藏 ${escapeHtml(n.collected_count)}</span>
            </div>
          </div>
        </article>`;
      })
      .join("")}</div>`;
  }

  container.querySelectorAll("[data-star-note]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const nid = btn.dataset.starNote;
      const target = (state.notes || []).find((x) => x.note_id === nid);
      if (!target) return;
      const nextStar = !target.is_starred;
      const res = await pyApi("toggle_note_star", nid, nextStar);
      if (res && res.ok) {
        target.is_starred = nextStar;
        renderGallery();
        showToast(nextStar ? "已加入收藏" : "已取消收藏", "info");
      }
    });
  });

  container.querySelectorAll("[data-open-studio]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      openNoteInStudio(btn.dataset.openStudio);
    });
  });

  container.querySelectorAll("[data-note-id]").forEach((el) => {
    el.addEventListener("click", () => openNoteDetail(el.dataset.noteId));
  });
}

/* ==================== 视图 3：监控对象管理与智能分类 ==================== */
function renderTargetsView() {
  const cfg = state.config;
  const accCounts = (state.stats && state.stats.account_counts) || {};
  if (!cfg) return;

  $("optAutoSmartClassify").checked = cfg.auto_smart_classify !== false;

  const accBox = $("accountsList");
  accBox.innerHTML = (cfg.accounts || [])
    .map(
      (a, idx) => `
    <div class="account-row">
      <div class="hero-account-left" style="gap:12px;">
        <div class="sw-avatar" style="width:42px;height:42px;border-radius:13px;font-size:16px;background:${getAccountAvatarSrc(a) ? "#f2f3f7" : escapeHtml(a.avatar_color || "#1d1d1f")}">
          ${renderAccountAvatarHtml(a)}
        </div>
        <div class="account-row-main">
          <div class="account-row-title">
            <span>${escapeHtml(a.name)}</span>
            ${a.red_id ? `<span class="chip">小红书号 ${escapeHtml(a.red_id)}</span>` : ""}
            <span class="chip chip-blue">已存 ${accCounts[a.id] || 0} 篇</span>
          </div>
          <div class="account-row-url">${escapeHtml(a.notes || a.profile_url || a.user_id)}</div>
        </div>
      </div>
      <div class="account-row-ctrl">
        <button class="btn btn-ai-soft btn-xs" data-review-acc="${escapeHtml(a.id)}">${state.accountReviews && state.accountReviews[a.id] ? "✦ 查看复盘" : "✦ AI 复盘"}</button>
        <button class="btn btn-soft btn-xs" data-focus-acc="${escapeHtml(a.id)}">查看</button>
        <button class="btn btn-glass btn-xs" data-crawl-acc="${escapeHtml(a.id)}">立即抓取</button>
        <button class="btn btn-glass btn-xs" data-edit-acc="${idx}">编辑</button>
        <label class="apple-switch" title="启用/暂停自动巡检">
          <input type="checkbox" data-toggle-acc="${idx}" ${a.enabled ? "checked" : ""} />
          <span class="switch-slider"></span>
        </label>
        ${cfg.accounts.length > 1 ? `<button class="btn btn-danger-soft btn-xs" data-del-acc="${idx}">移除</button>` : ""}
      </div>
    </div>`
    )
    .join("");

  accBox.querySelectorAll("[data-review-acc]").forEach((btn) => {
    btn.addEventListener("click", () => openAccountReviewModal(btn.dataset.reviewAcc));
  });

  accBox.querySelectorAll("[data-focus-acc]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await selectActiveAccount(btn.dataset.focusAcc);
      switchView("overview");
    });
  });

  accBox.querySelectorAll("[data-crawl-acc]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const hours = Number($("quickWindowSelect").value) || 24;
      const res = await pyApi("start_crawl", hours, btn.dataset.crawlAcc);
      if (res) showToast(res.message, res.ok ? "info" : "warn");
    });
  });

  accBox.querySelectorAll("[data-edit-acc]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const acc = cfg.accounts[Number(btn.dataset.editAcc)];
      if (acc) openAccountModal(acc);
    });
  });

  accBox.querySelectorAll("[data-toggle-acc]").forEach((chk) => {
    chk.addEventListener("change", async () => {
      cfg.accounts[Number(chk.dataset.toggleAcc)].enabled = chk.checked;
      const res = await pyApi("save_settings", cfg);
      if (res && res.ok) {
        state.config = res.config;
        renderSidebarAccountSwitcher();
        showToast(chk.checked ? "已加入自动巡检" : "已暂停自动巡检", "success");
      }
    });
  });

  accBox.querySelectorAll("[data-del-acc]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const removed = cfg.accounts.splice(Number(btn.dataset.delAcc), 1)[0];
      if (removed && state.activeAccountId === removed.id) {
        cfg.active_account_id = "ALL";
        state.activeAccountId = "ALL";
      }
      const res = await pyApi("save_settings", cfg);
      if (res && res.ok) {
        state.config = res.config;
        loadBootstrap();
        showToast("已移除该监控对象", "info");
      }
    });
  });

  const catBox = $("categoriesEditor");
  catBox.innerHTML = (cfg.categories || [])
    .map(
      (c, idx) => `
    <div class="cat-edit-card" data-cat-idx="${idx}">
      <div class="cat-edit-top">
        <input type="color" class="color-picker-dot" value="${escapeHtml(c.color || "#007AFF")}" data-field="color" />
        <input type="text" class="apple-input" value="${escapeHtml(c.name)}" data-field="name" placeholder="类别名称" />
        <button class="btn btn-danger-soft btn-xs" data-del-cat="${idx}">删除</button>
      </div>
      <textarea class="cat-kw-input" data-field="keywords" placeholder="关键词用中文或英文逗号隔开">${escapeHtml((c.keywords || []).join("，"))}</textarea>
    </div>`
    )
    .join("");

  catBox.querySelectorAll("[data-del-cat]").forEach((btn) => {
    btn.addEventListener("click", () => {
      cfg.categories.splice(Number(btn.dataset.delCat), 1);
      renderTargetsView();
    });
  });
}

/* ==================== 视图 4：双模式巡检时间与设置 ==================== */
function renderDailyTimeChips() {
  const wrap = $("dailyTimeChips");
  if (!wrap) return;
  const times = state.dailyTimesDraft || [];
  if (times.length === 0) {
    wrap.innerHTML = `<span class="preset-label">请添加至少一个每日巡检时间点</span>`;
    return;
  }
  wrap.innerHTML = times
    .map(
      (hm) => `
    <span class="time-chip">
      <span>${escapeHtml(hm)}</span>
      <button type="button" class="time-chip-del" data-del-time="${escapeHtml(hm)}" title="移除">×</button>
    </span>`
    )
    .join("");

  wrap.querySelectorAll("[data-del-time]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.dailyTimesDraft = state.dailyTimesDraft.filter((t) => t !== btn.dataset.delTime);
      renderDailyTimeChips();
    });
  });
}

function setScheduleModeUI(mode) {
  state.scheduleModeDraft = mode === "daily_times" ? "daily_times" : "interval";
  const seg = $("scheduleModeSegmented");
  const thumb = $("scheduleModeThumb");
  seg.querySelectorAll(".seg-btn").forEach((b) => {
    const active = b.dataset.schedMode === state.scheduleModeDraft;
    b.classList.toggle("active", active);
    if (active) moveSegmentedThumb(seg, thumb, b);
  });
  $("panelIntervalMode").classList.toggle("hidden", state.scheduleModeDraft !== "interval");
  $("panelDailyTimesMode").classList.toggle("hidden", state.scheduleModeDraft !== "daily_times");
}

function renderSettingsView() {
  const cfg = state.config;
  if (!cfg) return;
  $("optScheduleEnabled").checked = Boolean(cfg.schedule_enabled);

  const mins = Number(cfg.interval_minutes) || 180;
  $("optIntervalMinutes").value = String(mins);
  const presetOpts = ["60", "120", "180", "360", "720", "1440"];
  $("optIntervalPreset").value = presetOpts.includes(String(mins)) ? String(mins) : "custom";

  state.dailyTimesDraft = [...(cfg.daily_times || ["09:00", "21:00"])];
  renderDailyTimeChips();
  setScheduleModeUI(cfg.schedule_mode || "interval");

  $("optWindowHours").value = String(cfg.window_hours || 24);
  $("optHeadlessCrawl").checked = Boolean(cfg.headless_crawl);
  $("optDownloadVideos").checked = Boolean(cfg.download_videos);
  $("optAutostart").checked = Boolean(state.autostart);

  const fs = cfg.feishu || {};
  $("optFeishuEnabled").checked = Boolean(fs.enabled);
  $("optFeishuWebhook").value = fs.webhook_url || "";
  $("optFeishuSecret").value = fs.sign_secret || "";
  $("optFeishuNewNotes").checked = fs.notify_on_new_notes !== false;
  $("optFeishuLoginExpired").checked = fs.notify_on_login_expired !== false;

  const ai = cfg.ai || {};
  const ds = ai.deepseek || {};
  const oa = ai.openai || {};
  $("optDeepseekKey").value = ds.api_key || "";
  $("optDeepseekUrl").value = ds.base_url || "https://api.deepseek.com/v1";
  $("optDeepseekModel").value = ds.model || "deepseek-chat";
  $("optDeepseekVision").checked = Boolean(ds.supports_vision);
  $("optOpenaiKey").value = oa.api_key || "";
  $("optOpenaiUrl").value = oa.base_url || "https://api.openai.com/v1";
  $("optOpenaiModel").value = oa.model || "gpt-6.3";
  $("optOpenaiVision").checked = oa.supports_vision !== false;
  $("optAiTextProvider").value = ai.text_provider || "deepseek";
  $("optAiVisionProvider").value = ai.vision_provider || "openai";
  $("optAiVideoAsr").checked = ai.enable_video_asr !== false;
  $("optCreatorPersona").value = ai.creator_persona || "";
  syncAiStrategyChips();

  const chip = $("settingsAiStatusChip");
  const hasDs = Boolean((ds.api_key || "").trim());
  const hasOa = Boolean((oa.api_key || "").trim());
  if (hasDs && hasOa) {
    chip.className = "chip chip-green";
    chip.textContent = "DeepSeek + ChatGPT 已就绪";
  } else if (hasDs || hasOa) {
    chip.className = "chip chip-blue";
    chip.textContent = hasOa ? `ChatGPT (${oa.model || "gpt-6.3"}) 已配置` : `DeepSeek (${ds.model || "deepseek-chat"}) 已配置`;
  } else {
    chip.className = "chip chip-amber";
    chip.textContent = "待填写密钥";
  }
  syncStudioProviderLabels();
}

function syncAiStrategyChips() {
  const tp = $("optAiTextProvider")?.value || "deepseek";
  const vp = $("optAiVisionProvider")?.value || "openai";
  let activeKey = "";
  if (tp === "openai" && vp === "openai") activeKey = "openai_all";
  else if (tp === "deepseek" && vp === "openai") activeKey = "hybrid";
  else if (tp === "deepseek" && vp === "deepseek") activeKey = "deepseek_all";

  document.querySelectorAll("[data-ai-strategy]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.aiStrategy === activeKey);
  });
}

/* ==================== 实时状态刷新 ==================== */
function renderLiveState() {
  const live = state.live;
  if (!live) return;

  const login = live.login_status || {};
  const dot = $("loginPulseDot");
  const titleEl = $("sidebarLoginTitle");
  const subEl = $("sidebarLoginSub");
  const chipEl = $("settingsLoginChip");
  const msgEl = $("settingsLoginMessage");

  if (live.is_logging_in) {
    dot.className = "pulse-dot busy";
    titleEl.textContent = "等待扫码登录…";
    subEl.textContent = "请在弹出的浏览器中扫码";
    chipEl.className = "chip chip-blue";
    chipEl.textContent = "等待扫码";
  } else if (login.logged_in) {
    dot.className = "pulse-dot online";
    titleEl.textContent = login.nickname ? `已登录 · ${login.nickname}` : "小红书已就绪";
    subEl.textContent = login.unverified ? "本地会话已保存" : "登录态核验有效";
    chipEl.className = "chip chip-green";
    chipEl.textContent = "登录有效";
  } else {
    dot.className = "pulse-dot offline";
    titleEl.textContent = "未登录小红书";
    subEl.textContent = "点下方按钮扫码一次即可";
    chipEl.className = "chip chip-amber";
    chipEl.textContent = "需要扫码";
  }
  if (msgEl) msgEl.textContent = login.message || "点击按钮打开独立浏览器扫码登录。";

  const crawlBtn = $("btnCrawlNow");
  const crawlLabel = $("btnCrawlLabel");
  const ribbon = $("progressRibbon");
  if (live.is_crawling) {
    crawlBtn.disabled = true;
    crawlBtn.classList.add("loading");
    crawlLabel.textContent = "抓取中…";
    ribbon.classList.add("active");
    const prog = live.progress || {};
    $("progressDetail").textContent = prog.detail || "正在抓取…";
    const cur = Number(prog.current) || 0;
    const tot = Number(prog.total) || 0;
    $("progressCount").textContent = tot > 0 ? `${cur} / ${tot}` : "处理中";
    const pct = tot > 0 ? Math.max(12, Math.min(100, Math.round((cur / tot) * 100))) : 28;
    $("progressFill").style.width = `${pct}%`;
  } else {
    crawlBtn.disabled = false;
    crawlBtn.classList.remove("loading");
    crawlLabel.textContent = "立即抓取";
    ribbon.classList.remove("active");
  }

  const sched = live.scheduler || {};
  const capsule = $("statusCapsule");
  if (live.is_crawling) {
    capsule.className = "status-capsule running";
    $("capsuleLabel").textContent = "巡检执行中";
    $("capsuleTimer").textContent = "LIVE";
  } else if (sched.enabled) {
    capsule.className = "status-capsule";
    $("capsuleLabel").textContent = "下次巡检";
    $("capsuleTimer").textContent = formatCountdown(sched.remaining_seconds);
    $("statNextRun").textContent = sched.next_run_at ? `预计 ${sched.next_run_at.slice(5, 16)}` : "倒计时中";
  } else {
    capsule.className = "status-capsule paused";
    $("capsuleLabel").textContent = "定时已暂停";
    $("capsuleTimer").textContent = "OFF";
    $("statNextRun").textContent = "可在设置中随时开启";
  }

  const logBox = $("logStream");
  if (logBox) {
    const logs = live.logs || [];
    if (logs.length === 0) {
      logBox.innerHTML = `<div class="log-item"><span class="log-time">--:--:--</span><span class="log-msg">暂无运行记录</span></div>`;
    } else {
      logBox.innerHTML = logs
        .slice(-40)
        .reverse()
        .map(
          (l) => `
        <div class="log-item ${escapeHtml(l.level)}">
          <span class="log-time">${escapeHtml(l.time)}</span>
          <span class="log-msg">${escapeHtml(l.message)}</span>
        </div>`
        )
        .join("");
    }
  }
}

/* ==================== 弹窗：新增 / 编辑监控对象 ==================== */
function openAccountModal(existingAcc = null) {
  if (existingAcc) {
    $("accountModalTitle").textContent = "编辑监控对象";
    $("editAccId").value = existingAcc.id;
    $("editAccName").value = existingAcc.name || "";
    $("editAccUrl").value = existingAcc.profile_url || "";
    $("editAccRedId").value = existingAcc.red_id || "";
    $("editAccNotes").value = existingAcc.notes || "";
    $("editAccColor").value = existingAcc.avatar_color || "#007AFF";
    $("btnConfirmAccountModal").textContent = "保存修改";
  } else {
    $("accountModalTitle").textContent = "添加监控对象";
    $("editAccId").value = "";
    $("editAccName").value = "";
    $("editAccUrl").value = "";
    $("editAccRedId").value = "";
    $("editAccNotes").value = "";
    $("editAccColor").value = "#007AFF";
    $("btnConfirmAccountModal").textContent = "确认添加";
  }
  $("accountModalBackdrop").classList.add("open");
}

function closeAccountModal() {
  $("accountModalBackdrop").classList.remove("open");
}

/* ==================== 高清笔记详情灯箱（支持原图与本地视频播放） ==================== */
function getModalMediaItems(note) {
  if (!note) return [];
  const items = [];
  const imgs = note.local_images || [];
  const poster = imgs.length > 0 ? mediaUrl(imgs[0]) : "";
  if (note.local_video) {
    items.push({ type: "video", src: mediaUrl(note.local_video), poster });
  }
  imgs.forEach((p) => {
    items.push({ type: "image", src: mediaUrl(p) });
  });
  return items;
}

function stopModalVideo(clearSrc = false) {
  const vid = $("detailMainVideo");
  if (!vid) return;
  try {
    vid.pause();
    if (clearSrc) {
      vid.removeAttribute("src");
      vid.removeAttribute("poster");
      vid.load();
    }
  } catch (_) {}
}

function openNoteDetail(noteId) {
  const note = (state.notes || []).find((n) => n.note_id === noteId);
  if (!note) return;
  state.modal.note = note;
  state.modal.imgIndex = 0;

  if (!note.is_read) {
    note.is_read = true;
    pyApi("mark_note_read", note.note_id, true);
    if (state.view === "gallery") renderGallery();
  }

  renderNoteDetailMeta(note);
  renderModalImages();
  $("noteModalBackdrop").classList.add("open");
}

function renderNoteDetailMeta(note) {
  const srcText = SOURCE_LABELS[note.classify_source] || "自动分类";
  const videoTag = note.local_video
    ? `<span class="chip chip-green">本地视频可播</span>`
    : (note.note_type === "video" ? `<span class="chip chip-amber">视频笔记（原片待补下）</span>` : `<span class="chip">图文笔记</span>`);

  $("detailBadges").innerHTML = `
    <span class="chip" style="background:${escapeHtml(note.category_color)}22;color:${escapeHtml(note.category_color)}">${escapeHtml(note.category)}</span>
    <span class="chip">${escapeHtml(srcText)}</span>
    ${videoTag}
    ${note.ip_location ? `<span class="chip">IP：${escapeHtml(note.ip_location)}</span>` : ""}
  `;
  $("detailTitle").textContent = note.title || "无标题笔记";
  $("detailMetaRow").textContent = `${note.account_name} · 发布于 ${note.publish_time || "未知"} · 归档于 ${note.captured_at || ""}`;
  $("detailDesc").textContent = note.desc || "（无正文文字）";
  $("detailTags").innerHTML = (note.tags || [])
    .map((t) => `<span class="chip chip-blue">#${escapeHtml(t)}</span>`)
    .join("");
  $("detailStatsBar").innerHTML = `
    <span>赞 ${escapeHtml(note.liked_count)}</span>
    <span>收藏 ${escapeHtml(note.collected_count)}</span>
    <span>评论 ${escapeHtml(note.comment_count)}</span>
    <span>分享 ${escapeHtml(note.share_count)}</span>
  `;

  const repairBtn = $("btnDetailRepairVideo");
  if (repairBtn) {
    repairBtn.style.display = note.note_type === "video" && !note.local_video ? "inline-flex" : "none";
  }
  const openFolderBtn = $("btnDetailOpenFolder");
  if (openFolderBtn) {
    openFolderBtn.textContent = note.note_type === "video" ? "打开本地视频目录" : "打开本地图片目录";
  }
  const starBtn = $("btnDetailStar");
  if (starBtn) {
    starBtn.textContent = note.is_starred ? "★ 已收藏" : "☆ 收藏";
  }
}

function renderModalImages() {
  const note = state.modal.note;
  if (!note) return;
  const items = getModalMediaItems(note);
  const mainImg = $("detailMainImg");
  const mainVideo = $("detailMainVideo");
  const thumbs = $("detailThumbs");
  const counter = $("detailImgCounter");

  if (items.length === 0) {
    stopModalVideo(true);
    mainVideo.style.display = "none";
    mainImg.style.display = "none";
    counter.style.display = "block";
    counter.textContent = "无媒体文件";
    thumbs.innerHTML = "";
    $("btnPrevImg").style.display = "none";
    $("btnNextImg").style.display = "none";
    return;
  }

  const idx = ((state.modal.imgIndex % items.length) + items.length) % items.length;
  state.modal.imgIndex = idx;
  const activeItem = items[idx];

  if (activeItem.type === "video") {
    mainImg.style.display = "none";
    mainVideo.style.display = "block";
    if (activeItem.poster) {
      mainVideo.poster = activeItem.poster;
    } else {
      mainVideo.removeAttribute("poster");
    }
    if (mainVideo.dataset.loadedSrc !== activeItem.src) {
      mainVideo.dataset.loadedSrc = activeItem.src;
      mainVideo.src = activeItem.src;
      mainVideo.load();
    }
    // 播放视频时隐藏底部计数器，避免遮挡播放器进度条
    counter.style.display = "none";
  } else {
    stopModalVideo(false);
    mainVideo.style.display = "none";
    mainImg.style.display = "block";
    mainImg.style.opacity = "0.4";
    mainImg.src = activeItem.src;
    mainImg.onload = () => { mainImg.style.opacity = "1"; };
    counter.style.display = "block";
    const imageOffset = note.local_video ? idx : idx + 1;
    const totalImages = (note.local_images || []).length;
    counter.textContent = note.local_video ? `封面 / 图 ${imageOffset} / ${totalImages}` : `${idx + 1} / ${items.length}`;
  }

  $("btnPrevImg").style.display = items.length > 1 ? "block" : "none";
  $("btnNextImg").style.display = items.length > 1 ? "block" : "none";

  thumbs.innerHTML = items
    .map((item, i) => {
      if (item.type === "video") {
        return `<button type="button" class="detail-thumb-video ${i === idx ? "active" : ""}" data-img-idx="${i}" title="播放本地视频">
          ${item.poster ? `<img src="${item.poster}" alt="视频" />` : ""}
          <span class="thumb-play-icon">▶</span>
        </button>`;
      }
      return `<img class="detail-thumb-item ${i === idx ? "active" : ""}" src="${item.src}" data-img-idx="${i}" alt="笔记图片" />`;
    })
    .join("");

  thumbs.querySelectorAll("[data-img-idx]").forEach((t) => {
    t.addEventListener("click", () => {
      state.modal.imgIndex = Number(t.dataset.imgIdx);
      renderModalImages();
    });
  });
}

function closeNoteDetail() {
  stopModalVideo(true);
  const mainVideo = $("detailMainVideo");
  if (mainVideo) delete mainVideo.dataset.loadedSrc;
  $("noteModalBackdrop").classList.remove("open");
}

/* ==================== 与 Python 后端通信 ==================== */
async function pyApi(method, ...args) {
  if (!window.pywebview || !window.pywebview.api || !window.pywebview.api[method]) {
    return null;
  }
  try {
    return await window.pywebview.api[method](...args);
  } catch (err) {
    console.error("API调用异常:", method, err);
    showToast(`操作失败：${err}`, "error");
    return null;
  }
}

async function loadBootstrap() {
  const data = await pyApi("get_bootstrap");
  if (!data) return;
  state.config = data.config;
  state.activeAccountId = data.active_account_id || "ALL";
  state.stats = data.stats;
  state.notes = data.notes || [];
  state.aiNoteSummary = data.ai_note_summary || {};
  state.accountReviews = data.account_reviews || {};
  state.live = data.live;
  state.autostart = Boolean(data.autostart);
  state.lastDataVersion = data.live ? data.live.data_version : 0;
  renderAll();

  // 若本地已有登录态但存在尚未同步真实头像的监控对象，启动时自动补拉一次
  if (
    !state.autoAvatarTriggered &&
    state.live?.login_status?.logged_in &&
    !state.live?.is_crawling &&
    (state.config?.accounts || []).some((a) => a.enabled && !a.avatar_local)
  ) {
    state.autoAvatarTriggered = true;
    pyApi("sync_avatars", "ALL");
  }
}

async function pollLive() {
  const live = await pyApi("get_live_state");
  if (!live) return;
  const wasCrawling = state.live ? state.live.is_crawling : false;
  state.live = live;
  renderLiveState();

  if (live.data_version !== state.lastDataVersion) {
    state.lastDataVersion = live.data_version;
    const fresh = await pyApi("get_bootstrap");
    if (fresh) {
      state.config = fresh.config;
      state.activeAccountId = fresh.active_account_id || "ALL";
      state.stats = fresh.stats;
      state.notes = fresh.notes || [];
      state.aiNoteSummary = fresh.ai_note_summary || {};
      state.accountReviews = fresh.account_reviews || {};
      renderAll();

      // 若详情弹窗处于打开状态，实时同步最新笔记（例如补下视频完成后自动切为可播放状态）
      if ($("noteModalBackdrop").classList.contains("open") && state.modal.note) {
        const prevHadVideo = Boolean(state.modal.note.local_video);
        const updatedNote = (state.notes || []).find((n) => n.note_id === state.modal.note.note_id);
        if (updatedNote) {
          state.modal.note = updatedNote;
          if (!prevHadVideo && updatedNote.local_video) {
            state.modal.imgIndex = 0;
          }
          renderNoteDetailMeta(updatedNote);
          renderModalImages();
        }
      }
    }
    if (wasCrawling && !live.is_crawling && live.last_run) {
      const r = live.last_run;
      if (r.kind === "video_repair") {
        showToast(r.message || (r.success ? "视频补全完成" : "视频补全未完成"), r.success ? "success" : "warn");
      } else if (r.success) {
        const vidPart = r.videos_downloaded ? `，${r.videos_downloaded} 个视频` : "";
        showToast(`巡检完成：新增 ${r.new_notes_count} 篇笔记，${r.images_downloaded} 张原图${vidPart}`, "success");
      } else {
        showToast(r.error_message || "巡检未完成，请查看日志", "warn");
      }
    }
  }
}

/* ==================== 事件绑定 ==================== */
function bindEvents() {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  const doLogin = async () => {
    const res = await pyApi("start_login");
    if (res) showToast(res.message, res.ok ? "info" : "warn");
  };
  $("btnSidebarLogin").addEventListener("click", doLogin);
  $("btnSettingsLogin").addEventListener("click", doLogin);

  $("btnCheckLogin").addEventListener("click", async () => {
    const res = await pyApi("check_login");
    if (res) showToast(res.message, res.ok ? "info" : "warn");
  });

  // 顶部「立即抓取」默认抓当前选中对象（全部对象则抓所有启用对象）
  $("btnCrawlNow").addEventListener("click", async () => {
    const hours = Number($("quickWindowSelect").value) || 24;
    const res = await pyApi("start_crawl", hours, state.activeAccountId);
    if (res) showToast(res.message, res.ok ? "info" : "warn");
  });

  $("btnHeroCrawlSingle").addEventListener("click", async () => {
    const hours = Number($("quickWindowSelect").value) || 24;
    const res = await pyApi("start_crawl", hours, state.activeAccountId);
    if (res) showToast(res.message, res.ok ? "info" : "warn");
  });

  $("btnHeroRepairVideos").addEventListener("click", async () => {
    const res = await pyApi("repair_videos", state.activeAccountId, "");
    if (res) showToast(res.message, res.ok ? "info" : "warn");
  });

  $("btnCancelCrawl").addEventListener("click", async () => {
    const res = await pyApi("cancel_crawl");
    if (res) showToast(res.message, "warn");
  });

  $("btnOpenFolder").addEventListener("click", () => pyApi("open_output_dir"));
  $("btnOpenExcel").addEventListener("click", async () => {
    const res = await pyApi("open_excel");
    if (res && res.message) showToast(res.message, res.ok ? "success" : "warn");
  });

  $("btnHeroOpenProfile").addEventListener("click", () => {
    const acc = getActiveAccountObj() || state.config?.accounts?.[0];
    if (acc && acc.profile_url) pyApi("open_external_url", acc.profile_url);
  });
  $("heroAvatar").addEventListener("click", async () => {
    const res = await pyApi("sync_avatars", state.activeAccountId);
    if (res) showToast(res.message, res.ok ? "info" : "warn");
  });
  $("btnSyncAllAvatars").addEventListener("click", async () => {
    const res = await pyApi("sync_avatars", "ALL");
    if (res) showToast(res.message, res.ok ? "info" : "warn");
  });
  $("btnHeroGoGallery").addEventListener("click", () => switchView("gallery"));
  $("btnOverviewSeeAll").addEventListener("click", () => switchView("gallery"));
  $("btnClearLogs").addEventListener("click", async () => {
    await pyApi("clear_logs");
    pollLive();
  });

  // 画廊时间分段控制
  const segBox = $("timeSegmented");
  const segThumb = $("timeThumb");
  segBox.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      segBox.querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      moveSegmentedThumb(segBox, segThumb, btn);
      state.gallery.hours = Number(btn.dataset.hours) || 0;
      renderGallery();
    });
  });

  $("dateFilterSelect").addEventListener("change", (e) => {
    state.gallery.date = e.target.value;
    renderGallery();
  });

  $("gallerySearch").addEventListener("input", (e) => {
    state.gallery.query = e.target.value;
    renderGallery();
  });

  $("galleryModeSwitch").querySelectorAll(".mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("galleryModeSwitch").querySelectorAll(".mode-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.gallery.mode = btn.dataset.mode;
      renderGallery();
    });
  });

  // 详情灯箱事件
  $("btnCloseNoteModal").addEventListener("click", closeNoteDetail);
  $("noteModalBackdrop").addEventListener("click", (e) => {
    if (e.target === $("noteModalBackdrop")) closeNoteDetail();
  });
  $("btnPrevImg").addEventListener("click", () => {
    state.modal.imgIndex -= 1;
    renderModalImages();
  });
  $("btnNextImg").addEventListener("click", () => {
    state.modal.imgIndex += 1;
    renderModalImages();
  });
  $("btnDetailRepairVideo").addEventListener("click", async () => {
    if (!state.modal.note?.note_id) return;
    const res = await pyApi("repair_videos", state.modal.note.account_id || "ALL", state.modal.note.note_id);
    if (res) showToast(res.message, res.ok ? "info" : "warn");
  });
  $("btnDetailOpenFolder").addEventListener("click", () => {
    if (state.modal.note?.folder_rel_path) pyApi("open_note_folder", state.modal.note.folder_rel_path);
  });
  $("btnDetailOpenUrl").addEventListener("click", () => {
    if (state.modal.note?.note_url) pyApi("open_external_url", state.modal.note.note_url);
  });

  document.addEventListener("keydown", (e) => {
    if ($("noteModalBackdrop").classList.contains("open")) {
      if (e.key === "Escape") closeNoteDetail();
      if (e.key === "ArrowLeft") { state.modal.imgIndex -= 1; renderModalImages(); }
      if (e.key === "ArrowRight") { state.modal.imgIndex += 1; renderModalImages(); }
    }
  });

  // 添加/编辑监控对象弹窗
  $("btnOpenAddAccount").addEventListener("click", () => openAccountModal(null));
  $("btnSidebarAddAccount").addEventListener("click", () => openAccountModal(null));
  $("btnCloseAccountModal").addEventListener("click", closeAccountModal);
  $("btnCancelAccountModal").addEventListener("click", closeAccountModal);
  $("btnConfirmAccountModal").addEventListener("click", async () => {
    const editId = $("editAccId").value.trim();
    const payload = {
      id: editId,
      name: $("editAccName").value.trim(),
      profile_url: $("editAccUrl").value.trim(),
      red_id: $("editAccRedId").value.trim(),
      notes: $("editAccNotes").value.trim(),
      avatar_color: $("editAccColor").value,
    };
    const res = editId
      ? await pyApi("update_account", payload)
      : await pyApi("add_account", payload);
    if (res && res.ok) {
      state.config = res.config;
      closeAccountModal();
      await loadBootstrap();
      showToast(res.message, "success");
    } else if (res) {
      showToast(res.message, "warn");
    }
  });

  // 智能分类控制
  $("btnSmartReclassify").addEventListener("click", async () => {
    const res = await pyApi("smart_reclassify", state.activeAccountId);
    if (res && res.ok) {
      showToast(res.message, "success");
      await loadBootstrap();
    }
  });

  $("btnAddCategory").addEventListener("click", () => {
    if (!state.config) return;
    state.config.categories.push({
      name: "新类别",
      color: "#5856D6",
      keywords: [],
      prefer_video: false,
    });
    renderTargetsView();
  });

  $("btnSaveCategories").addEventListener("click", async () => {
    if (!state.config) return;
    const cards = $("categoriesEditor").querySelectorAll(".cat-edit-card");
    const updated = [];
    cards.forEach((card) => {
      const name = card.querySelector('[data-field="name"]').value.trim();
      const color = card.querySelector('[data-field="color"]').value;
      const kwRaw = card.querySelector('[data-field="keywords"]').value;
      const keywords = kwRaw
        .split(/[,，、\n]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      if (name) {
        updated.push({ name, color, keywords, prefer_video: name.includes("短片") || name.includes("视频") });
      }
    });
    state.config.categories = updated;
    state.config.auto_smart_classify = $("optAutoSmartClassify").checked;
    const res = await pyApi("save_settings", state.config);
    if (res && res.ok) {
      state.config = res.config;
      showToast(res.message, "success");
      loadBootstrap();
    }
  });

  // 双模式定时切换与编辑
  $("scheduleModeSegmented").querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setScheduleModeUI(btn.dataset.schedMode));
  });

  $("optIntervalPreset").addEventListener("change", (e) => {
    if (e.target.value !== "custom") {
      $("optIntervalMinutes").value = e.target.value;
    }
  });

  $("optIntervalMinutes").addEventListener("input", (e) => {
    const presetOpts = ["60", "120", "180", "360", "720", "1440"];
    $("optIntervalPreset").value = presetOpts.includes(e.target.value) ? e.target.value : "custom";
  });

  $("btnAddDailyTime").addEventListener("click", () => {
    const val = ($("inputNewDailyTime").value || "").trim();
    if (!val) return;
    if (!state.dailyTimesDraft.includes(val)) {
      state.dailyTimesDraft = [...state.dailyTimesDraft, val].sort();
      renderDailyTimeChips();
    }
  });

  document.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.dailyTimesDraft = btn.dataset.preset.split(",").filter(Boolean).sort();
      renderDailyTimeChips();
    });
  });

  $("btnSaveGeneralSettings").addEventListener("click", async () => {
    if (!state.config) return;
    state.config.schedule_enabled = $("optScheduleEnabled").checked;
    state.config.schedule_mode = state.scheduleModeDraft;
    state.config.interval_minutes = Math.max(15, Number($("optIntervalMinutes").value) || 180);
    state.config.daily_times =
      state.dailyTimesDraft.length > 0 ? [...state.dailyTimesDraft] : ["09:00", "21:00"];
    state.config.window_hours = Number($("optWindowHours").value) || 24;
    state.config.headless_crawl = $("optHeadlessCrawl").checked;
    state.config.download_videos = $("optDownloadVideos").checked;
    const res = await pyApi("save_settings", state.config);
    if (res && res.ok) {
      state.config = res.config;
      showToast("巡检时间与策略已保存并生效", "success");
      await loadBootstrap();
    }
  });

  $("optAutostart").addEventListener("change", async (e) => {
    const res = await pyApi("set_autostart", e.target.checked);
    if (res && res.ok) {
      state.autostart = e.target.checked;
      showToast(e.target.checked ? "已开启开机自启" : "已关闭开机自启", "success");
    } else {
      e.target.checked = !e.target.checked;
      showToast(res?.message || "设置失败", "error");
    }
  });

  // 飞书预留配置保存与报文预览
  $("btnSaveFeishu").addEventListener("click", async () => {
    if (!state.config) return;
    state.config.feishu = {
      enabled: $("optFeishuEnabled").checked,
      webhook_url: $("optFeishuWebhook").value.trim(),
      sign_secret: $("optFeishuSecret").value.trim(),
      notify_on_new_notes: $("optFeishuNewNotes").checked,
      notify_on_login_expired: $("optFeishuLoginExpired").checked,
    };
    const res = await pyApi("save_settings", state.config);
    if (res && res.ok) {
      state.config = res.config;
      showToast("飞书预留配置已保存（当前暂不发送）", "success");
    }
  });

  $("btnPreviewFeishu").addEventListener("click", async () => {
    const res = await pyApi("preview_feishu_payload");
    if (res && res.ok) {
      $("feishuPreviewHint").textContent = res.message;
      $("feishuPreviewCode").textContent = JSON.stringify(res.payload, null, 2);
      $("feishuPreviewBackdrop").classList.add("open");
    }
  });
  $("btnCloseFeishuPreview").addEventListener("click", () => {
    $("feishuPreviewBackdrop").classList.remove("open");
  });

  bindStudioAndAiEvents();

  window.addEventListener("resize", () => {
    const activeNav = document.querySelector(".nav-item.active");
    if (activeNav) moveNavIndicator(activeNav);
    const activeSeg = $("timeSegmented")?.querySelector(".seg-btn.active");
    if (activeSeg) moveSegmentedThumb($("timeSegmented"), $("timeThumb"), activeSeg);
    const activeSched = $("scheduleModeSegmented")?.querySelector(".seg-btn.active");
    if (activeSched) moveSegmentedThumb($("scheduleModeSegmented"), $("scheduleModeThumb"), activeSched);
    const activeStudioTab = $("studioTabSegmented")?.querySelector(".seg-btn.active");
    if (activeStudioTab) moveSegmentedThumb($("studioTabSegmented"), $("studioTabThumb"), activeStudioTab);
    const activeImportTab = $("importModeSegmented")?.querySelector(".seg-btn.active");
    if (activeImportTab) moveSegmentedThumb($("importModeSegmented"), $("importModeThumb"), activeImportTab);
  });
}

/* ==================== AI 拆解与仿写工作台 ==================== */

function getStudioNote() {
  const list = state.notes || [];
  if (state.studio.noteId) {
    const found = list.find((n) => n.note_id === state.studio.noteId);
    if (found) return found;
  }
  return list[0] || null;
}

async function openNoteInStudio(noteId, targetTab = "deconstruct") {
  closeNoteDetail();
  state.studio.noteId = noteId || "";
  state.studio.tab = targetTab;
  state.studio.activeRewriteIdx = 0;
  switchView("studio");
  await loadStudioWorkspace(state.studio.noteId);
}

function setStudioTab(tabName) {
  state.studio.tab = tabName === "rewrite" ? "rewrite" : "deconstruct";
  const seg = $("studioTabSegmented");
  const thumb = $("studioTabThumb");
  if (seg && thumb) {
    seg.querySelectorAll(".seg-btn").forEach((b) => {
      const active = b.dataset.studioTab === state.studio.tab;
      b.classList.toggle("active", active);
      if (active) moveSegmentedThumb(seg, thumb, b);
    });
  }
  $("studioPanelDeconstruct").classList.toggle("active", state.studio.tab === "deconstruct");
  $("studioPanelRewrite").classList.toggle("active", state.studio.tab === "rewrite");
}

function resolveEffectiveProvider(ai, requested, needVision) {
  const hasDs = Boolean((ai.deepseek?.api_key || "").trim());
  const hasOa = Boolean((ai.openai?.api_key || "").trim());
  if (requested === "deepseek") return "deepseek";
  if (requested === "openai") return "openai";
  if (needVision) {
    const pref = ai.vision_provider || "openai";
    if (pref === "openai" && hasOa) return "openai";
    if (pref === "deepseek" && hasDs) return "deepseek";
    return hasOa ? "openai" : "deepseek";
  }
  const pref = ai.text_provider || "deepseek";
  if (pref === "openai" && hasOa) return "openai";
  if (pref === "deepseek" && hasDs) return "deepseek";
  return hasDs ? "deepseek" : "openai";
}

function syncStudioProviderLabels() {
  const ai = state.config?.ai || {};
  const dsModel = (ai.deepseek?.model || "deepseek-chat").trim();
  const oaModel = (ai.openai?.model || "gpt-6.3").trim();
  const dsVis = Boolean(ai.deepseek?.supports_vision);
  const oaVis = ai.openai?.supports_vision !== false;

  const autoDecKey = resolveEffectiveProvider(ai, "auto", true);
  const autoTextKey = resolveEffectiveProvider(ai, "auto", false);
  const labelOf = (k) => (k === "openai" ? `ChatGPT · ${oaModel}` : `DeepSeek · ${dsModel}`);

  const decSel = $("studioDeconstructProvider");
  if (decSel && decSel.options.length >= 3) {
    decSel.options[0].textContent = `默认策略（${labelOf(autoDecKey)}）`;
    decSel.options[1].textContent = `ChatGPT（${oaModel}${oaVis ? " · 识图" : ""}）`;
    decSel.options[2].textContent = `DeepSeek（${dsModel}${dsVis ? " · 识图" : ""}）`;
  }

  const rwSel = $("rewriteProviderSelect");
  if (rwSel && rwSel.options.length >= 3) {
    rwSel.options[0].textContent = `默认策略（${labelOf(autoTextKey)}）`;
    rwSel.options[1].textContent = `ChatGPT（${oaModel}）`;
    rwSel.options[2].textContent = `DeepSeek（${dsModel}）`;
  }

  const revSel = $("accountReviewProvider");
  if (revSel && revSel.options.length >= 3) {
    revSel.options[0].textContent = `默认（${labelOf(autoTextKey)}）`;
    revSel.options[1].textContent = `ChatGPT（${oaModel}）`;
    revSel.options[2].textContent = `DeepSeek（${dsModel}）`;
  }

  const decModInput = $("studioDeconstructModel");
  if (decModInput && decSel) {
    const eff = resolveEffectiveProvider(ai, decSel.value || "auto", true);
    decModInput.placeholder = `可选指定模型（默认 ${eff === "openai" ? oaModel : dsModel}）`;
  }
  const rwModInput = $("rewriteModelInput");
  if (rwModInput && rwSel) {
    const eff = resolveEffectiveProvider(ai, rwSel.value || "auto", false);
    rwModInput.placeholder = `可选指定模型（默认 ${eff === "openai" ? oaModel : dsModel}）`;
  }
}

function renderStudioModelStatus() {
  const el = $("studioModelStatus");
  if (!el) return;
  const ai = state.config?.ai || {};
  const hasDs = Boolean((ai.deepseek?.api_key || "").trim());
  const hasOa = Boolean((ai.openai?.api_key || "").trim());
  const dsModel = (ai.deepseek?.model || "deepseek-chat").trim();
  const oaModel = (ai.openai?.model || "gpt-6.3").trim();
  const pills = [];
  pills.push(
    `<button type="button" class="chip chip-clickable ${hasDs ? "chip-green" : ""}" data-jump-ai-settings="1" title="点击前往配置 DeepSeek 模型">DeepSeek ${hasDs ? `· ${escapeHtml(dsModel)}` : "未配"}</button>`
  );
  pills.push(
    `<button type="button" class="chip chip-clickable ${hasOa ? "chip-green" : ""}" data-jump-ai-settings="1" title="点击前往配置 ChatGPT 模型">ChatGPT ${hasOa ? `· ${escapeHtml(oaModel)}` : "未配"}</button>`
  );
  el.innerHTML = pills.join("");
  el.querySelectorAll("[data-jump-ai-settings]").forEach((btn) => {
    btn.addEventListener("click", () => switchView("settings"));
  });
  syncStudioProviderLabels();
}

async function loadStudioWorkspace(noteId) {
  const note = noteId ? (state.notes || []).find((n) => n.note_id === noteId) : getStudioNote();
  if (!note) {
    state.studio.workspace = null;
    renderStudioView();
    return;
  }
  state.studio.noteId = note.note_id;
  const res = await pyApi("get_note_workspace", note.note_id);
  if (res && res.ok) {
    state.studio.workspace = res.workspace || {};
    state.studio.activeRewriteIdx = 0;
  } else {
    state.studio.workspace = {};
  }
  renderStudioView();
}

function renderStudioView() {
  renderStudioModelStatus();
  const list = state.notes || [];
  const sel = $("studioNoteSelect");
  const aiMap = state.aiNoteSummary || {};

  if (!list.length) {
    if (sel) sel.innerHTML = `<option value="">暂无素材，请先抓取或导入单篇爆款</option>`;
    $("studioEmptyState").style.display = "block";
    $("studioWorkspaceBody").style.display = "none";
    return;
  }

  $("studioEmptyState").style.display = "none";
  $("studioWorkspaceBody").style.display = "grid";

  const activeNote = getStudioNote();
  if (activeNote && state.studio.noteId !== activeNote.note_id) {
    state.studio.noteId = activeNote.note_id;
    loadStudioWorkspace(activeNote.note_id);
  }

  if (sel) {
    sel.innerHTML = list
      .map((n) => {
        const tag = aiMap[n.note_id]?.has_deconstruction ? "✦ " : "";
        const typeMark = n.note_type === "video" ? "[视频] " : "[图文] ";
        return `<option value="${escapeHtml(n.note_id)}" ${n.note_id === state.studio.noteId ? "selected" : ""}>${tag}${typeMark}${escapeHtml(n.title || n.note_id)} · ${escapeHtml(n.account_name || "")}</option>`;
      })
      .join("");
  }

  if (!activeNote) return;

  // 左栏原笔记信息
  const coverBox = $("studioSourceCover");
  const coverSrc = activeNote.local_images && activeNote.local_images[0] ? mediaUrl(activeNote.local_images[0]) : "";
  const mediaHint = activeNote.local_video
    ? "▶ 本地视频可抽帧"
    : `${(activeNote.local_images || []).length} 张原图`;
  coverBox.innerHTML = coverSrc
    ? `<img src="${coverSrc}" alt="${escapeHtml(activeNote.title)}" /><span class="studio-cover-tag">${escapeHtml(mediaHint)}</span>`
    : `<div class="cover-placeholder">暂无图片素材</div><span class="studio-cover-tag">${escapeHtml(mediaHint)}</span>`;

  $("studioSourceBadges").innerHTML = `
    <span class="chip" style="background:${escapeHtml(activeNote.category_color)}22;color:${escapeHtml(activeNote.category_color)}">${escapeHtml(activeNote.category)}</span>
    <span class="chip">${activeNote.note_type === "video" ? "视频笔记" : "图文笔记"}</span>
    ${activeNote.source_mode === "single_url" ? `<span class="chip chip-blue">单篇导入</span>` : ""}
    ${activeNote.source_mode === "manual" ? `<span class="chip chip-purple">手动补材</span>` : ""}
  `;
  $("studioSourceTitle").textContent = activeNote.title || "无标题笔记";
  $("studioSourceSub").textContent = `${activeNote.account_name || "未知账号"} · ${activeNote.publish_time || activeNote.captured_at || ""}`;
  $("studioSourceStats").innerHTML = `
    <span>赞 ${escapeHtml(activeNote.liked_count)}</span>
    <span>藏 ${escapeHtml(activeNote.collected_count)}</span>
    <span>评 ${escapeHtml(activeNote.comment_count)}</span>
  `;
  $("studioSourceDesc").textContent = activeNote.desc || "（无正文文字）";
  $("btnStudioStarNote").textContent = activeNote.is_starred ? "★ 已收藏" : "☆ 收藏";
  $("btnStudioOpenUrl").style.display = activeNote.note_url ? "inline-flex" : "none";

  const transcriptEl = $("studioTranscriptInput");
  if (transcriptEl && transcriptEl.dataset.boundNoteId !== activeNote.note_id) {
    transcriptEl.value = activeNote.manual_transcript || "";
    transcriptEl.dataset.boundNoteId = activeNote.note_id;
  }

  setStudioTab(state.studio.tab);
  renderStudioDeconstruction();
  renderStudioRewrites();
}

function renderStudioDeconstruction() {
  const box = $("studioDeconstructResult");
  const ws = state.studio.workspace || {};
  const dec = ws.deconstruction;
  const runBtn = $("btnRunDeconstruct");

  if (runBtn && !state.studio.busy) {
    runBtn.textContent = dec ? "✦ 重新拆解" : "✦ 开始 AI 拆解";
  }

  if (state.studio.busy && state.studio.tab === "deconstruct") {
    box.innerHTML = `
      <div class="glass-card ai-loading-card">
        <div class="ai-spinner"></div>
        <div class="ai-card-title">AI 正在深度拆解这篇爆款…</div>
        <div class="empty-sub">正在阅读正文、分析画面与结构钩子，请稍候约 10～25 秒</div>
      </div>`;
    return;
  }

  if (!dec) {
    box.innerHTML = `
      <div class="glass-card empty-state" style="padding:40px 22px;">
        <div class="empty-icon">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 3l2.2 5.3L19.5 10.5l-5.3 2.2L12 18l-2.2-5.3-5.3-2.2 5.3-2.2L12 3z"></path></svg>
        </div>
        <div class="empty-title">这篇笔记还没有拆解报告</div>
        <div class="empty-sub">点击上方「开始 AI 拆解」，会自动分析封面标题钩子、逐页/分段结构、为什么流量好，并给出 3 个不撞车的原创切入角度。</div>
      </div>`;
    return;
  }

  const materialsHtml = (dec.materials_used || [])
    .map((m) => `<span class="chip chip-purple">${escapeHtml(m)}</span>`)
    .join("");
  // 过滤历史旧版本落盘的纯文字/未配置密钥类常规说明，只保留真正受限或异常提醒
  const redundantNoticeKeywords = ["纯文字模式", "未配置 ChatGPT 密钥", "尚未配置 ChatGPT 密钥", "视觉偏好设为 DeepSeek"];
  const visibleNotices = (dec.notices || []).filter(
    (t) => t && !redundantNoticeKeywords.some((kw) => String(t).includes(kw))
  );
  const noticesHtml = visibleNotices.length
    ? `<div class="ai-notice-box">${visibleNotices.map((t) => escapeHtml(t)).join("<br/>")}</div>`
    : "";

  const stepsHtml = (dec.structure_steps || [])
    .map((s, idx) => {
      const stage = typeof s === "object" ? `${s.timing_or_page || `阶段 ${idx + 1}`}${s.step ? " · " + s.step : ""}` : `第 ${idx + 1} 步`;
      const body = typeof s === "object" ? s.what_it_does || "" : String(s);
      const tech = typeof s === "object" && s.technique ? `<span class="chip chip-blue">技巧：${escapeHtml(s.technique)}</span>` : "";
      return `
        <div class="ai-step-item">
          <div class="ai-step-num">${idx + 1}</div>
          <div>
            <div class="ai-step-head">
              <span class="ai-step-stage">${escapeHtml(stage)}</span>
              ${tech}
            </div>
            <div class="ai-step-body">${escapeHtml(body)}</div>
          </div>
        </div>`;
    })
    .join("");

  const whyHtml = (dec.why_it_works || [])
    .map((w) => `<li>${escapeHtml(w)}</li>`)
    .join("");

  const angles = dec.angles || ws.angles || [];
  const anglesHtml = angles
    .map((a, idx) => {
      const title = typeof a === "object" ? a.title || `原创角度 ${idx + 1}` : String(a);
      const pos = typeof a === "object" ? a.positioning || "" : "";
      const diff = typeof a === "object" ? a.differentiation || "" : "";
      const fit = typeof a === "object" ? a.suitable_for || "" : "";
      return `
        <div class="ai-angle-card">
          <div class="ai-angle-title">${idx + 1}. ${escapeHtml(title)}</div>
          <div class="ai-angle-desc">
            ${pos ? `<div>${escapeHtml(pos)}</div>` : ""}
            ${diff ? `<div style="margin-top:4px;color:#5b45d8;">差异化：${escapeHtml(diff)}</div>` : ""}
            ${fit ? `<div style="margin-top:4px;color:var(--text-tertiary);">适用素材：${escapeHtml(fit)}</div>` : ""}
          </div>
          <button type="button" class="btn btn-ai-soft btn-xs" data-pick-angle="${idx}">按此角度生成仿写 →</button>
        </div>`;
    })
    .join("");

  box.innerHTML = `
    <div class="glass-card ai-card">
      <div class="ai-card-head">
        <div>
          <div class="ai-card-title">拆解概览与核对依据</div>
          <div class="studio-source-sub">由 ${escapeHtml(dec.provider_label || "AI")}（${escapeHtml(dec.model || "")}）生成于 ${escapeHtml(dec.created_at || "")}</div>
        </div>
        <div class="head-btn-row">
          <button type="button" class="btn btn-glass btn-xs" id="btnCopyDecMd">复制 Markdown</button>
          <button type="button" class="btn btn-soft btn-xs" id="btnExportDecMd">导出 .md</button>
        </div>
      </div>

      <div class="ai-materials-strip">
        <strong>实际读取材料：</strong>
        ${materialsHtml}
      </div>
      ${noticesHtml}

      <div class="ai-two-col" style="margin-top:12px;">
        <div class="ai-callout">
          <div class="ai-callout-label">一句话看懂核心价值</div>
          <div class="ai-callout-text">${escapeHtml(dec.one_liner || "—")}</div>
        </div>
        <div class="ai-callout">
          <div class="ai-callout-label">精准目标受众</div>
          <div class="ai-callout-text">${escapeHtml(dec.target_audience || "—")}</div>
        </div>
      </div>

      <div class="ai-callout" style="margin-top:12px;">
        <div class="ai-callout-label">封面与标题钩子分析</div>
        <div class="ai-callout-text">${escapeHtml(dec.hook_analysis || "—")}</div>
      </div>

      ${dec.reusable_formula ? `<div class="ai-formula-banner" style="margin-top:12px;">✦ 可套用内容公式：${escapeHtml(dec.reusable_formula)}</div>` : ""}
    </div>

    ${
      stepsHtml
        ? `<div class="glass-card ai-card">
            <div class="ai-card-head"><div class="ai-card-title">逐页 / 分段内容节奏拆解</div></div>
            <div class="ai-steps-list">${stepsHtml}</div>
          </div>`
        : ""
    }

    ${
      whyHtml
        ? `<div class="glass-card ai-card">
            <div class="ai-card-head"><div class="ai-card-title">为什么流量好（可核对亮点）</div></div>
            <ul class="ai-bullet-list">${whyHtml}</ul>
          </div>`
        : ""
    }

    ${
      anglesHtml
        ? `<div class="glass-card ai-card">
            <div class="ai-card-head">
              <div>
                <div class="ai-card-title">推荐的原创切入角度（不撞车）</div>
                <div class="studio-source-sub">挑一个顺手的方向，一键带入仿写工作台生成逐页/分段方案</div>
              </div>
            </div>
            <div class="ai-angles-grid">${anglesHtml}</div>
          </div>`
        : ""
    }
  `;

  $("btnCopyDecMd")?.addEventListener("click", () => copyText(dec.markdown || "", "拆解报告已复制"));
  $("btnExportDecMd")?.addEventListener("click", async () => {
    const note = getStudioNote();
    const res = await pyApi("export_ai_markdown", note?.title || "爆款拆解", dec.markdown || "", "爆款拆解", true);
    if (res) showToast(res.message, res.ok ? "success" : "warn");
  });

  box.querySelectorAll("[data-pick-angle]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const a = angles[Number(btn.dataset.pickAngle)];
      if (!a) return;
      const title = typeof a === "object" ? a.title || "" : String(a);
      const desc = typeof a === "object" ? `${a.positioning || ""} ${a.differentiation ? "（差异化：" + a.differentiation + "）" : ""}`.trim() : "";
      $("rewriteAngleTitle").value = title;
      $("rewriteAngleTitle").dataset.angleDesc = desc;
      setStudioTab("rewrite");
      showToast("已带入切入角度，可直接补充素材或点生成", "info");
    });
  });
}

function renderStudioRewrites() {
  const histBar = $("studioRewriteHistoryBar");
  const box = $("studioRewriteResult");
  const ws = state.studio.workspace || {};
  const rewrites = ws.rewrites || [];

  if (state.studio.busy && state.studio.tab === "rewrite") {
    histBar.style.display = "none";
    box.innerHTML = `
      <div class="glass-card ai-loading-card">
        <div class="ai-spinner"></div>
        <div class="ai-card-title">AI 正在搭建你的原创仿写框架…</div>
        <div class="empty-sub">正在生成备选标题、封面构图、逐页/分段大纲与素材实测清单，请稍候…</div>
      </div>`;
    return;
  }

  if (!rewrites.length) {
    histBar.style.display = "none";
    box.innerHTML = `
      <div class="glass-card empty-state" style="padding:36px 22px;">
        <div class="empty-title">还没有生成原创仿写方案</div>
        <div class="empty-sub">可以先去「① 爆款思路拆解」点选一个原创角度，也可以直接在上方写下你的思路，点击「生成原创仿写框架」。</div>
      </div>`;
    return;
  }

  const idx = Math.max(0, Math.min(state.studio.activeRewriteIdx, rewrites.length - 1));
  state.studio.activeRewriteIdx = idx;
  const rw = rewrites[idx];

  if (rewrites.length > 1) {
    histBar.style.display = "flex";
    histBar.innerHTML =
      `<span class="studio-mini-label">历史方案：</span>` +
      rewrites
        .map(
          (item, i) =>
            `<button type="button" class="quick-chip ${i === idx ? "active" : ""}" data-rw-idx="${i}">方案 ${rewrites.length - i} · ${escapeHtml((item.angle_title || "仿写").slice(0, 14))}</button>`
        )
        .join("");
    histBar.querySelectorAll("[data-rw-idx]").forEach((b) => {
      b.addEventListener("click", () => {
        state.studio.activeRewriteIdx = Number(b.dataset.rwIdx);
        renderStudioRewrites();
      });
    });
  } else {
    histBar.style.display = "none";
  }

  const titlesHtml = (rw.titles || [])
    .map(
      (t, i) => `
      <div class="rewrite-title-item" data-copy-title="${escapeHtml(t)}" title="点击复制标题">
        <span>${i + 1}. ${escapeHtml(t)}</span>
        <span class="chip">点击复制</span>
      </div>`
    )
    .join("");

  const outlineHtml = (rw.outline || [])
    .map((sec, i) => {
      const head = typeof sec === "object" ? sec.section || `第 ${i + 1} 部分` : `第 ${i + 1} 部分`;
      const vis = typeof sec === "object" ? sec.visual || "" : "";
      const copy = typeof sec === "object" ? sec.copy_or_script || "" : String(sec);
      const tip = typeof sec === "object" ? sec.tip || "" : "";
      return `
        <div class="ai-step-item">
          <div class="ai-step-num">${i + 1}</div>
          <div>
            <div class="ai-step-head"><span class="ai-step-stage">${escapeHtml(head)}</span></div>
            ${vis ? `<div class="ai-step-body"><strong>画面/出图：</strong>${escapeHtml(vis)}</div>` : ""}
            ${copy ? `<div class="ai-step-body" style="margin-top:3px;"><strong>文案/口播：</strong>${escapeHtml(copy)}</div>` : ""}
            ${tip ? `<div class="ai-step-body" style="margin-top:3px;color:#5b45d8;"><strong>提醒：</strong>${escapeHtml(tip)}</div>` : ""}
          </div>
        </div>`;
    })
    .join("");

  const tagsText = (rw.hashtags || []).map((t) => `#${String(t).replace(/^#/, "")}`).join(" ");
  const checklistHtml = (rw.asset_checklist || [])
    .map(
      (item) => `
      <label class="checklist-item">
        <input type="checkbox" />
        <span>${escapeHtml(item)}</span>
      </label>`
    )
    .join("");

  const origHtml = (rw.originality_check || []).map((o) => `<li>${escapeHtml(o)}</li>`).join("");

  box.innerHTML = `
    <div class="glass-card ai-card">
      <div class="ai-card-head">
        <div>
          <div class="ai-card-title">${escapeHtml(rw.angle_title || "原创仿写方案")}</div>
          <div class="studio-source-sub">由 ${escapeHtml(rw.provider_label || "AI")}（${escapeHtml(rw.model || "")}）生成于 ${escapeHtml(rw.created_at || "")}</div>
        </div>
        <div class="head-btn-row">
          <button type="button" class="btn btn-glass btn-xs" id="btnCopyRwMd">复制全套 Markdown</button>
          <button type="button" class="btn btn-soft btn-xs" id="btnExportRwMd">导出 .md</button>
        </div>
      </div>

      ${titlesHtml ? `<div class="ai-callout-label" style="margin-bottom:6px;">备选爆款标题（点任意一条即可复制）</div><div class="ai-steps-list">${titlesHtml}</div>` : ""}

      ${
        rw.cover_idea
          ? `<div class="ai-callout" style="margin-top:12px;">
              <div class="ai-callout-label">封面画面与大字建议</div>
              <div class="ai-callout-text">${escapeHtml(rw.cover_idea)}</div>
            </div>`
          : ""
      }
    </div>

    ${
      outlineHtml
        ? `<div class="glass-card ai-card">
            <div class="ai-card-head"><div class="ai-card-title">逐页 / 分段制作大纲</div></div>
            <div class="ai-steps-list">${outlineHtml}</div>
          </div>`
        : ""
    }

    ${
      rw.full_copy
        ? `<div class="glass-card ai-card">
            <div class="ai-card-head">
              <div class="ai-card-title">可直接修改发布的小红书正文</div>
              <button type="button" class="btn btn-soft btn-xs" id="btnCopyFullCopy">复制正文 + 标签</button>
            </div>
            <div class="rewrite-copy-box">${escapeHtml(rw.full_copy)}${tagsText ? `\n\n${escapeHtml(tagsText)}` : ""}</div>
          </div>`
        : ""
    }

    ${
      checklistHtml || origHtml
        ? `<div class="ai-two-col">
            ${
              checklistHtml
                ? `<div class="glass-card ai-card">
                    <div class="ai-card-head"><div class="ai-card-title">待准备素材 / 实测清单</div></div>
                    <div>${checklistHtml}</div>
                  </div>`
                : ""
            }
            ${
              origHtml
                ? `<div class="glass-card ai-card">
                    <div class="ai-card-head"><div class="ai-card-title">原创度自查要点</div></div>
                    <ul class="ai-bullet-list">${origHtml}</ul>
                  </div>`
                : ""
            }
          </div>`
        : ""
    }
  `;

  box.querySelectorAll("[data-copy-title]").forEach((el) => {
    el.addEventListener("click", () => copyText(el.dataset.copyTitle, "标题已复制"));
  });
  $("btnCopyFullCopy")?.addEventListener("click", () => {
    const body = `${rw.full_copy || ""}${tagsText ? "\n\n" + tagsText : ""}`;
    copyText(body, "正文与话题标签已复制");
  });
  $("btnCopyRwMd")?.addEventListener("click", () => copyText(rw.markdown || "", "全套仿写方案已复制"));
  $("btnExportRwMd")?.addEventListener("click", async () => {
    const res = await pyApi("export_ai_markdown", rw.angle_title || "原创仿写方案", rw.markdown || "", "原创仿写", true);
    if (res) showToast(res.message, res.ok ? "success" : "warn");
  });
}

/**
 * 浏览器原生离屏截取本地 MP4 关键画面（无需 ffmpeg），用于给 ChatGPT 做视频分镜拆解。
 */
async function extractVideoKeyframes(videoUrl, count = 6, onStep = null) {
  return new Promise((resolve) => {
    const video = document.createElement("video");
    video.muted = true;
    video.playsInline = true;
    video.preload = "auto";
    video.crossOrigin = "anonymous";
    let finished = false;

    const cleanup = (frames) => {
      if (finished) return;
      finished = true;
      clearTimeout(guardTimer);
      try {
        video.pause();
        video.removeAttribute("src");
        video.load();
      } catch (_) {}
      resolve(frames);
    };

    const guardTimer = setTimeout(() => cleanup([]), 18000);

    video.onerror = () => cleanup([]);
    video.onloadedmetadata = async () => {
      const dur = Number(video.duration) || 0;
      if (!dur || !isFinite(dur) || dur <= 0.2) {
        cleanup([]);
        return;
      }
      const vw = video.videoWidth || 720;
      const vh = video.videoHeight || 1280;
      const scale = Math.min(1, 720 / Math.max(vw, vh));
      const cw = Math.max(120, Math.round(vw * scale));
      const ch = Math.max(120, Math.round(vh * scale));
      const canvas = document.createElement("canvas");
      canvas.width = cw;
      canvas.height = ch;
      const ctx = canvas.getContext("2d");

      const frames = [];
      const ratios = count <= 1 ? [0.1] : Array.from({ length: count }, (_, i) => 0.06 + (0.86 * i) / (count - 1));

      for (let i = 0; i < ratios.length; i++) {
        const targetTime = Math.min(dur - 0.1, Math.max(0.05, dur * ratios[i]));
        if (onStep) onStep(i + 1, ratios.length);
        const ok = await new Promise((r) => {
          const t = setTimeout(() => r(false), 3000);
          video.onseeked = () => {
            clearTimeout(t);
            r(true);
          };
          try {
            video.currentTime = targetTime;
          } catch (_) {
            clearTimeout(t);
            r(false);
          }
        });
        if (ok && ctx) {
          try {
            ctx.drawImage(video, 0, 0, cw, ch);
            const dataUrl = canvas.toDataURL("image/jpeg", 0.78);
            if (dataUrl && dataUrl.startsWith("data:image/")) {
              frames.push(dataUrl);
            }
          } catch (_) {}
        }
      }
      cleanup(frames);
    };

    video.src = videoUrl;
  });
}

/* ==================== 导入单篇爆款 / 手动补材弹窗 ==================== */
function openImportNoteModal(mode = "url") {
  state.importModal.mode = mode === "manual" ? "manual" : "url";
  state.importModal.manualImages = [];
  $("inputSingleNoteUrl").value = "";
  $("manualNoteTitle").value = "";
  $("manualNoteAuthor").value = "";
  $("manualNoteUrl").value = "";
  $("manualNoteDesc").value = "";
  $("manualNoteTranscript").value = "";
  $("manualNoteImages").value = "";
  $("manualImagesHint").textContent = "未选择图片";
  setImportModalMode(state.importModal.mode);
  $("importNoteModalBackdrop").classList.add("open");
  requestAnimationFrame(() => {
    const activeBtn = $("importModeSegmented")?.querySelector(".seg-btn.active");
    moveSegmentedThumb($("importModeSegmented"), $("importModeThumb"), activeBtn);
  });
}

function closeImportNoteModal() {
  $("importNoteModalBackdrop").classList.remove("open");
}

function setImportModalMode(mode) {
  state.importModal.mode = mode === "manual" ? "manual" : "url";
  const seg = $("importModeSegmented");
  const thumb = $("importModeThumb");
  if (seg && thumb) {
    seg.querySelectorAll(".seg-btn").forEach((b) => {
      const active = b.dataset.importMode === state.importModal.mode;
      b.classList.toggle("active", active);
      if (active) moveSegmentedThumb(seg, thumb, b);
    });
  }
  $("panelImportUrl").classList.toggle("hidden", state.importModal.mode !== "url");
  $("panelImportManual").classList.toggle("hidden", state.importModal.mode !== "manual");
  $("btnConfirmImportNote").textContent =
    state.importModal.mode === "url" ? "抓取并进入 AI 拆解" : "导入素材并进入 AI 拆解";
}

/* ==================== 对标账号 AI 思路复盘弹窗 ==================== */
async function openAccountReviewModal(accountId) {
  const acc = (state.config?.accounts || []).find((a) => a.id === accountId);
  if (!acc) return;
  state.accountReviewModal.accountId = acc.id;
  $("accountReviewTitle").textContent = `对标账号思路复盘 · ${acc.name}`;
  $("accountReviewSub").textContent = acc.notes || "汇总该账号已抓取笔记，提炼内容定位、主题板块与高赞套路";
  $("accountReviewModalBackdrop").classList.add("open");
  renderAccountReviewBody();
}

function closeAccountReviewModal() {
  $("accountReviewModalBackdrop").classList.remove("open");
}

function renderAccountReviewBody() {
  const box = $("accountReviewBody");
  const accId = state.accountReviewModal.accountId;
  const review = (state.accountReviews || {})[accId];
  const runBtn = $("btnRunAccountReview");

  if (runBtn && !state.accountReviewModal.busy) {
    runBtn.textContent = review ? "✦ 重新复盘" : "✦ 生成复盘";
  }

  if (state.accountReviewModal.busy) {
    box.innerHTML = `
      <div class="ai-loading-card">
        <div class="ai-spinner"></div>
        <div class="ai-card-title">正在分析该对标账号的整体内容策略…</div>
        <div class="empty-sub">正在汇总历史高赞与近期笔记，提炼选题分布与起号规律，请稍候…</div>
      </div>`;
    return;
  }

  if (!review) {
    box.innerHTML = `
      <div class="empty-state" style="padding:36px 20px;">
        <div class="empty-title">还没有为这个对标账号做过整体复盘</div>
        <div class="empty-sub">点击右上角「✦ 生成复盘」，AI 会把已抓到的该博主笔记综合梳理，告诉你他靠什么起号、哪类最爆、怎么差异化切入。</div>
      </div>`;
    return;
  }

  const pillarsHtml = (review.content_pillars || [])
    .map((p) => {
      if (typeof p === "object") {
        return `<li><strong>${escapeHtml(p.name || "板块")}：</strong>${escapeHtml(p.detail || "")}</li>`;
      }
      return `<li>${escapeHtml(p)}</li>`;
    })
    .join("");

  const patternsHtml = (review.top_patterns || []).map((x) => `<li>${escapeHtml(x)}</li>`).join("");
  const planHtml = (review.actionable_plan || []).map((x) => `<li>${escapeHtml(x)}</li>`).join("");

  box.innerHTML = `
    <div class="ai-materials-strip">
      <strong>样本范围：</strong>
      <span class="chip chip-purple">已分析 ${Number(review.sample_count) || 0} 篇笔记</span>
      <span class="chip">${escapeHtml(review.provider_label || "AI")} (${escapeHtml(review.model || "")})</span>
      <span class="studio-source-sub" style="margin-left:auto;">${escapeHtml(review.created_at || "")}</span>
    </div>

    <div class="ai-callout">
      <div class="ai-callout-label">账号整体定位与人设</div>
      <div class="ai-callout-text">${escapeHtml(review.positioning || "—")}</div>
    </div>

    ${
      pillarsHtml
        ? `<div class="ai-callout"><div class="ai-callout-label">主要内容板块</div><ul class="ai-bullet-list">${pillarsHtml}</ul></div>`
        : ""
    }

    ${
      patternsHtml
        ? `<div class="ai-callout"><div class="ai-callout-label">高流量笔记的共同套路</div><ul class="ai-bullet-list">${patternsHtml}</ul></div>`
        : ""
    }

    ${
      review.hook_style
        ? `<div class="ai-callout"><div class="ai-callout-label">标题与封面风格总结</div><div class="ai-callout-text">${escapeHtml(review.hook_style)}</div></div>`
        : ""
    }

    ${
      planHtml
        ? `<div class="ai-formula-banner"><div style="margin-bottom:8px;">✦ 给你的模仿与超越切入建议</div><ul class="ai-bullet-list">${planHtml}</ul></div>`
        : ""
    }
  `;
}

function collectAiSettingsPayload() {
  return {
    deepseek: {
      api_key: $("optDeepseekKey").value.trim(),
      base_url: $("optDeepseekUrl").value.trim() || "https://api.deepseek.com/v1",
      model: $("optDeepseekModel").value.trim() || "deepseek-chat",
      supports_vision: Boolean($("optDeepseekVision")?.checked),
    },
    openai: {
      api_key: $("optOpenaiKey").value.trim(),
      base_url: $("optOpenaiUrl").value.trim() || "https://api.openai.com/v1",
      model: $("optOpenaiModel").value.trim() || "gpt-6.3",
      supports_vision: $("optOpenaiVision") ? Boolean($("optOpenaiVision").checked) : true,
    },
    text_provider: $("optAiTextProvider").value,
    vision_provider: $("optAiVisionProvider").value,
    enable_video_asr: $("optAiVideoAsr").checked,
    asr_model: state.config?.ai?.asr_model || "whisper-1",
    creator_persona: $("optCreatorPersona").value.trim(),
    timeout_sec: state.config?.ai?.timeout_sec || 90,
  };
}

function bindStudioAndAiEvents() {
  // 精选排序与快捷筛选
  $("gallerySortSelect")?.addEventListener("change", (e) => {
    state.gallery.sortBy = e.target.value;
    renderGallery();
  });

  $("galleryQuickFilters")?.querySelectorAll(".quick-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("galleryQuickFilters").querySelectorAll(".quick-chip").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.gallery.quickFilter = btn.dataset.qfilter || "all";
      renderGallery();
    });
  });

  // 详情灯箱里的「AI 拆解」与「收藏」
  $("btnDetailGoStudio")?.addEventListener("click", () => {
    if (state.modal.note?.note_id) openNoteInStudio(state.modal.note.note_id);
  });

  $("btnDetailStar")?.addEventListener("click", async () => {
    const note = state.modal.note;
    if (!note) return;
    const nextStar = !note.is_starred;
    const res = await pyApi("toggle_note_star", note.note_id, nextStar);
    if (res && res.ok) {
      note.is_starred = nextStar;
      renderNoteDetailMeta(note);
      if (state.view === "gallery") renderGallery();
      showToast(nextStar ? "已加入收藏" : "已取消收藏", "info");
    }
  });

  // 总览卡快捷动作：贴单篇爆款 & 账号复盘
  $("btnHeroImportNote")?.addEventListener("click", () => openImportNoteModal("url"));
  $("btnGalleryImportNote")?.addEventListener("click", () => openImportNoteModal("url"));
  $("btnStudioImportNote")?.addEventListener("click", () => openImportNoteModal("url"));
  $("btnStudioEmptyImport")?.addEventListener("click", () => openImportNoteModal("url"));
  $("btnStudioEmptyGallery")?.addEventListener("click", () => switchView("gallery"));
  $("btnStudioOpenExports")?.addEventListener("click", () => pyApi("open_ai_exports_dir"));
  $("btnStudioGoAiSettings")?.addEventListener("click", () => switchView("settings"));

  $("btnHeroReviewAccount")?.addEventListener("click", () => {
    const acc = getActiveAccountObj() || state.config?.accounts?.[0];
    if (acc) openAccountReviewModal(acc.id);
  });

  // AI 工作台左侧控制
  $("studioNoteSelect")?.addEventListener("change", async (e) => {
    if (e.target.value) await loadStudioWorkspace(e.target.value);
  });

  $("studioSourceCover")?.addEventListener("click", () => {
    const note = getStudioNote();
    if (note) openNoteDetail(note.note_id);
  });
  $("btnStudioPreviewNote")?.addEventListener("click", () => {
    const note = getStudioNote();
    if (note) openNoteDetail(note.note_id);
  });
  $("btnStudioOpenUrl")?.addEventListener("click", () => {
    const note = getStudioNote();
    if (note?.note_url) pyApi("open_external_url", note.note_url);
  });
  $("btnStudioStarNote")?.addEventListener("click", async () => {
    const note = getStudioNote();
    if (!note) return;
    const nextStar = !note.is_starred;
    const res = await pyApi("toggle_note_star", note.note_id, nextStar);
    if (res && res.ok) {
      note.is_starred = nextStar;
      renderStudioView();
      showToast(nextStar ? "已收藏" : "已取消收藏", "info");
    }
  });
  $("btnStudioSaveTranscript")?.addEventListener("click", async () => {
    const note = getStudioNote();
    if (!note) return;
    const text = $("studioTranscriptInput").value;
    const res = await pyApi("update_note_transcript", note.note_id, text);
    if (res && res.ok) {
      note.manual_transcript = text.trim();
      showToast("口播/补充文字稿已保存", "success");
    }
  });

  // 工作台顶部 Tab 切换与服务商下拉联动
  $("studioTabSegmented")?.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setStudioTab(btn.dataset.studioTab));
  });
  $("studioDeconstructProvider")?.addEventListener("change", syncStudioProviderLabels);
  $("rewriteProviderSelect")?.addEventListener("change", syncStudioProviderLabels);

  // 执行单篇 AI 拆解
  $("btnRunDeconstruct")?.addEventListener("click", async () => {
    const note = getStudioNote();
    if (!note || state.studio.busy) return;
    const provider = $("studioDeconstructProvider").value || "auto";
    const modelOverride = ($("studioDeconstructModel")?.value || "").trim();
    const extraContext = $("studioExtraContext").value.trim();
    const manualTranscript = $("studioTranscriptInput").value.trim();

    state.studio.busy = true;
    $("btnRunDeconstruct").disabled = true;
    const hintEl = $("studioDeconstructHint");
    renderStudioDeconstruction();

    try {
      let videoFrames = [];
      const aiCfg = state.config?.ai || {};
      const effProvider = resolveEffectiveProvider(aiCfg, provider, true);
      const wantVision =
        effProvider === "openai"
          ? aiCfg.openai?.supports_vision !== false
          : Boolean(aiCfg.deepseek?.supports_vision);
      if (note.note_type === "video" && note.local_video && wantVision) {
        hintEl.textContent = "正在从本地视频抽取关键画面（0/6）…";
        videoFrames = await extractVideoKeyframes(mediaUrl(note.local_video), 6, (cur, tot) => {
          hintEl.textContent = `正在从本地视频抽取关键画面（${cur}/${tot}）…`;
        });
      }

      hintEl.textContent = "正在调用大模型进行深度拆解，请稍候…";
      const res = await pyApi("deconstruct_note", {
        note_id: note.note_id,
        provider,
        model: modelOverride,
        extra_context: extraContext,
        manual_transcript: manualTranscript,
        video_frames: videoFrames,
      });

      if (res && res.ok) {
        state.studio.workspace = res.workspace || {};
        if (res.ai_note_summary) state.aiNoteSummary = res.ai_note_summary;
        if (res.note) {
          const idx = (state.notes || []).findIndex((x) => x.note_id === res.note.note_id);
          if (idx >= 0) state.notes[idx] = res.note;
          $("studioTranscriptInput").value = res.note.manual_transcript || "";
        }
        updateNavAiBadge();
        hintEl.textContent = res.message || "拆解完成";
        showToast(res.message || "已完成 AI 拆解", "success");
      } else {
        hintEl.textContent = res?.message || "拆解未完成";
        showToast(res?.message || "拆解失败，请检查模型配置", "warn");
      }
    } finally {
      state.studio.busy = false;
      $("btnRunDeconstruct").disabled = false;
      renderStudioDeconstruction();
    }
  });

  // 执行原创仿写生成
  $("btnRunRewrite")?.addEventListener("click", async () => {
    const note = getStudioNote();
    if (!note || state.studio.busy) return;
    state.studio.busy = true;
    $("btnRunRewrite").disabled = true;
    const hintEl = $("studioRewriteHint");
    hintEl.textContent = "正在生成原创仿写框架与备选标题，请稍候…";
    renderStudioRewrites();

    try {
      const res = await pyApi("generate_rewrite", {
        note_id: note.note_id,
        angle_title: $("rewriteAngleTitle").value.trim(),
        angle_desc: $("rewriteAngleTitle").dataset.angleDesc || "",
        user_idea: $("rewriteUserIdea").value.trim(),
        output_format: $("rewriteFormatSelect").value || "auto",
        provider: $("rewriteProviderSelect").value || "auto",
        model: ($("rewriteModelInput")?.value || "").trim(),
      });
      if (res && res.ok) {
        state.studio.workspace = res.workspace || {};
        state.studio.activeRewriteIdx = 0;
        if (res.ai_note_summary) state.aiNoteSummary = res.ai_note_summary;
        hintEl.textContent = res.message || "原创仿写框架已生成";
        showToast(res.message || "原创仿写框架已生成", "success");
      } else {
        hintEl.textContent = res?.message || "生成失败";
        showToast(res?.message || "生成失败，请检查模型配置", "warn");
      }
    } finally {
      state.studio.busy = false;
      $("btnRunRewrite").disabled = false;
      renderStudioRewrites();
    }
  });

  // 单篇链接 / 手动补材弹窗交互
  $("importModeSegmented")?.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setImportModalMode(btn.dataset.importMode));
  });
  $("btnCloseImportModal")?.addEventListener("click", closeImportNoteModal);
  $("btnCancelImportModal")?.addEventListener("click", closeImportNoteModal);
  $("importNoteModalBackdrop")?.addEventListener("click", (e) => {
    if (e.target === $("importNoteModalBackdrop")) closeImportNoteModal();
  });

  $("manualNoteImages")?.addEventListener("change", async (e) => {
    const files = Array.from(e.target.files || []).slice(0, 8);
    const urls = [];
    for (const f of files) {
      const dataUrl = await new Promise((resolve) => {
        const reader = new FileReader();
        reader.onload = () => resolve(typeof reader.result === "string" ? reader.result : "");
        reader.onerror = () => resolve("");
        reader.readAsDataURL(f);
      });
      if (dataUrl) urls.push(dataUrl);
    }
    state.importModal.manualImages = urls;
    $("manualImagesHint").textContent = urls.length ? `已选 ${urls.length} 张图片` : "未选择图片";
  });

  $("btnConfirmImportNote")?.addEventListener("click", async () => {
    if (state.importModal.busy) return;
    const btn = $("btnConfirmImportNote");
    state.importModal.busy = true;
    btn.disabled = true;
    const origText = btn.textContent;
    btn.textContent = state.importModal.mode === "url" ? "正在抓取笔记…" : "正在保存素材…";

    try {
      let res = null;
      if (state.importModal.mode === "url") {
        const rawUrl = $("inputSingleNoteUrl").value.trim();
        if (!rawUrl) {
          showToast("请先粘贴一条小红书笔记链接", "warn");
          return;
        }
        res = await pyApi("import_single_note_url", rawUrl);
      } else {
        res = await pyApi("create_manual_note", {
          title: $("manualNoteTitle").value.trim(),
          author_name: $("manualNoteAuthor").value.trim() || "手动素材",
          note_type: $("manualNoteType").value,
          note_url: $("manualNoteUrl").value.trim(),
          desc: $("manualNoteDesc").value.trim(),
          manual_transcript: $("manualNoteTranscript").value.trim(),
          images_data_urls: state.importModal.manualImages || [],
        });
      }

      if (res && res.ok && res.note) {
        closeImportNoteModal();
        // 切回全部对象视角确保单篇/手动素材可见，并直达 AI 拆解工作台
        if (state.activeAccountId !== "ALL" && res.note.account_id !== state.activeAccountId) {
          await pyApi("set_active_account", "ALL");
        }
        await loadBootstrap();
        showToast(res.message || "导入成功", "success");
        await openNoteInStudio(res.note.note_id, "deconstruct");
      } else if (res) {
        showToast(res.message || "导入失败", "warn");
      }
    } finally {
      state.importModal.busy = false;
      btn.disabled = false;
      btn.textContent = origText;
    }
  });

  // 对标账号 AI 复盘弹窗事件
  $("btnCloseAccountReview")?.addEventListener("click", closeAccountReviewModal);
  $("btnDoneAccountReview")?.addEventListener("click", closeAccountReviewModal);
  $("accountReviewModalBackdrop")?.addEventListener("click", (e) => {
    if (e.target === $("accountReviewModalBackdrop")) closeAccountReviewModal();
  });

  $("btnRunAccountReview")?.addEventListener("click", async () => {
    const accId = state.accountReviewModal.accountId;
    if (!accId || state.accountReviewModal.busy) return;
    state.accountReviewModal.busy = true;
    $("btnRunAccountReview").disabled = true;
    renderAccountReviewBody();
    try {
      const provider = $("accountReviewProvider").value || "auto";
      const res = await pyApi("review_account", accId, provider);
      if (res && res.ok) {
        state.accountReviews = res.account_reviews || { ...state.accountReviews, [accId]: res.review };
        showToast(res.message || "账号思路复盘完成", "success");
        if (state.view === "targets") renderTargetsView();
      } else {
        showToast(res?.message || "账号复盘失败", "warn");
      }
    } finally {
      state.accountReviewModal.busy = false;
      $("btnRunAccountReview").disabled = false;
      renderAccountReviewBody();
    }
  });

  $("btnCopyAccountReview")?.addEventListener("click", () => {
    const review = (state.accountReviews || {})[state.accountReviewModal.accountId];
    copyText(review?.markdown || "", "账号复盘报告已复制");
  });

  $("btnExportAccountReview")?.addEventListener("click", async () => {
    const review = (state.accountReviews || {})[state.accountReviewModal.accountId];
    if (!review?.markdown) {
      showToast("请先生成账号复盘报告", "warn");
      return;
    }
    const res = await pyApi("export_ai_markdown", review.account_name || "对标账号", review.markdown, "账号复盘", true);
    if (res) showToast(res.message, res.ok ? "success" : "warn");
  });

  // AI 设置快捷模型选填与一键分工预设
  document.querySelectorAll("[data-fill-target]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = $(btn.dataset.fillTarget);
      if (target) {
        target.value = btn.dataset.fillVal || "";
        target.focus();
      }
    });
  });

  document.querySelectorAll("[data-ai-strategy]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const mode = btn.dataset.aiStrategy;
      if (mode === "openai_all") {
        $("optAiTextProvider").value = "openai";
        $("optAiVisionProvider").value = "openai";
      } else if (mode === "deepseek_all") {
        $("optAiTextProvider").value = "deepseek";
        $("optAiVisionProvider").value = "deepseek";
      } else {
        $("optAiTextProvider").value = "deepseek";
        $("optAiVisionProvider").value = "openai";
      }
      syncAiStrategyChips();
      showToast("已切换分工策略，点击下方「保存 AI 模型设置」生效", "info");
    });
  });

  $("optAiTextProvider")?.addEventListener("change", syncAiStrategyChips);
  $("optAiVisionProvider")?.addEventListener("change", syncAiStrategyChips);

  // AI 设置保存与一键测试连接
  $("btnSaveAiSettings")?.addEventListener("click", async () => {
    const aiPayload = collectAiSettingsPayload();
    const res = await pyApi("save_ai_settings", aiPayload);
    if (res && res.ok) {
      if (state.config) state.config.ai = res.ai;
      renderSettingsView();
      renderStudioModelStatus();
      showToast(res.message || "AI 模型设置已保存", "success");
    } else if (res) {
      showToast(res.message || "保存失败", "warn");
    }
  });

  const bindTestBtn = (btnId, providerKey) => {
    $(btnId)?.addEventListener("click", async () => {
      const btn = $(btnId);
      const orig = btn.textContent;
      btn.disabled = true;
      btn.textContent = "测试中…";
      try {
        const aiPayload = collectAiSettingsPayload();
        const res = await pyApi("test_ai_connection", providerKey, aiPayload[providerKey]);
        if (res) showToast(res.message, res.ok ? "success" : "warn");
      } finally {
        btn.disabled = false;
        btn.textContent = orig;
      }
    });
  };
  bindTestBtn("btnTestDeepseek", "deepseek");
  bindTestBtn("btnTestOpenai", "openai");
}

function initApp() {
  bindEvents();
  const firstNav = document.querySelector(".nav-item.active");
  if (firstNav) moveNavIndicator(firstNav);

  const boot = () => {
    loadBootstrap();
    setInterval(pollLive, 1200);
  };

  if (window.pywebview && window.pywebview.api) {
    boot();
  } else {
    window.addEventListener("pywebviewready", boot, { once: true });
  }
}

document.addEventListener("DOMContentLoaded", initApp);
