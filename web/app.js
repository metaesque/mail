/** MetaComm Switchboard SPA controller using textContent-only DOM construction. */

const state = {
  threads: [],
  actions: [],
  activeContactKey: "",
};

/** Build a headers dictionary carrying any operator Bearer token. */
function buildHeaders() {
  const tokEl = document.getElementById("token-input");
  const token = tokEl ? tokEl.value.trim() : "";
  const hdrs = { "Content-Type": "application/json" };
  if (token) {
    hdrs.Authorization = `Bearer ${token}`;
  }
  return hdrs;
}

/** Display a status or error notice inside the top banner. */
function setBanner(message) {
  const banner = document.getElementById("status-banner");
  if (!banner) return;
  if (!message) {
    banner.hidden = true;
    banner.textContent = "";
    return;
  }
  banner.hidden = false;
  banner.textContent = message;
}

/** Render root-only declarative /actionz controls when permitted for principal. */
function renderPipelineBar() {
  const barEl = document.getElementById("pipeline-bar");
  if (!barEl) return;
  barEl.replaceChildren();
  if (!state.actions.length) {
    barEl.hidden = true;
    return;
  }
  barEl.hidden = false;
  const titleSpan = document.createElement("span");
  titleSpan.className = "badge";
  titleSpan.textContent = "Root RFQ Pipeline";

  const controlsDiv = document.createElement("div");
  controlsDiv.className = "auth-controls";
  for (const act of state.actions) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = act.title || act.id;
    btn.title = act.description || act.id;
    btn.addEventListener("click", () => runHubAction(act.id));
    controlsDiv.appendChild(btn);
  }
  barEl.append(titleSpan, controlsDiv);
}

/** Fetch permitted declarative /actionz actions for the active session token. */
async function loadActions() {
  try {
    const resp = await fetch("/actionz", { headers: buildHeaders() });
    const data = await resp.json();
    state.actions = resp.ok && Array.isArray(data.actions) ? data.actions : [];
  } catch (_err) {
    state.actions = [];
  }
  renderPipelineBar();
}

