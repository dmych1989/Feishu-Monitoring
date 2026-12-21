// 微信/QQ 自动客服 · 设置面板前端逻辑
const API = "";  // 同源，直接相对路径
const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));

let state = {
  accounts: [],
  curAccount: null,
  kind: "好友",
  query: "",
  rows: [],
};

function toast(msg, ms = 2200) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove("show"), ms);
}

async function api(path, opts = {}) {
  const res = await fetch(API + path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (!res.ok && res.headers.get("content-type")?.includes("image")) return null;
  return res.json();
}

// ---------- 导航 ----------
function nav(page) {
  $$(".nav-item").forEach((n) => n.classList.toggle("active", n.dataset.page === page));
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === "page-" + page));
  if (page === "run") { loadStatus(); loadBackup(); }
  if (page === "contacts") loadContacts();
  if (page === "models") loadModels();
  if (page === "ai") { loadAi(); loadVoiceProviders(); }
  if (page === "channels") { loadChannels(); loadJobs(); }
  if (page === "persona") loadPersona();
}

$("#nav").addEventListener("click", (e) => {
  const item = e.target.closest(".nav-item");
  if (item) nav(item.dataset.page);
});

// ---------- 运行 ----------
async function loadStatus() {
  try {
    const st = await api("/api/status");
    const box = $("#comp-list");
    box.innerHTML = "";
    st.components.forEach((c, i) => {
      const row = document.createElement("div");
      row.className = "row";
      row.innerHTML = `
        <div class="row-main"><div class="row-title">${esc(c.label)}</div></div>
        <div class="row-ctl">
          <span class="badge ${c.running ? "ok" : "off"}"><span class="dot"></span>${c.running ? "运行中" : "未运行"}</span>
        </div>`;
      box.appendChild(row);
    });
    const run = st.components.filter((c) => c.running).length;
    $("#run-refresh-hint").textContent = `${run}/${st.components.length} 运行中`;
    $("#health-dot").className = "dot ok";
    $("#health-text").textContent = "本地服务已连接";
  } catch (e) {
    $("#health-dot").className = "dot err";
    $("#health-text").textContent = "无法连接本地服务";
  }
}

$("#btn-test").addEventListener("click", async () => {
  const btn = $("#btn-test");
  btn.disabled = true;
  btn.textContent = "测试中…";
  const out = $("#test-out");
  out.textContent = "开始测试…";
  try {
    const r = await api("/api/channel-test");
    out.innerHTML = r.lines
      .map((l) => {
        const cls = l.includes("失败") || l.includes("不通") ? "ln-fail"
          : l.includes("OK") || l.includes("运行中") ? "ln-ok" : "";
        return `<div class="${cls}">${esc(l)}</div>`;
      })
      .join("");
  } catch (e) {
    out.textContent = "测试失败：" + e.message;
  }
  btn.disabled = false;
  btn.textContent = "开始测试";
});

$("#btn-open-channels").addEventListener("click", async () => {
  const btn = $("#btn-open-channels");
  btn.disabled = true;
  btn.textContent = "拉起中…";
  const out = $("#test-out");
  out.textContent = "正在拉起各渠道窗口…";
  try {
    const r = await api("/api/channels/open-all", { method: "POST", body: {} });
    out.innerHTML = r.lines
      .map((l) => {
        const cls = l.includes("失败") ? "ln-fail" : l.includes("已拉起") || l.includes("均已打开") || l.includes("已可见") ? "ln-ok" : "";
        return `<div class="${cls}">${esc(l)}</div>`;
      })
      .join("");
    toast("渠道窗口处理完成");
  } catch (e) {
    out.textContent = "拉起失败：" + e.message;
  }
  btn.disabled = false;
  btn.textContent = "打开所有渠道";
});

// ---------- 联系人 ----------
function renderAcctTabs() {
  const box = $("#acct-tabs");
  box.innerHTML = "";
  state.accounts.forEach((a) => {
    const el = document.createElement("div");
    el.className = "seg" + (a.id === state.curAccount ? " active" : "");
    el.textContent = a.label;
    el.addEventListener("click", () => {
      state.curAccount = a.id;
      renderAcctTabs();
      loadContacts();
    });
    box.appendChild(el);
  });
}

function renderKindTabs(kinds, counts) {
  const box = $("#kind-tabs");
  box.innerHTML = "";
  (kinds || ["好友", "群"]).forEach((k) => {
    const el = document.createElement("div");
    el.className = "seg" + (k === state.kind ? " active" : "");
    el.textContent = k + (counts && counts[k] ? ` ${counts[k]}` : "");
    el.addEventListener("click", () => {
      state.kind = k;
      loadContacts();
    });
    box.appendChild(el);
  });
}

function tagFor(kind) {
  const cls = kind === "好友" ? "friend" : kind === "群" ? "group" : kind === "系统" ? "sys" : "";
  return `<span class="tag ${cls}">${esc(kind)}</span>`;
}

function avatarHtml(r) {
  const ch = (r.display || r.id || "?").trim().charAt(0).toUpperCase();
  const hue = hashHue(r.id || r.display || "");
  const bg = `hsl(${hue}, 42%, 62%)`;
  if (r.avatar) {
    return `<div class="avatar" style="background:${bg}"><img src="/api/avatar?account=${encodeURIComponent(state.curAccount)}&id=${encodeURIComponent(r.id)}" onerror="this.remove()" /></div>`;
  }
  return `<div class="avatar" style="background:${bg}">${esc(ch)}</div>`;
}

async function loadContacts() {
  if (!state.curAccount) return;
  renderKindTabs();
  try {
    const d = await api(`/api/contacts?account=${encodeURIComponent(state.curAccount)}&kind=${encodeURIComponent(state.kind)}&q=${encodeURIComponent(state.query)}`);
    state.rows = d.rows || [];
    renderKindTabs(d.kinds, d.counts);
    renderContactRows();
    $("#contact-hint").textContent = d.hint || "";
  } catch (e) {
    $("#contact-hint").textContent = "读取失败：" + e.message;
  }
}

