/* 小红书动态监控 — Apple 风格多对象自由切换、双模式定时与智能分类控制层 */

const state = {
  view: "overview",
  config: null,
  activeAccountId: "ALL",
  stats: null,
  notes: [],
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
  },
  modal: {
    note: null,
    imgIndex: 0,
  },
  animatedNumbers: {},
};

const PAGE_TITLES = {
  overview: ["总览面板", "实时追踪目标账号近 24 小时新笔记与原图"],
  gallery: ["笔记与图库", "按时间与智能类别双维度浏览，支持高清原图灯箱"],
  targets: ["监控对象与分类", "多对象自由管理、编辑切换与内容自适应智能分类"],
  settings: ["定时与设置", "独立小红书登录态、双模式巡检时间与飞书提醒预留"],
};

const SOURCE_LABELS = {
  rule: "自定义规则",
  smart_topic: "智能内容识别",
  hashtag: "话题自动归纳",
  fallback: "未归类",
};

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

  const [title, caption] = PAGE_TITLES[viewName] || ["小红书监控", ""];
  $("pageHeading").textContent = title;
  $("pageCaption").textContent = caption;

  if (viewName === "gallery") {
    requestAnimationFrame(() => {
      const activeSeg = $("timeSegmented").querySelector(".seg-btn.active");
      moveSegmentedThumb($("timeSegmented"), $("timeThumb"), activeSeg);
    });
    renderGallery();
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
  if (state.view === "gallery") renderGallery();
  if (state.view === "targets") renderTargetsView();
  if (state.view === "settings") renderSettingsView();
  renderLiveState();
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
  const { hours, category, date, query } = state.gallery;
  const nowMs = Date.now();
  const q = (query || "").trim().toLowerCase();

  return (state.notes || []).filter((n) => {
    if (category && category !== "全部" && n.category !== category) return false;
    if (date && date !== "全部" && n.publish_date !== date) return false;
    if (hours > 0 && n.publish_timestamp_ms < nowMs - hours * 3600 * 1000) return false;
    if (q) {
      const hay = `${n.title} ${n.desc} ${n.category} ${n.account_name} ${(n.tags || []).join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function renderGallery() {
  const container = $("galleryContainer");
  const list = getFilteredNotes();

  if (list.length === 0) {
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="11" cy="11" r="7"></circle><line x1="20" y1="20" x2="16.65" y2="16.65"></line></svg>
        </div>
        <div class="empty-title">当前筛选条件下暂无笔记</div>
        <div class="empty-sub">可在左侧切换监控对象，或切换“全部时间 / 全部类别”后点右上角立即抓取。</div>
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
              return `
              <div class="timeline-row" data-note-id="${escapeHtml(n.note_id)}">
                ${cover ? `<img class="timeline-thumb" src="${cover}" loading="lazy" />` : `<div class="timeline-thumb"></div>`}
                <div class="timeline-info">
                  <div class="timeline-title">
                    <span class="chip" style="background:${escapeHtml(n.category_color)}1e;color:${escapeHtml(n.category_color)};margin-right:7px;">${escapeHtml(n.category)}</span>
                    ${escapeHtml(n.title)}
                  </div>
                  <div class="timeline-desc">${escapeHtml(n.account_name)} · ${escapeHtml(n.desc || "无正文摘要")}</div>
                </div>
                <div class="timeline-right">
                  <div>${escapeHtml((n.publish_time || "").slice(11, 16))}</div>
                  <div>${(n.local_images || []).length} 张图片${n.local_video ? " · ▶ 视频已存" : (n.note_type === "video" ? " · 视频待补下" : "")}</div>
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
        return `
        <article class="note-card" style="animation-delay:${Math.min(idx * 28, 280)}ms" data-note-id="${escapeHtml(n.note_id)}">
          <div class="note-cover-wrap">
            ${cover ? `<img src="${cover}" loading="lazy" alt="${escapeHtml(n.title)}" />` : `<div class="cover-placeholder">暂无图片</div>`}
            <div class="cover-badge-left">
              <span class="color-dot" style="background:${escapeHtml(n.category_color)}"></span>
              <span>${escapeHtml(n.category)}</span>
            </div>
            <div class="cover-badge-right">${n.local_video ? "▶ 视频" : (n.note_type === "video" ? "视频待补下" : `${imgCount} 图`)}</div>
          </div>
          <div class="note-card-body">
            <div class="note-card-title">${escapeHtml(n.title)}</div>
            <div class="note-card-meta">
              <span>${escapeHtml((n.publish_time || "").slice(5, 16))}</span>
              <span>赞 ${escapeHtml(n.liked_count)} · 藏 ${escapeHtml(n.collected_count)}</span>
            </div>
          </div>
        </article>`;
      })
      .join("")}</div>`;
  }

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

  window.addEventListener("resize", () => {
    const activeNav = document.querySelector(".nav-item.active");
    if (activeNav) moveNavIndicator(activeNav);
    const activeSeg = $("timeSegmented")?.querySelector(".seg-btn.active");
    if (activeSeg) moveSegmentedThumb($("timeSegmented"), $("timeThumb"), activeSeg);
    const activeSched = $("scheduleModeSegmented")?.querySelector(".seg-btn.active");
    if (activeSched) moveSegmentedThumb($("scheduleModeSegmented"), $("scheduleModeThumb"), activeSched);
  });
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
