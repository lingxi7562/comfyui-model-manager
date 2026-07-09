import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

function escapeHtml(str) {
    if (!str) return "";
    const d = document.createElement("div");
    d.textContent = str;
    return d.innerHTML;
}

function clampProgress(pct) {
  const value = Number(pct) || 0;
  return Math.max(0, Math.min(100, value));
}

function normalizeModelType(type) {
  const value = String(type || "").trim().toLowerCase();
  const map = {
    checkpoint: "checkpoints",
    checkpoints: "checkpoints",
    lora: "loras",
    loras: "loras",
    vae: "vae",
    vaes: "vae",
    controlnet: "controlnet",
    controlnets: "controlnet",
  };
  return map[value] || value;
}

let _pollInterval = null;
let _pollMissingInterval = null;
let _jobsFingerprint = "";
let _missingFingerprint = "";

function ensureStylesheet() {
  if (document.getElementById("model-manager-panel-css")) return;
  const style = document.createElement("style");
  style.id = "model-manager-panel-css";
  style.textContent = `:root { --mm-ink:#f5ead7; --mm-muted:#b9a98f; --mm-bg:#15110d; --mm-card:rgba(41,31,24,.78); --mm-line:rgba(255,215,155,.18); --mm-gold:#f4b860; --mm-coral:#ff6b5e; --mm-green:#75d39b; }
.mm-shell{height:100%;overflow:auto;color:var(--mm-ink);background:radial-gradient(circle at 20% 0%,rgba(244,184,96,.20),transparent 28%),radial-gradient(circle at 100% 25%,rgba(255,107,94,.16),transparent 26%),linear-gradient(145deg,#15110d,#211710 54%,#100d0b);font-family:Georgia,'Times New Roman',serif;padding:18px;box-sizing:border-box;position:relative}.mm-shell:before{content:"";position:fixed;inset:0;pointer-events:none;opacity:.08;background-image:linear-gradient(120deg,#fff 1px,transparent 1px);background-size:12px 12px}.mm-hero{border:1px solid var(--mm-line);border-radius:24px;padding:20px;background:linear-gradient(135deg,rgba(255,255,255,.08),rgba(255,255,255,.02));box-shadow:0 22px 60px rgba(0,0,0,.35);margin-bottom:14px}.mm-title{font-size:31px;line-height:.9;margin:0 0 8px;letter-spacing:-1.5px}.mm-sub{color:var(--mm-muted);font-size:13px}.mm-card{border:1px solid var(--mm-line);border-radius:18px;background:var(--mm-card);padding:14px;margin:12px 0;backdrop-filter:blur(12px)}.mm-card h3{font-size:15px;margin:0 0 12px;color:var(--mm-gold);text-transform:uppercase;letter-spacing:.12em}.mm-row{display:flex;gap:8px;align-items:center;margin:8px 0}.mm-row>*{min-width:0}.mm-input,.mm-select{width:100%;border:1px solid rgba(244,184,96,.25);border-radius:12px;background:#120e0b;color:var(--mm-ink);padding:10px;outline:none}.mm-input:focus,.mm-select:focus{border-color:var(--mm-gold);box-shadow:0 0 0 3px rgba(244,184,96,.12)}.mm-btn{border:0;border-radius:999px;background:var(--mm-gold);color:#1a1109;font-weight:800;padding:9px 13px;cursor:pointer;transition:transform .18s ease,filter .18s ease;white-space:nowrap}.mm-btn:hover{transform:translateY(-1px);filter:brightness(1.08)}.mm-btn.ghost{background:transparent;color:var(--mm-ink);border:1px solid var(--mm-line)}.mm-btn.danger{background:var(--mm-coral);color:white}.mm-list{display:grid;gap:9px}.mm-item{border:1px solid var(--mm-line);border-radius:14px;padding:10px;background:rgba(0,0,0,.20);animation:mm-rise .36s ease both}.mm-item strong{display:block}.mm-meta{font-size:12px;color:var(--mm-muted);margin-top:4px;word-break:break-word}.mm-progress{height:8px;border-radius:999px;overflow:hidden;background:#0c0907;margin-top:8px}.mm-bar{height:100%;background:linear-gradient(90deg,var(--mm-coral),var(--mm-gold));width:0%}.mm-log{font-family:ui-monospace,Consolas,monospace;font-size:11px;max-height:240px;overflow:auto}.mm-pill{display:inline-flex;border:1px solid var(--mm-line);border-radius:999px;padding:3px 7px;margin:3px;color:var(--mm-muted);font-size:11px}.mm-ok{color:var(--mm-green)}.mm-bad{color:var(--mm-coral)}@keyframes mm-rise{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}`;
  document.head.appendChild(style);
}