function renderContactRows() {
  const body = $("#ct-body");
  if (!state.rows.length) {
    body.innerHTML = `<div class="empty">没有符合条件的联系人</div>`;
    return;
  }
  body.innerHTML = state.rows
    .map(
      (r, i) => `
    <div class="ct-row" data-idx="${i}">
      <div class="ct-name">
        ${avatarHtml(r)}
        <div class="ct-name-txt">
          <div class="ct-name-main">${esc(r.display)}</div>
          ${r.remark && r.remark !== r.display ? `<div class="ct-name-sub">${esc(r.remark)}</div>` : ""}
        </div>
      </div>
      <div class="ct-feishu ${r.feishu ? "" : "blank"}">${r.feishu ? esc(r.feishu) : "—"}</div>
      <div class="ct-id" title="${esc(r.id)}">${esc(r.id)}</div>
      <div>${tagFor(r.kind)}</div>
      <div class="${r.whitelist ? "wl-yes" : "wl-no"}">${r.whitelist ? "是" : "否"}</div>
    </div>`
    )
    .join("");
}

// 搜索
$("#contact-search").addEventListener("input", (e) => {
  state.query = e.target.value;
  clearTimeout(window._sq);
  window._sq = setTimeout(loadContacts, 220);
});

// 刷新通讯录（异步）
let refreshTimer = null;
$("#btn-refresh-contacts").addEventListener("click", async () => {
  const btn = $("#btn-refresh-contacts");
  btn.disabled = true;
  btn.innerHTML = `<span class="spin"></span> 刷新中`;
  try {
    await api("/api/contacts/refresh", { method: "POST", body: { account: state.curAccount } });
    pollRefresh();
  } catch (e) {
    toast("刷新失败：" + e.message);
    btn.disabled = false;
    btn.textContent = "刷新通讯录";
  }
});

function pollRefresh() {
  const btn = $("#btn-refresh-contacts");
  clearInterval(refreshTimer);
  refreshTimer = setInterval(async () => {
    try {
      const st = await api(`/api/contacts/refresh-status?account=${encodeURIComponent(state.curAccount)}`);
      if (st.hint) $("#contact-hint").textContent = st.hint;
      if (!st.running) {
        clearInterval(refreshTimer);
        btn.disabled = false;
        btn.textContent = "刷新通讯录";
        loadContacts();
      }
    } catch (e) {
      clearInterval(refreshTimer);
      btn.disabled = false;
      btn.textContent = "刷新通讯录";
    }
  }, 1500);
}

// 右键菜单
let ctxIdx = -1;
const ctxMenu = $("#ctx-menu");
$("#ct-body").addEventListener("contextmenu", (e) => {
  e.preventDefault();
  const rowEl = e.target.closest(".ct-row");
  if (!rowEl) return;
  ctxIdx = +rowEl.dataset.idx;
  const r = state.rows[ctxIdx];
  const isGroup = r.kind === "群";
  ctxMenu.querySelector('[data-act="wl-add"]').classList.toggle("disabled", isGroup || r.whitelist);
  ctxMenu.querySelector('[data-act="wl-remove"]').classList.toggle("disabled", isGroup || !r.whitelist);
  ctxMenu.style.left = e.clientX + "px";
  ctxMenu.style.top = e.clientY + "px";
  ctxMenu.classList.add("show");
});
document.addEventListener("click", () => ctxMenu.classList.remove("show"));

ctxMenu.addEventListener("click", async (e) => {
  const item = e.target.closest(".ctx-item");
  if (!item || item.classList.contains("disabled")) return;
  const act = item.dataset.act;
  const r = state.rows[ctxIdx];
  ctxMenu.classList.remove("show");
  if (act === "copy") {
    try {
      await navigator.clipboard.writeText(r.id);
      toast("已复制标识");
    } catch {
      toast("复制失败");
    }
    return;
  }
  const action = act === "wl-add" ? "add" : "remove";
  try {
    const res = await api("/api/contacts/whitelist", { method: "POST", body: { account: state.curAccount, action, row: r } });
    if (res.ok) {
      toast(action === "add" ? "已加入白名单" : "已移出白名单");
      loadContacts();
    } else {
      toast(res.error || "操作失败");
    }
  } catch (err) {
    toast("操作失败：" + err.message);
  }
});

// ---------- 模型 ----------
let curProvider = "bridge";

function setProvider(p) {
  curProvider = p;
  $$("#provider-seg .seg").forEach((s) => s.classList.toggle("active", s.dataset.val === p));
  const dis = p === "bridge";
  ["#m-api-base", "#m-api-key", "#m-text-model", "#m-vision-model"].forEach((id) => ($(id).disabled = dis));
}

$$("#provider-seg .seg").forEach((s) => s.addEventListener("click", () => setProvider(s.dataset.val)));

async function loadModels() {
  try {
    const m = await api(`/api/models?account=${encodeURIComponent(state.curAccount || "")}`);
    curProvider = m.provider || "bridge";
    setProvider(curProvider);
    $("#m-api-base").value = m.api_base || "";
    $("#m-api-key").value = m.api_key || "";
    $("#m-text-model").value = m.model || "";
    $("#m-vision-model").value = m.vision_model || "";
    if (curProvider === "bridge") {
      // 桥接模式显示默认地址但禁用
      $("#m-api-base").value = m.api_base || "";
    }
    loadVoiceModels();
  } catch (e) {
    toast("模型配置读取失败");
  }
}