/** Execute a root-gated /actionz pipeline command and display its receipt. */
async function runHubAction(actionId) {
  setBanner(`Running ${actionId}...`);
  try {
    const resp = await fetch(`/actionz/${encodeURIComponent(actionId)}`, {
      method: "POST",
      headers: buildHeaders(),
      body: JSON.stringify({ params: {} }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      setBanner(data.error || data.stderr || `Action ${actionId} failed (${resp.status}).`);
      return;
    }
    const receipt = (data.stdout || "").trim().split("\n")[0] || `Completed ${actionId}.`;
    setBanner(receipt);
    await loadThreads();
  } catch (err) {
    setBanner(`Action network error: ${err.message}`);
  }
}

/** Render the sidebar list of per-recipient threads. */
function renderThreadList() {
  const listEl = document.getElementById("thread-list");
  if (!listEl) return;
  listEl.replaceChildren();

  for (const item of state.threads) {
    const row = document.createElement("div");
    row.className =
      item.contact_key === state.activeContactKey
        ? "thread-item active"
        : "thread-item";
    const nameDiv = document.createElement("div");
    nameDiv.textContent = `${item.contact_name} (T${item.opsec_tier})`;
    const subDiv = document.createElement("div");
    subDiv.className = "msg-meta";
    subDiv.textContent = `${item.preferred_channel || "email"} | ${item.message_count} msgs | ${item.pending_outbound_count} pending`;
    row.append(nameDiv, subDiv);
    row.addEventListener("click", () => {
      state.activeContactKey = item.contact_key;
      renderThreadList();
      renderActiveThread();
    });
    listEl.appendChild(row);
  }
}

/** Render chronological messages and pending approvals for the selected thread. */
function renderActiveThread() {
  const titleEl = document.getElementById("thread-title");
  const timelineEl = document.getElementById("message-timeline");
  const pendingEl = document.getElementById("pending-panel");
  if (!titleEl || !timelineEl || !pendingEl) return;

  timelineEl.replaceChildren();
  pendingEl.replaceChildren();

  const active = state.threads.find(
    (t) => t.contact_key === state.activeContactKey
  );
  if (!active) {
    titleEl.textContent = "Select a contact thread";
    return;
  }

  titleEl.textContent = `${active.contact_name} - ${active.thread_key}`;
  for (const msg of active.messages || []) {
    const card = document.createElement("div");
    card.className = `msg-card ${msg.direction}`;
    const meta = document.createElement("div");
    meta.className = "msg-meta";
    meta.textContent = `${msg.direction.toUpperCase()} | ${msg.channel} | ${msg.sender_handle} | ${msg.timestamp}`;
    const body = document.createElement("div");
    body.textContent = msg.subject ? `[${msg.subject}] ${msg.body}` : msg.body;
    card.append(meta, body);
    timelineEl.appendChild(card);
  }

  for (const draft of active.pending_outbound || []) {
    const pCard = document.createElement("div");
    pCard.className = "pending-card";
    const pMeta = document.createElement("div");
    pMeta.className = "msg-meta";
    pMeta.textContent = `PENDING (${draft.stage_id}) -> ${draft.channel} (${draft.recipient_handle})`;
    const pBody = document.createElement("div");
    pBody.textContent = draft.body;
    const btnRow = document.createElement("div");
    btnRow.className = "auth-controls";

    const approveBtn = document.createElement("button");
    approveBtn.type = "button";
    approveBtn.className = "btn-approve";
    approveBtn.textContent = "Approve & Send";
    approveBtn.addEventListener("click", () => decideDraft("approve", draft.stage_id));

    const rejectBtn = document.createElement("button");
    rejectBtn.type = "button";
    rejectBtn.className = "btn-reject";
    rejectBtn.textContent = "Reject";
    rejectBtn.addEventListener("click", () => decideDraft("reject", draft.stage_id));

    btnRow.append(approveBtn, rejectBtn);
    pCard.append(pMeta, pBody, btnRow);
    pendingEl.appendChild(pCard);
  }
}

/** Fetch unified threads from /api/metacomm/threads. */
async function loadThreads() {
  try {
    const resp = await fetch("/api/metacomm/threads", { headers: buildHeaders() });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      setBanner(data.error || `HTTP ${resp.status} loading threads.`);
      return;
    }
    setBanner("");
    const projBadge = document.getElementById("project-badge");
    const adapterBadge = document.getElementById("adapter-badge");
    if (projBadge && data.project) projBadge.textContent = data.project;
    if (adapterBadge && data.adapter) adapterBadge.textContent = data.adapter;

    state.threads = data.threads || [];
    if (!state.activeContactKey && state.threads.length > 0) {
      state.activeContactKey = state.threads[0].contact_key;
    }
    renderThreadList();
    renderActiveThread();
  } catch (err) {
    setBanner(`Network error: ${err.message}`);
  }
}

/** Approve or reject a staged outbound draft via POST /api/metacomm/{action}. */
async function decideDraft(action, stageId) {
  const resp = await fetch(`/api/metacomm/${action}`, {
    method: "POST",
    headers: buildHeaders(),
    body: JSON.stringify({ stage_id: stageId }),
  });
  const data = await resp.json();
  if (!resp.ok || !data.ok) {
    setBanner(data.error || `Failed to ${action} ${stageId}`);
    return;
  }
  setBanner(`Updated ${stageId}: ${action}`);
  await loadThreads();
}

/** Submit a new human-gated outbound draft for the active contact. */
async function handleStageSubmit(ev) {
  ev.preventDefault();
  if (!state.activeContactKey) {
    setBanner("Select a contact thread before staging a reply.");
    return;
  }
  const subjEl = document.getElementById("reply-subject");
  const chanEl = document.getElementById("reply-channel");
  const bodyEl = document.getElementById("reply-body");
  const payload = {
    contact_key: state.activeContactKey,
    subject: subjEl ? subjEl.value : "",
    channel: chanEl && chanEl.value ? chanEl.value : null,
    body: bodyEl ? bodyEl.value : "",
  };
  const resp = await fetch("/api/metacomm/stage", {
    method: "POST",
    headers: buildHeaders(),
    body: JSON.stringify(payload),
  });
  const data = await resp.json();
  if (!resp.ok || !data.ok) {
    setBanner(data.error || "OPSEC / validation rejected outbound draft.");
    return;
  }
  if (bodyEl) bodyEl.value = "";
  setBanner(`Staged ${data.staged.stage_id} for approval.`);
  await loadThreads();
}

/** Refresh threads and permitted root pipeline actions together. */
async function refreshHubState() {
  await Promise.all([loadThreads(), loadActions()]);
}

/** Wire switchboard UI controls on load. */
function bootstrapApp() {
  const refreshBtn = document.getElementById("refresh-btn");
  const stageForm = document.getElementById("stage-form");
  const tokEl = document.getElementById("token-input");
  if (refreshBtn) refreshBtn.addEventListener("click", () => refreshHubState());
  if (tokEl) tokEl.addEventListener("change", () => refreshHubState());
  if (stageForm) stageForm.addEventListener("submit", handleStageSubmit);
  refreshHubState();
}

if (typeof document !== "undefined") {
  bootstrapApp();
}