const getJSON = async (url, opts = {}) => {
  opts.headers = { "Content-Type": "application/json", "X-ComfyUI-Model-Manager": "1", ...(opts.headers || {}) };
  const res = await api.fetchApi(url, opts);
  if (!res.ok) throw new Error(await res.text());
  return await res.json();
};

function renderPanel(el) {
  ensureStylesheet();
  el.innerHTML = `<div class="mm-shell">
    <section class="mm-hero"><h1 class="mm-title">Model<br>Manager</h1><div class="mm-sub">Search, download, repair missing models, and keep a clean log trail.</div></section>
    <section class="mm-card"><h3>Tokens</h3><div class="mm-row"><select id="mm-provider" class="mm-select"><option value="civitai">Civitai</option><option value="huggingface">HuggingFace</option></select></div><div class="mm-row"><input id="mm-token" class="mm-input" type="password" placeholder="Paste token"><button id="mm-save" class="mm-btn">Save</button></div><div class="mm-row"><button id="mm-validate" class="mm-btn ghost">Validate</button><button id="mm-delete" class="mm-btn danger">Delete</button></div><div class="mm-row"><button id="mm-import-colab" class="mm-btn ghost">Import from Colab</button></div><div id="mm-token-status" class="mm-meta"></div></section>
    <section class="mm-card"><h3>Search</h3><div class="mm-row"><select id="mm-source" class="mm-select"><option value="civitai">Civitai</option><option value="huggingface">HuggingFace</option></select><select id="mm-type" class="mm-select"><option value="checkpoint">Checkpoint</option><option value="LORA">LoRA</option><option value="VAE">VAE</option><option value="Controlnet">ControlNet</option></select></div><div class="mm-row"><input id="mm-query" class="mm-input" placeholder="DreamShaper, SDXL VAE, flux lora..."><button id="mm-search" class="mm-btn">Search</button></div><div id="mm-results" class="mm-list"></div></section>
    <section class="mm-card"><h3>Download Queue</h3><div class="mm-row"><button id="mm-refresh-jobs" class="mm-btn ghost">Refresh</button></div><div id="mm-jobs" class="mm-list"></div></section>
    <section class="mm-card"><h3>Missing Models</h3><div class="mm-row"><button id="mm-refresh-missing" class="mm-btn ghost">Refresh List</button><button id="mm-scan-workflow" class="mm-btn">Scan Workflow</button><button id="mm-clear-missing" class="mm-btn danger">Clear</button></div><div id="mm-missing" class="mm-list"></div></section>
    <section class="mm-card"><h3>Logs</h3><div class="mm-row"><button id="mm-refresh-logs" class="mm-btn ghost">Refresh</button><button id="mm-clear-logs" class="mm-btn danger">Clear</button><a class="mm-btn" href="/model-manager/logs/export" target="_blank">Export</a></div><div id="mm-logs" class="mm-log"></div></section>
  </div>`;

  const $ = (id) => el.querySelector(id);
  const status = (msg, ok = true) => { $("#mm-token-status").innerHTML = `<span class="${ok ? "mm-ok" : "mm-bad"}">${escapeHtml(msg)}</span>`; };

  async function loadTokens() {
    const data = await getJSON("/model-manager/tokens");
    status(`Saved: Civitai ${data.civitai ? "yes" : "no"} · HF ${data.huggingface ? "yes" : "no"}`);
  }
  async function loadJobs() {
    const data = await getJSON("/model-manager/downloads");
    const fp = JSON.stringify(data.jobs);
    if (fp === _jobsFingerprint) return;
    _jobsFingerprint = fp;
    $("#mm-jobs").innerHTML = data.jobs.map(j => {
      const pct = clampProgress(j.progress);
      const detail = j.error || (j.result && j.result.path) || JSON.stringify(j.params || {});
      return `<div class="mm-item"><strong>${escapeHtml(j.source)} · ${escapeHtml(j.status)}</strong><div class="mm-meta">${escapeHtml(detail)}</div><div class="mm-progress"><div class="mm-bar" style="width:${pct}%"></div></div></div>`;
    }).join("") || `<div class="mm-meta">No downloads yet.</div>`;
  }
  async function loadMissing() {
    const data = await getJSON("/model-manager/missing");
    const fp = JSON.stringify(data.items);
    if (fp === _missingFingerprint) return;
    _missingFingerprint = fp;
    $("#mm-missing").innerHTML = data.items.map((i, idx) => {
        const src = i.source || "";
        let modelType = "checkpoint";
        if (src.startsWith("scan:") || src.startsWith("folder_paths:")) {
            modelType = normalizeModelType(src.split(":")[1] || "checkpoint");
        } else if (src === "execution_error" && i.details && i.details.candidate) {
            const cand = (i.details.candidate || "").toLowerCase();
            if (cand.includes("lora") || cand.includes("lycoris")) modelType = "lora";
            else if (cand.includes("vae")) modelType = "vae";
            else if (cand.includes("control")) modelType = "controlnet";
        }
        const safeName = escapeHtml(i.name);
        const sourceInfo = src.startsWith("scan:")
            ? `scanned · ${escapeHtml(i.details?.node_type || "")} (node ${escapeHtml(i.details?.node_id || "?")})`
            : `${escapeHtml(src)}`;
        return `<div class="mm-item"><strong>${safeName}</strong><div class="mm-meta">${sourceInfo} · ${escapeHtml(i.time || "")}</div><div class="mm-row"><button class="mm-btn" data-missing-name="${safeName}" data-missing-type="${modelType}">Download</button></div></div>`;
    }).join("") || `<div class="mm-meta">No missing models detected yet. Errors will appear here when models are not found.</div>`;
    el.querySelectorAll("[data-missing-name]").forEach(btn => {
        if (!btn._wired) {
            btn._wired = true;
            btn.onclick = async () => {
                const name = btn.dataset.missingName;
                const type = btn.dataset.missingType;
                $("#mm-source").value = "civitai";
                $("#mm-query").value = name.replace(/\.\w+$/, "");
                const typeMap = {checkpoints: "checkpoint", loras: "LORA", vae: "VAE", controlnet: "Controlnet", diffusion_models: "checkpoint"};
                $("#mm-type").value = typeMap[type] || "checkpoint";
                $("#mm-search").click();
            };
        }
    });
  }
  async function loadLogs() {
    const data = await getJSON("/model-manager/logs?limit=200");
    $("#mm-logs").innerHTML = data.items.map(l => `<div><span class="mm-pill">${escapeHtml(l.time)}</span> <b>${escapeHtml(l.level)}</b>${l.module ? ` <span class="mm-meta">${escapeHtml(l.module)}</span>` : ""} ${escapeHtml(l.message)}</div>`).join("");
  }

  $("#mm-save").onclick = async () => { try { await getJSON("/model-manager/tokens", {method:"POST", body:JSON.stringify({provider:$("#mm-provider").value, token:$("#mm-token").value})}); $("#mm-token").value=""; await loadTokens(); } catch(e) { status(e.message, false); } };
  $("#mm-delete").onclick = async () => { try { await getJSON(`/model-manager/tokens/${$("#mm-provider").value}`, {method:"DELETE"}); await loadTokens(); } catch(e) { status(e.message, false); } };
  $("#mm-validate").onclick = async () => { try { const r = await getJSON("/model-manager/tokens/validate", {method:"POST", body:JSON.stringify({provider:$("#mm-provider").value, token:$("#mm-token").value})}); status(r.message, r.ok); } catch(e) { status(`Validation failed: ${e.message}`, false); } };
  $("#mm-import-colab").onclick = async () => {
      const secretName = prompt("Colab secret name (e.g., CIVITAI_TOKEN or HF_TOKEN):", $("#mm-provider").value === "huggingface" ? "HF_TOKEN" : "CIVITAI_TOKEN");
      if (!secretName || !secretName.trim()) return;
      try {
          const r = await getJSON("/model-manager/tokens/import-colab", {method:"POST", body:JSON.stringify({secret_name: secretName.trim(), provider: $("#mm-provider").value})});
          status(r.message, r.ok);
          await loadTokens();
      } catch(e) {
          status(`Import failed: ${e.message || e}`, false);
      }
  };
  $("#mm-search").onclick = async () => { try { const src=$("#mm-source").value; const q=encodeURIComponent($("#mm-query").value); const type=$("#mm-type").value; const searchType=encodeURIComponent(type); const downloadType=normalizeModelType(type); const data=await getJSON(`/model-manager/search?source=${src}&q=${q}&type=${searchType}&limit=20`); $("#mm-results").innerHTML = data.items.map((it, idx) => { const canDownload = it.source === "civitai" ? !!it.version_id : (!!it.repo_id && !!it.filename); return `<div class="mm-item"><strong>${escapeHtml(it.name || it.repo_id)}</strong><div class="mm-meta">${escapeHtml(it.source)} · ${escapeHtml(it.filename || "choose a file in node")} · ${escapeHtml(it.base_model || "")}</div>${(it.trigger_words||[]).slice(0,8).map(w=>`<span class="mm-pill">${escapeHtml(w)}</span>`).join("")}<div class="mm-row"><button class="mm-btn" data-idx="${idx}" ${canDownload ? "" : "disabled"}>${canDownload ? "Download" : "No file"}</button></div></div>`; }).join("") || `<div class="mm-meta">Nothing found.</div>`; Array.from(el.querySelectorAll("[data-idx]")).forEach(btn => btn.onclick = async () => { if (btn.disabled) return; const it=data.items[btn.dataset.idx]; const body = it.source === "civitai" ? {source:"civitai", version_id:it.version_id, model_type:downloadType, filename:it.filename, base_model:it.base_model} : {source:"huggingface", repo_id:it.repo_id, filename:it.filename, model_type:downloadType}; try { await getJSON("/model-manager/downloads", {method:"POST", body:JSON.stringify(body)}); await loadJobs(); } catch(e) { alert("Download failed: " + (e.message || e)); } }); } catch(e) { $("#mm-results").innerHTML = `<div class="mm-bad">Search failed: ${escapeHtml(e.message || e)}</div>`; } };
  $("#mm-refresh-jobs").onclick = loadJobs; $("#mm-refresh-missing").onclick = loadMissing; $("#mm-refresh-logs").onclick = loadLogs;
  $("#mm-scan-workflow").onclick = async () => {
      try {
          const prompt = await app.graphToPrompt();
          const workflow = prompt.output || {};
          await getJSON("/model-manager/scan-workflow", {method:"POST", body:JSON.stringify({workflow})});
          _missingFingerprint = "";
          await loadMissing();
      } catch(e) {
          $("#mm-missing").innerHTML = `<div class="mm-bad">Scan failed: ${escapeHtml(e.message || e)}</div>`;
      }
  };
  $("#mm-clear-missing").onclick = async () => { try { await getJSON("/model-manager/missing", {method:"DELETE"}); _missingFingerprint = ""; await loadMissing(); } catch(e) { $("#mm-missing").innerHTML = `<div class="mm-bad">Clear failed: ${escapeHtml(e.message)}</div>`; } };
  $("#mm-clear-logs").onclick = async () => { try { await getJSON("/model-manager/logs", {method:"DELETE"}); await loadLogs(); } catch(e) { $("#mm-logs").innerHTML = `<div class="mm-bad">Clear failed: ${escapeHtml(e.message)}</div>`; } };
  loadTokens(); loadJobs(); loadMissing(); loadLogs();
  if (_pollInterval) clearInterval(_pollInterval);
  if (_pollMissingInterval) clearInterval(_pollMissingInterval);
  _pollInterval = setInterval(() => { loadJobs(); }, 10000);
  _pollMissingInterval = setInterval(() => { loadMissing(); }, 30000);
}

if (!window.__MM_PANEL_REGISTERED__) {
  app.registerExtension({
    name: "comfyui.model.manager.clean",
    async setup() {
      try {
        app.extensionManager.registerSidebarTab({ id: "model-manager", icon: "pi pi-cloud-download", title: "Model Manager", tooltip: "Search and install models", type: "custom", render: renderPanel });
        window.__MM_PANEL_REGISTERED__ = true;
      } catch (e) {
        console.warn("[Model Manager] registerSidebarTab not available — panel not loaded", e);
      }
    },
  });
}