async function loadVoiceModels() {
  try {
    const v = await api("/api/voice");
    $("#voice-root-hint").textContent = v.models_root || "";
    const box = $("#voice-list");
    if (!v.models || !v.models.length) {
      box.innerHTML = `<div class="empty">暂无模型：把模型文件夹放入 models 目录</div>`;
      return;
    }
    box.innerHTML = v.models
      .map(
        (m) => `
      <div class="row">
        <div class="row-main">
          <div class="row-title">${esc(m.name)}</div>
          <div class="row-sub">${(m.size / 1024 / 1024).toFixed(1)} MB</div>
        </div>
        <div class="row-ctl">
          <span class="badge ${m.ready ? "ok" : "warn"}"><span class="dot"></span>${m.ready ? "就绪" : "缺少模型文件"}</span>
        </div>
      </div>`
      )
      .join("");
  } catch (e) {
    /* ignore */
  }
}

$("#btn-save-model").addEventListener("click", async () => {
  const oa = {
    api_base: $("#m-api-base").value.trim(),
    api_key: $("#m-api-key").value.trim(),
    model: $("#m-text-model").value.trim(),
    vision_model: $("#m-vision-model").value.trim(),
  };
  try {
    const r = await api("/api/models/save", { method: "POST", body: { account: state.curAccount, provider: curProvider, oa } });
    toast(r.ok ? "已保存" : r.error || "保存失败");
  } catch (e) {
    toast("保存失败：" + e.message);
  }
});

async function runModelTest(vision) {
  const row = $("#model-test-row");
  const res = $("#model-test-result");
  row.style.display = "flex";
  res.textContent = "测试中…";
  res.style.color = "var(--txt-sub)";
  try {
    const r = await api("/api/models/test", { method: "POST", body: { account: state.curAccount, vision } });
    res.textContent = `${r.ok ? "成功" : "失败"} ${r.msg} · ${r.ms}ms`;
    res.style.color = r.ok ? "var(--accent-strong)" : "var(--danger)";
  } catch (e) {
    res.textContent = "测试失败：" + e.message;
    res.style.color = "var(--danger)";
  }
}
$("#btn-test-text").addEventListener("click", () => runModelTest(false));
$("#btn-test-vision").addEventListener("click", () => runModelTest(true));

// ---------- AI 能力 ----------
let ai = { providers: [], routes: {}, default_route: ["feishu_agent"], presets: [], accounts: [] };
let aiCurId = null;
let aiType = "openai";
let aiEnabled = true;
let aiRouteKey = "default";

const AI_TYPE_LABEL = { openai: "OpenAI 兼容", dify: "Dify", coze: "扣子" };
const AI_TYPE_SUB = {
  openai: "OpenAI 兼容服务地址，如 https://api.deepseek.com/v1",
  dify: "Dify 应用地址，如 https://api.dify.ai/v1",
  coze: "扣子开放平台地址，如 https://api.coze.cn",
};
const AI_MODEL_SUB = {
  openai: "模型名，如 deepseek-chat",
  dify: "Dify 不用填",
  coze: "填 bot_id（机器人 ID）",
};

function aiProvById(id) {
  return ai.providers.find((p) => p.id === id) || null;
}

function aiUniqueId(base) {
  let id = base || "provider";
  let n = 1;
  while (aiProvById(id)) {
    n += 1;
    id = base + "-" + n;
  }
  return id;
}

function aiStepLabel(step) {
  if (step === "feishu_agent") return ["飞书智能体", "沿用现有飞书智能体人设回复"];
  if (String(step).startsWith("llm:")) {
    const p = aiProvById(String(step).slice(4));
    return p ? [p.label || p.id, AI_TYPE_LABEL[p.type] || p.type || ""] : [String(step).slice(4), "提供方不存在"];
  }
  return [String(step), "未知步骤"];
}

async function aiSaveAll() {
  try {
    const r = await api("/api/ai/providers/save", {
      method: "POST",
      body: { providers: ai.providers, routes: ai.routes, default_route: ai.default_route },
    });
    return !!r.ok;
  } catch (e) {
    toast("保存失败：" + e.message);
    return false;
  }
}

async function loadAi() {
  try {
    const d = await api("/api/ai/providers");
    ai = {
      providers: d.providers || [],
      routes: d.routes || {},
      default_route: (d.default_route && d.default_route.length) ? d.default_route : ["feishu_agent"],
      presets: d.presets || [],
      accounts: d.accounts || [],
    };
    renderAiPresets();
    renderAiProvList();
    if (aiCurId && !aiProvById(aiCurId)) aiCurId = null;
    if (!aiCurId && ai.providers.length) aiCurId = ai.providers[0].id;
    renderAiProvForm();
    renderAiRouteTabs();
    renderAiSteps();
  } catch (e) {
    toast("AI 配置读取失败：" + e.message);
  }
}

function renderAiPresets() {
  const sel = $("#ai-preset-sel");
  sel.innerHTML = ai.presets
    .map((p) => `<option value="${esc(p.id)}">${esc(p.label)}（${esc(AI_TYPE_LABEL[p.type] || p.type)}）</option>`)
    .join("");
}

function renderAiProvList() {
  const box = $("#ai-prov-list");
  $("#ai-prov-hint").textContent = ai.providers.length + " 个提供方 · 未单独配置的账号走「默认」路由";
  if (!ai.providers.length) {
    box.innerHTML = `<div class="empty">还没有提供方：从下方「快速添加」选一个预设开始</div>`;
    return;
  }
  box.innerHTML = ai.providers
    .map(
      (p) => `
    <div class="row p-row${p.id === aiCurId ? " sel" : ""}" data-id="${esc(p.id)}">
      <div class="row-main">
        <div class="row-title">${esc(p.label || p.id)}</div>
        <div class="row-sub">${esc(AI_TYPE_LABEL[p.type] || p.type || "openai")} · ${esc(p.api_base || "未填地址")}${p.model ? " · " + esc(p.model) : ""}</div>
      </div>
      <div class="row-ctl">
        <span class="badge ${p.enabled === false ? "off" : "ok"}"><span class="dot"></span>${p.enabled === false ? "停用" : "启用"}</span>
      </div>
    </div>`
    )
    .join("");
}

function renderAiProvForm() {
  const p = aiProvById(aiCurId);
  ["#ai-label", "#ai-api-base", "#ai-api-key", "#ai-model", "#ai-temp"].forEach((id) => ($(id).disabled = !p));
  $("#btn-ai-test").disabled = !p;
  $("#btn-ai-save-prov").disabled = !p;
  if (!p) {
    $("#ai-edit-hint").textContent = "在上方点选一个提供方进行编辑";
    return;
  }
  $("#ai-edit-hint").textContent = "正在编辑：" + (p.label || p.id);
  $("#ai-label").value = p.label || "";
  $("#ai-api-base").value = p.api_base || "";
  $("#ai-api-key").value = p.api_key || "";
  $("#ai-model").value = p.model || "";
  $("#ai-temp").value = p.temperature == null || p.temperature === "" ? "" : String(p.temperature);
  aiType = p.type || "openai";
  $$("#ai-type-seg .seg").forEach((s) => s.classList.toggle("active", s.dataset.val === aiType));
  aiEnabled = p.enabled !== false;
  $("#ai-enabled").classList.toggle("on", aiEnabled);
  $("#ai-base-sub").textContent = AI_TYPE_SUB[aiType] || "";
  $("#ai-model-sub").textContent = AI_MODEL_SUB[aiType] || "";
}

function aiFormProv() {
  const base = aiProvById(aiCurId) || {};
  const tempRaw = $("#ai-temp").value.trim();
  const temp = tempRaw === "" ? null : parseFloat(tempRaw);
  return {
    ...base,
    id: aiCurId,
    label: $("#ai-label").value.trim() || aiCurId,
    type: aiType,
    api_base: $("#ai-api-base").value.trim(),
    api_key: $("#ai-api-key").value.trim(),
    model: $("#ai-model").value.trim(),
    temperature: Number.isFinite(temp) ? temp : null,
    enabled: aiEnabled,
  };
}

$("#ai-prov-list").addEventListener("click", (e) => {
  const row = e.target.closest(".p-row");
  if (!row) return;
  aiCurId = row.dataset.id;
  renderAiProvList();
  renderAiProvForm();
});

$$("#ai-type-seg .seg").forEach((s) =>
  s.addEventListener("click", () => {
    aiType = s.dataset.val;
    $$("#ai-type-seg .seg").forEach((x) => x.classList.toggle("active", x.dataset.val === aiType));
    $("#ai-base-sub").textContent = AI_TYPE_SUB[aiType] || "";
    $("#ai-model-sub").textContent = AI_MODEL_SUB[aiType] || "";
  })
);

$("#ai-enabled").addEventListener("click", () => {
  aiEnabled = !aiEnabled;
  $("#ai-enabled").classList.toggle("on", aiEnabled);
});

$("#btn-ai-add").addEventListener("click", async () => {
  const pre = ai.presets.find((x) => x.id === $("#ai-preset-sel").value);
  if (!pre) {
    toast("先选一个预设");
    return;
  }
  const id = aiUniqueId(pre.id);
  ai.providers.push({
    id, label: pre.label, type: pre.type, api_base: pre.api_base,
    api_key: "", model: pre.model, temperature: null, enabled: true,
  });
  aiCurId = id;
  if (await aiSaveAll()) {
    renderAiProvList();
    renderAiProvForm();
    renderAiSteps();
    toast("已添加 " + pre.label + "，填好 API Key 后点「保存提供方」");
  }
});

$("#btn-ai-add-blank").addEventListener("click", async () => {
  const id = aiUniqueId("provider");
  ai.providers.push({
    id, label: "新提供方", type: "openai", api_base: "",
    api_key: "", model: "", temperature: null, enabled: true,
  });
  aiCurId = id;
  if (await aiSaveAll()) {
    renderAiProvList();
    renderAiProvForm();
    renderAiSteps();
    toast("已新增空白提供方");
  }
});

$("#btn-ai-del").addEventListener("click", async () => {
  if (!aiCurId || !aiProvById(aiCurId)) {
    toast("先选中一个提供方");
    return;
  }
  ai.providers = ai.providers.filter((p) => p.id !== aiCurId);
  aiCurId = ai.providers.length ? ai.providers[0].id : null;
  if (await aiSaveAll()) {
    renderAiProvList();
    renderAiProvForm();
    renderAiSteps();
    toast("已删除");
  }
});

$("#btn-ai-save-prov").addEventListener("click", async () => {
  if (!aiCurId) {
    toast("先添加/选中一个提供方");
    return;
  }
  const prov = aiFormProv();
  const i = ai.providers.findIndex((p) => p.id === aiCurId);
  if (i >= 0) ai.providers[i] = prov;
  if (await aiSaveAll()) {
    renderAiProvList();
    renderAiSteps();
    toast("提供方已保存");
  }
});

$("#btn-ai-test").addEventListener("click", async () => {
  const res = $("#ai-test-result");
  res.textContent = "测试中…";
  try {
    const r = await api("/api/ai/providers/test", { method: "POST", body: { provider: aiFormProv() } });
    res.textContent = (r.ok ? "成功 " : "失败 ") + r.msg + " · " + r.ms + "ms";
  } catch (e) {
    res.textContent = "测试失败：" + e.message;
  }
});

// 路由链编辑
function aiCurSteps() {
  if (aiRouteKey === "default") {
    if (!Array.isArray(ai.default_route)) ai.default_route = ["feishu_agent"];
    return ai.default_route;
  }
  if (!Array.isArray(ai.routes[aiRouteKey])) {
    // 未单独配置的账号：复制默认作为初值（保存后固化为该账号专属路由）
    ai.routes[aiRouteKey] = [...ai.default_route];
  }
  return ai.routes[aiRouteKey];
}

function renderAiRouteTabs() {
  const tabs = [{ key: "default", label: "默认" }].concat(
    (ai.accounts || []).map((a) => ({ key: a.id, label: a.label }))
  );
  $("#ai-route-tabs").innerHTML = tabs
    .map((t) => `<div class="seg${t.key === aiRouteKey ? " active" : ""}" data-key="${esc(t.key)}">${esc(t.label)}</div>`)
    .join("");
}

function renderAiSteps() {
  const steps = aiCurSteps();
  const box = $("#ai-step-list");
  box.innerHTML = steps.length
    ? steps
        .map((s, i) => {
          const [name, sub] = aiStepLabel(s);
          return `
      <div class="step-chip" data-idx="${i}">
        <div class="step-no">${i + 1}</div>
        <div class="step-name">${esc(name)}<span class="step-sub">${esc(sub)}</span></div>
        <button class="mini-btn" data-act="up" title="上移">↑</button>
        <button class="mini-btn" data-act="down" title="下移">↓</button>
        <button class="mini-btn" data-act="del" title="移除">✕</button>
      </div>`;
        })
        .join("")
    : `<div class="empty">路由链为空：该来源的消息全部转人工回复</div>`;
  $("#ai-step-sel").innerHTML =
    `<option value="feishu_agent">飞书智能体</option>` +
    ai.providers
      .map((p) => `<option value="llm:${esc(p.id)}">${esc(p.label || p.id)}（${esc(AI_TYPE_LABEL[p.type] || p.type)}）</option>`)
      .join("");
}

$("#ai-route-tabs").addEventListener("click", (e) => {
  const s = e.target.closest(".seg");
  if (!s) return;
  aiRouteKey = s.dataset.key;
  renderAiRouteTabs();
  renderAiSteps();
});

$("#ai-step-list").addEventListener("click", (e) => {
  const btn = e.target.closest(".mini-btn");
  if (!btn) return;
  const chip = e.target.closest(".step-chip");
  const steps = aiCurSteps();
  const i = +chip.dataset.idx;
  const act = btn.dataset.act;
  if (act === "del") steps.splice(i, 1);
  else if (act === "up" && i > 0) {
    [steps[i - 1], steps[i]] = [steps[i], steps[i - 1]];
  } else if (act === "down" && i < steps.length - 1) {
    [steps[i + 1], steps[i]] = [steps[i], steps[i + 1]];
  }
  renderAiSteps();
});

$("#btn-ai-step-add").addEventListener("click", () => {
  const v = $("#ai-step-sel").value;
  if (!v) return;
  aiCurSteps().push(v);
  renderAiSteps();
});

$("#btn-ai-save-route").addEventListener("click", async () => {
  if (aiRouteKey === "default") {
    // 默认路由同步到 routes.default，保证后端解析一致
    ai.routes.default = [...ai.default_route];
  }
  if (await aiSaveAll()) toast("路由已保存，立即生效（无需重启）");
});

// ---------- 渠道管理 ----------
const CH_FIELD_DEFS = {
  telegram: [
    ["bot_token", "Bot Token", "BotFather 发的 token", true],
    ["allowed_chats", "允许的会话", "chat_id 逗号分隔，留空 = 不过滤", false],
    ["system", "本渠道人设", "追加在通用人设后", false],
  ],
  wecom_kf: [
    ["corp_id", "企业 ID", "企微企业 corpid", false],
    ["corp_secret", "应用 Secret", "企微应用凭证", true],
    ["open_kfid", "客服账号", "微信客服 open_kfid", false],
    ["system", "本渠道人设", "追加在通用人设后", false],
  ],
  feishu_bot: [
    ["app_id", "应用 ID", "留空则借用 lark_app.json", false],
    ["app_secret", "应用 Secret", "留空则借用 lark_app.json", true],
    ["chat_ids", "限定会话", "chat_id 逗号分隔，留空自动发现", false],
    ["system", "本渠道人设", "追加在通用人设后", false],
  ],
  dingtalk: [
    ["webhook", "Webhook 地址", "群机器人 webhook", false],
    ["secret", "加签密钥", "安全设置选「加签」时填", true],
    ["system", "本渠道人设", "追加在通用人设后", false],
  ],
};

function chStatusBadge(c) {
  if (c.error) return `<span class="badge err"><span class="dot"></span>出错</span>`;
  if (c.enabled && c.running) return `<span class="badge ok"><span class="dot"></span>运行中</span>`;
  if (c.enabled && !c.inbound) return `<span class="badge warn"><span class="dot"></span>仅外发</span>`;
  return `<span class="badge off"><span class="dot"></span>已停用</span>`;
}

async function loadChannels() {
  try {
    const d = await api("/api/channels");
    const box = $("#ch-list");
    $("#ch-hub-hint").textContent = d.hub_running
      ? "渠道中枢运行中 · 收 " + (d.channels.reduce((s, c) => s + (c.in || 0), 0)) +
        " 发 " + (d.channels.reduce((s, c) => s + (c.out || 0), 0))
      : "渠道中枢未运行（点渠道开关或「启动全部」拉起）";
    box.innerHTML = (d.channels || [])
      .map((c) => {
        const fields = CH_FIELD_DEFS[c.name] || [];
        return `
      <div class="card ch-card" data-name="${esc(c.name)}">
        <div class="row">
          <div class="row-main">
            <div class="row-title">${esc(c.label)} ${chStatusBadge(c)}</div>
            <div class="row-sub">${c.inbound ? "收 + 发" : "仅外发"} · ${esc(c.health || "—")}${c.error ? " · " + esc(c.error) : ""}</div>
          </div>
          <div class="row-ctl">
            <div class="toggle${c.enabled ? " on" : ""}" data-act="toggle"></div>
          </div>
        </div>
        ${fields
          .map(
            ([key, label, sub, isPw]) => `
        <div class="row">
          <div class="row-main"><div class="row-title">${esc(label)}</div><div class="row-sub">${esc(sub)}</div></div>
          <div class="row-ctl" style="width:320px">
            <input class="input" data-field="${esc(key)}" type="${isPw ? "password" : "text"}" value="${esc((c.fields || {})[key] || "")}" />
          </div>
        </div>`
          )
          .join("")}
        <div class="row">
          <div class="row-main">
            <div class="row-title">统计</div>
            <div class="row-sub">收 ${c.in || 0} 条 · 回 ${c.out || 0} 条${c.last_msg ? " · 最后收信 " + new Date(c.last_msg * 1000).toLocaleTimeString() : ""}</div>
          </div>
          <div class="row-ctl">
            <button class="btn btn-secondary" data-act="test">连接测试</button>
            <button class="btn btn-primary" data-act="save">保存</button>
          </div>
        </div>
      </div>`;
      })
      .join("");
  } catch (e) {
    toast("渠道信息读取失败：" + e.message);
  }
}

function chFieldsOf(card) {
  const fields = {};
  card.querySelectorAll("[data-field]").forEach((el) => {
    fields[el.dataset.field] = el.value.trim();
  });
  return fields;
}

$("#ch-list").addEventListener("click", async (e) => {
  const card = e.target.closest(".ch-card");
  if (!card) return;
  const name = card.dataset.name;
  const btn = e.target.closest("[data-act]");
  if (!btn) return;
  const act = btn.dataset.act;
  if (act === "save") {
    try {
      const r = await api("/api/channels/save", {
        method: "POST",
        body: { name, fields: chFieldsOf(card) },
      });
      toast(r.msg || (r.ok ? "已保存" : "保存失败"));
      loadChannels();
    } catch (err) {
      toast("保存失败：" + err.message);
    }
  } else if (act === "test") {
    btn.textContent = "测试中…";
    try {
      const r = await api("/api/channels/test", {
        method: "POST",
        body: { name, fields: chFieldsOf(card) },
      });
      toast((r.ok ? "测试成功：" : "测试失败：") + (r.msg || ""));
    } catch (err) {
      toast("测试失败：" + err.message);
    }
    btn.textContent = "连接测试";
  } else if (act === "toggle") {
    const on = !btn.classList.contains("on");
    try {
      const r = await api("/api/channels/save", {
        method: "POST",
        body: { name, enabled: on, fields: chFieldsOf(card) },
      });
      toast(r.ok ? (on ? "已启用" : "已停用") : (r.msg || "操作失败"));
      loadChannels();
    } catch (err) {
      toast("操作失败：" + err.message);
    }
  }
});

// ---------- 定时任务（渠道主动播报） ----------
let jobState = { jobs: [], channels: [] };

async function loadJobs() {
  try {
    jobState = await api("/api/jobs");
    renderJobs();
  } catch (err) {
    toast("加载定时任务失败：" + err.message);
  }
}

function renderJobs() {
  const box = $("#job-list");
  const js = jobState.jobs || [];
  if (!js.length) {
    box.innerHTML =
      '<div class="row"><div class="row-main"><div class="row-title">暂无定时任务</div>' +
      '<div class="row-sub">点「新增任务」创建到点自动外发的播报（需先在上面启用对应渠道）</div></div></div>';
    return;
  }
  const chOpts = (sel) => (jobState.channels || [])
    .map((c) => `<option value="${esc(c.name)}" ${c.name === sel ? "selected" : ""}>${esc(c.label)}</option>`).join("");
  box.innerHTML = js.map((j, i) => `
    <div class="row" data-idx="${i}">
      <div class="row-main">
        <div class="row-title"><input class="input j-label" style="width:220px" value="${esc(j.label)}" placeholder="任务名" /></div>
        <div class="row-sub">
          cron <input class="input j-cron" style="width:110px" value="${esc(j.cron)}" placeholder="0 9 * * 1-5" />
          渠道 <select class="input j-channel" style="width:150px">${chOpts(j.channel)}</select>
          联系人 <input class="input j-contact" style="width:130px" value="${esc(j.contact)}" placeholder="钉钉可留空" />
          <a href="javascript:;" class="mini-btn" data-act="job-run" data-idx="${i}">立即执行</a>
          <a href="javascript:;" class="mini-btn" data-act="job-del" data-idx="${i}">删除</a>
        </div>
      </div>
      <div class="row-ctl" style="width:360px">
        <textarea class="input j-text" rows="2" placeholder="到点发送的文案">${esc(j.text)}</textarea>
        <div style="margin-top:6px;display:flex;align-items:center;gap:8px">
          <span class="row-title" style="margin:0">启用</span>
          <div class="toggle ${j.enabled ? "on" : ""}" data-act="job-toggle" data-idx="${i}"></div>
        </div>
      </div>
    </div>`).join("");
}

function collectJobs() {
  return $$("#job-list .row[data-idx]").map((row, i) => {
    const old = jobState.jobs[i] || {};
    return {
      id: old.id || "job" + (i + 1),
      label: (row.querySelector(".j-label") || {}).value || ("任务" + (i + 1)),
      cron: ((row.querySelector(".j-cron") || {}).value || "").trim(),
      channel: (row.querySelector(".j-channel") || {}).value || "",
      contact: ((row.querySelector(".j-contact") || {}).value || "").trim(),
      text: ((row.querySelector(".j-text") || {}).value || "").trim(),
      enabled: row.querySelector(".toggle").classList.contains("on"),
      last_run: old.last_run || 0,
    };
  });
}

function collectJobsInto() {
  jobState.jobs = collectJobs();
}

$("#btn-job-add").addEventListener("click", () => {
  collectJobsInto();
  jobState.jobs.push({
    id: "job" + Date.now().toString(36),
    label: "新任务",
    cron: "0 9 * * *",
    channel: (jobState.channels[0] || {}).name || "dingtalk",
    contact: "",
    text: "",
    enabled: false,
    last_run: 0,
  });
  renderJobs();
});

$("#btn-job-save").addEventListener("click", async () => {
  try {
    const r = await api("/api/jobs/save", { method: "POST", body: { jobs: collectJobs() } });
    toast(r.msg || (r.ok ? "已保存" : "保存失败"));
    loadJobs();
  } catch (err) {
    toast("保存失败：" + err.message);
  }
});

$("#job-list").addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-act]");
  if (!btn) return;
  const i = Number(btn.dataset.idx);
  const act = btn.dataset.act;
  if (act === "job-toggle") {
    btn.classList.toggle("on");
  } else if (act === "job-del") {
    collectJobsInto();
    jobState.jobs.splice(i, 1);
    renderJobs();
  } else if (act === "job-run") {
    const id = (jobState.jobs[i] || {}).id;
    if (!id) return;
    try {
      const r = await api("/api/jobs/run", { method: "POST", body: { id } });
      toast(r.msg || (r.ok ? "已发送" : "执行失败"));
    } catch (err) {
      toast("执行失败：" + err.message);
    }
  }
});

// ---------- 会话 · 人设 ----------
let personaState = { personas: [], bindings: {}, default: "", session_keys: [] };

async function loadPersona() {
  try {
    personaState = await api("/api/personas");
    renderPersona();
  } catch (err) {
    toast("加载人设库失败：" + err.message);
  }
  loadSessions();
}

function renderPersona() {
  const box = $("#persona-list");
  const ps = personaState.personas || [];
  if (!ps.length) {
    box.innerHTML =
      '<div class="row"><div class="row-main"><div class="row-title">还没有人设</div>' +
      '<div class="row-sub">点「新增人设」创建一套说话口吻，绑定后对对应会话生效</div></div></div>';
  } else {
    box.innerHTML = ps.map((p, i) => `
      <div class="row" data-idx="${i}">
        <div class="row-main">
          <div class="row-title"><input class="input p-label" style="width:220px" value="${esc(p.label)}" placeholder="显示名" /></div>
          <div class="row-sub">id：<code>${esc(p.id)}</code>
            <a href="javascript:;" class="mini-btn" data-act="p-del" data-idx="${i}">删除</a>
          </div>
        </div>
        <div class="row-ctl" style="width:420px">
          <textarea class="input p-system" rows="3" placeholder="人设 system 文案：口吻、身份、说话习惯">${esc(p.system)}</textarea>
        </div>
      </div>`).join("");
  }
  const sel = $("#persona-default");
  sel.innerHTML = '<option value="">（不设默认）</option>' +
    ps.map((p) => `<option value="${esc(p.id)}" ${p.id === personaState.default ? "selected" : ""}>${esc(p.label || p.id)}</option>`).join("");
  renderBinds();
}

function renderBinds() {
  const box = $("#persona-binds");
  const keys = Object.keys(personaState.bindings || {});
  const opts = (sel) => (personaState.personas || [])
    .map((p) => `<option value="${esc(p.id)}" ${p.id === sel ? "selected" : ""}>${esc(p.label || p.id)}</option>`).join("");
  if (!keys.length) {
    box.innerHTML = '<div class="row-sub">暂无绑定</div>';
    return;
  }
  box.innerHTML = keys.map((k) => `
    <div class="bind-row" style="display:flex;gap:6px;align-items:center;margin:4px 0">
      <input class="input bind-key" list="sess-key-list" style="flex:1" value="${esc(k)}" placeholder="会话ID/联系人/渠道" />
      <select class="input bind-val" style="flex:1">${opts(personaState.bindings[k])}</select>
      <a href="javascript:;" class="mini-btn" data-act="bind-del">移除</a>
    </div>`).join("") +
    `<datalist id="sess-key-list">${(personaState.session_keys || []).map((s) => `<option value="${esc(s)}"></option>`).join("")}</datalist>`;
}

function collectPersona() {
  const ps = [];
  $$("#persona-list .row[data-idx]").forEach((row, i) => {
    const old = personaState.personas[i] || {};
    ps.push({
      id: old.id || "persona" + (i + 1),
      label: (row.querySelector(".p-label") || {}).value || old.id || ("人设" + (i + 1)),
      system: ((row.querySelector(".p-system") || {}).value || "").trim(),
    });
  });
  const bindings = {};
  $$("#persona-binds .bind-row").forEach((row) => {
    const k = ((row.querySelector(".bind-key") || {}).value || "").trim();
    const v = (row.querySelector(".bind-val") || {}).value || "";
    if (k && v) bindings[k] = v;
  });
  return { personas: ps, bindings, default: $("#persona-default").value || "" };
}

$("#btn-persona-add").addEventListener("click", () => {
  collectInto();
  personaState.personas.push({
    id: "persona" + (Date.now().toString(36)),
    label: "新人设",
    system: "",
  });
  renderPersona();
});

$("#btn-persona-save").addEventListener("click", async () => {
  try {
    const r = await api("/api/personas/save", { method: "POST", body: collectPersona() });
    toast(r.msg || (r.ok ? "已保存" : "保存失败"));
    loadPersona();
  } catch (err) {
    toast("保存失败：" + err.message);
  }
});

$("#btn-bind-add").addEventListener("click", () => {
  collectInto();
  personaState.bindings[""] = (personaState.personas[0] || {}).id || "";
  renderBinds();
});

function collectInto() {
  // 把表单里的编辑暂存回 personaState（加行/删行前先收，防丢改动）
  const cur = collectPersona();
  personaState.personas = cur.personas;
  personaState.bindings = cur.bindings;
  personaState.default = cur.default;
}

$("#persona-list").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-act='p-del']");
  if (!btn) return;
  collectInto();
  personaState.personas.splice(Number(btn.dataset.idx), 1);
  renderPersona();
});

$("#persona-binds").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-act='bind-del']");
  if (!btn) return;
  collectInto();
  btn.closest(".bind-row").remove();
  const cur = collectPersona();
  personaState.bindings = cur.bindings;
  renderBinds();
});

// ---------- 会话记录 ----------
async function loadSessions(detail) {
  try {
    const r = await api("/api/sessions" + (detail ? "?id=" + encodeURIComponent(detail) : ""));
    const rows = r.list || [];
    $("#sess-hint").textContent = r.stats
      ? `共 ${r.stats.sessions} 个会话 / ${r.stats.messages} 条对话（AI 自动回复成功的来回）`
      : "";
    const box = $("#sess-list");
    if (!rows.length) {
      box.innerHTML =
        '<div class="row"><div class="row-main"><div class="row-title">暂无会话</div>' +
        '<div class="row-sub">AI 自动回复成功的来回会记在这里，作为多轮上下文</div></div></div>';
    } else {
      box.innerHTML = rows.map((s) => `
        <div class="row">
          <div class="row-main">
            <div class="row-title"><code>${esc(s.session_id)}</code> <span class="badge ok">${s.count} 条</span></div>
            <div class="row-sub">${esc((s.last_text || "").slice(0, 60))}</div>
          </div>
          <div class="row-ctl">
            <button class="btn btn-secondary btn-sm" data-act="sess-view" data-sid="${esc(s.session_id)}">查看</button>
            <button class="btn btn-danger btn-sm" data-act="sess-clear" data-sid="${esc(s.session_id)}">清空</button>
          </div>
        </div>`).join("");
    }
    if (detail) renderSessDetail(detail, r.history || []);
  } catch (err) {
    toast("加载会话失败：" + err.message);
  }
}

function renderSessDetail(sid, hist) {
  $("#sess-detail-hint").textContent = sid;
  const box = $("#sess-detail");
  box.innerHTML = hist.length
    ? hist.map((m) => `
        <div class="row">
          <div class="row-main">
            <div class="row-title">${m.role === "user" ? "客户" : "AI"}</div>
            <div class="row-sub">${esc(m.content)}</div>
          </div>
        </div>`).join("")
    : '<div class="row"><div class="row-main"><div class="row-title">该会话没有历史</div></div></div>';
}

$("#sess-list").addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-act]");
  if (!btn) return;
  const sid = btn.dataset.sid;
  if (btn.dataset.act === "sess-view") {
    loadSessions(sid);
  } else if (btn.dataset.act === "sess-clear") {
    try {
      const r = await api("/api/sessions/clear", { method: "POST", body: { session_id: sid } });
      toast(r.msg || "已清空");
      loadSessions();
    } catch (err) {
      toast("清空失败：" + err.message);
    }
  }
});

// ---------- 配置备份 ----------
async function loadBackup() {
  let rows = [];
  try {
    rows = (await api("/api/backup")).list || [];
    const box = $("#backup-list");
    box.innerHTML = rows.length
      ? rows.map((b) => `
          <div class="row">
            <div class="row-main">
              <div class="row-title"><code>${esc(b.name)}</code></div>
              <div class="row-sub">${(b.size / 1024).toFixed(1)} KB</div>
            </div>
            <div class="row-ctl">
              <button class="btn btn-secondary btn-sm" data-act="bk-restore" data-name="${esc(b.name)}">还原</button>
              <button class="btn btn-danger btn-sm" data-act="bk-del" data-name="${esc(b.name)}">删除</button>
            </div>
          </div>`).join("")
      : '<div class="row"><div class="row-main"><div class="row-title">暂无备份</div>' +
        '<div class="row-sub">点「创建备份」把全部配置打成 zip（密钥自动置空）</div></div></div>';
  } catch (err) {
    toast("加载备份列表失败：" + err.message);
  }
}

$("#btn-backup-create").addEventListener("click", async () => {
  try {
    const r = await api("/api/backup/create", { method: "POST", body: {} });
    toast(r.msg || (r.ok ? "已备份" : "备份失败"));
    loadBackup();
  } catch (err) {
    toast("备份失败：" + err.message);
  }
});

$("#backup-list").addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-act]");
  if (!btn) return;
  const name = btn.dataset.name;
  if (btn.dataset.act === "bk-restore") {
    if (!confirm(`确定还原 ${name} ？当前同名配置会被覆盖（密钥字段将为空）`)) return;
    try {
      const r = await api("/api/backup/restore", { method: "POST", body: { name } });
      toast(r.msg || (r.ok ? "已还原" : "还原失败"));
    } catch (err) {
      toast("还原失败：" + err.message);
    }
  } else if (btn.dataset.act === "bk-del") {
    if (!confirm(`确定删除备份 ${name} ？`)) return;
    try {
      const r = await api("/api/backup/delete", { method: "POST", body: { name } });
      toast(r.msg || "已删除");
      loadBackup();
    } catch (err) {
      toast("删除失败：" + err.message);
    }
  }
});

// ---------- 语音选型（STT/TTS 接口占位） ----------
async function loadVoiceProviders() {
  try {
    const r = await api("/api/voice/providers");
    const opt = (presets, sel, emptyLabel) =>
      `<option value="">${emptyLabel}</option>` + presets.map((p) =>
        `<option value="${esc(p.id)}" ${p.id === sel ? "selected" : ""}>${esc(p.label)}</option>`).join("");
    $("#voice-stt").innerHTML = opt(r.stt_presets || [], r.config.stt.type, "（不转写）");
    $("#voice-tts").innerHTML = opt(r.tts_presets || [], r.config.tts.type, "（不合成）");
  } catch (err) {
    toast("加载语音选型失败：" + err.message);
  }
}

$("#btn-voice-save").addEventListener("click", async () => {
  try {
    const r = await api("/api/voice/providers/save", {
      method: "POST",
      body: { stt: { type: $("#voice-stt").value }, tts: { type: $("#voice-tts").value } },
    });
    toast(r.msg || (r.ok ? "已保存" : "保存失败"));
  } catch (err) {
    toast("保存失败：" + err.message);
  }
});

// ---------- 工具 ----------
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}
function hashHue(s) {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 360;
  return h;
}

// ---------- 启动 ----------
(async function init() {
  try {
    const accts = await api("/api/accounts");
    state.accounts = accts || [];
    if (state.accounts.length) state.curAccount = state.accounts[0].id;
    renderAcctTabs();
  } catch (e) {
    $("#health-dot").className = "dot err";
    $("#health-text").textContent = "无法连接本地服务";
  }
  loadStatus();
  // 状态每 8 秒自动刷新
  setInterval(loadStatus, 8000);
})();
