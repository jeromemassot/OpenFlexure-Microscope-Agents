/**
 * OpenFlexure Microscope AI Dashboard Frontend Logic
 */

const SUPPORTED_MODELS = ["gemini-4-hydrogen", "gemini-3.8-flash"];
const GEMINI_MODEL_OPTIONS = [
  {
    value: "gemini-4-hydrogen",
    chatLabel: "Gemini 4 Hydrogen (Flagship Efficiency, Recommended)",
    settingsLabel: "Gemini 4 Hydrogen (Flagship intelligence, speed & agentic efficiency)",
    shortLabel: "Gemini 4 Hydrogen",
  },
  {
    value: "gemini-3.8-flash",
    chatLabel: "Gemini 3.8 Flash (Fast & Intelligent)",
    settingsLabel: "Gemini 3.8 Flash (Fast frontier-class reasoning)",
    shortLabel: "Gemini 3.8 Flash",
  },
];
let detectedLocalModels = [];
let localEndpointOnline = false;
let lastGeminiCredsValid = null;
let clearSavedApiKey = false;
let activeTab = "agent";
let currentModel = "gemini-4-hydrogen";
let currentAuthMode = "studio";
let isPolling = true;
let currentTheme = "system";
let sessionSelfTestRun = false;
let isSelfTesting = false;
let currentSessionId = "session_" + Date.now();
let capturedImagesList = [];
let allCaptureTags = [];
let selectedCaptureTagFilter = null;
let capturesFolded = false;
let lastCapturesFingerprint = "";
let activeLightboxIndex = -1;
let selectedCapturePath = null;
let captureNotesDirty = false;
let unsavedCaptureNotesDrafts = {};
let isSavingCaptureNotes = false;
let captureDeselectTimer = null;

document.addEventListener("DOMContentLoaded", () => {
  initTheme();
  if (window.lucide) {
    window.lucide.createIcons();
  }
  loadSettings();
  loadMCPTools();
  refreshMicroscopeState();
  refreshMCPStatus();
  loadCapturedImages(false);

  document.addEventListener("keydown", (e) => {
    const modal = document.getElementById("capture-lightbox-modal");
    if (!modal || modal.classList.contains("hidden")) return;
    if (e.key === "Escape") {
      closeCaptureLightbox();
    } else if (e.key === "ArrowLeft") {
      navigateCaptureLightbox(-1);
    } else if (e.key === "ArrowRight") {
      navigateCaptureLightbox(1);
    }
  });

  // Background polling every 3 seconds for hardware state, MCP status & newly captured images
  setInterval(() => {
    if (isPolling) {
      refreshMicroscopeState(true);
      refreshMCPStatus(true);
      loadCapturedImages(true);
    }
  }, 3000);
});

// --- Theme Management (Light, Dark, System) ---

function initTheme() {
  const saved = localStorage.getItem("openflexure_theme") || "system";
  setTheme(saved, false);

  // Listen to OS color scheme changes
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (e) => {
    if (currentTheme === "system") {
      applyTheme(e.matches ? "dark" : "light");
    }
  });
}

function setTheme(theme, save = true) {
  currentTheme = theme;
  if (save) {
    localStorage.setItem("openflexure_theme", theme);
  }

  let resolved = theme;
  if (theme === "system") {
    const isDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    resolved = isDark ? "dark" : "light";
  }

  applyTheme(resolved);
  updateThemeUI(theme);
}

function applyTheme(theme) {
  const html = document.documentElement;
  if (theme === "light") {
    html.classList.remove("dark");
    html.classList.add("light");
  } else {
    html.classList.remove("light");
    html.classList.add("dark");
  }
}

function updateThemeUI(theme) {
  ["light", "dark", "system"].forEach((t) => {
    const btn = document.getElementById(`theme-btn-${t}`);
    if (btn) {
      if (t === theme) {
        btn.classList.add("theme-btn-active");
      } else {
        btn.classList.remove("theme-btn-active");
      }
    }
  });
}

// --- Tab Switching ---

function switchTab(tabName) {
  activeTab = tabName;
  document.querySelectorAll(".tab-pane").forEach(el => {
    el.classList.remove("active");
    el.classList.add("hidden");
  });
  document.querySelectorAll(".tab-btn").forEach(el => {
    el.classList.remove("border-teal-500", "text-teal-400");
    el.classList.add("border-transparent", "text-slate-400");
  });

  const pane = document.getElementById(`tab-${tabName}`);
  const btn = document.getElementById(`tab-btn-${tabName}`);
  if (pane) {
    pane.classList.remove("hidden");
    pane.classList.add("active");
  }
  if (btn) {
    btn.classList.add("border-teal-500", "text-teal-400");
    btn.classList.remove("border-transparent", "text-slate-400");
  }

  if (tabName === "mcp") {
    refreshMCPStatus();
    loadMCPTools();
  } else if (tabName === "agent") {
    refreshMicroscopeState();
  } else if (tabName === "settings") {
    loadSettings();
  }

  if (window.lucide) window.lucide.createIcons();
}

// --- Settings & .env Setup ---

function isLocalModelId(modelName) {
  if (!modelName) return false;
  return modelName.startsWith("local/") || !modelName.startsWith("gemini-");
}

function stripLocalModelPrefix(modelName) {
  if (!modelName) return "";
  return modelName.startsWith("local/") ? modelName.slice(6) : modelName;
}

function toLocalSelectValue(rawId) {
  const clean = stripLocalModelPrefix((rawId || "").trim());
  return clean ? `local/${clean}` : "";
}

function rebuildModelDropdowns(preferredChatModel = null, preferredSettingsModel = null) {
  const chatSelect = document.getElementById("agent-model-select");
  const cfgSelect = document.getElementById("cfg-default-model");
  const manualLocalInput = document.getElementById("cfg-local-llm-model");
  const manualRawId = manualLocalInput ? manualLocalInput.value.trim() : "";

  const chatTarget = preferredChatModel || (chatSelect ? chatSelect.value : "") || currentModel || "gemini-4-hydrogen";
  const cfgTarget = preferredSettingsModel || (cfgSelect ? cfgSelect.value : "") || chatTarget;

  // Deduplicated local options list: detected models first, plus manual/saved fallback if not in detected list
  const localOptions = [];
  const seenValues = new Set();

  for (const m of detectedLocalModels) {
    const val = m.select_value || toLocalSelectValue(m.id);
    if (!val || seenValues.has(val)) continue;
    seenValues.add(val);
    const displayPart = m.display_name && m.display_name !== m.id ? `${m.display_name} (${m.id})` : m.id;
    const statusSuffix = m.loaded ? " — Loaded" : "";
    localOptions.push({
      value: val,
      label: `Local: ${displayPart}${statusSuffix}`,
    });
  }

  for (const extraRaw of [manualRawId, isLocalModelId(chatTarget) ? chatTarget : "", isLocalModelId(cfgTarget) ? cfgTarget : ""]) {
    const val = toLocalSelectValue(extraRaw);
    const clean = stripLocalModelPrefix(extraRaw);
    if (val && !seenValues.has(val)) {
      seenValues.add(val);
      localOptions.push({
        value: val,
        label: `Local: ${clean} (Configured)`,
      });
    }
  }

  function populateSelect(selectEl, isSettingsSelect, selectedVal) {
    if (!selectEl) return;
    selectEl.innerHTML = "";

    const geminiGroup = document.createElement("optgroup");
    geminiGroup.label = "Google Gemini Models";
    for (const gm of GEMINI_MODEL_OPTIONS) {
      const opt = document.createElement("option");
      opt.value = gm.value;
      opt.textContent = isSettingsSelect ? gm.settingsLabel : gm.chatLabel;
      geminiGroup.appendChild(opt);
    }
    selectEl.appendChild(geminiGroup);

    if (localOptions.length > 0) {
      const localGroup = document.createElement("optgroup");
      localGroup.label = "Local Endpoint Models (LM Studio / OpenAI)";
      for (const lm of localOptions) {
        const opt = document.createElement("option");
        opt.value = lm.value;
        opt.textContent = lm.label;
        localGroup.appendChild(opt);
      }
      selectEl.appendChild(localGroup);
    }

    const normalizedTarget = isLocalModelId(selectedVal) ? toLocalSelectValue(selectedVal) : selectedVal;
    const exists = Array.from(selectEl.options).some((o) => o.value === normalizedTarget);
    selectEl.value = exists ? normalizedTarget : "gemini-4-hydrogen";
  }

  populateSelect(chatSelect, false, chatTarget);
  populateSelect(cfgSelect, true, cfgTarget);
}

async function detectLocalModels(manual = false) {
  const urlInput = document.getElementById("cfg-local-llm-url");
  const modelInput = document.getElementById("cfg-local-llm-model");
  const btn = document.getElementById("detect-local-llm-btn");
  const resultSpan = document.getElementById("detect-local-llm-result");

  const baseUrl = (urlInput && urlInput.value.trim()) ? urlInput.value.trim() : "http://127.0.0.1:1234";

  if (manual && btn) {
    btn.disabled = true;
    if (resultSpan) {
      resultSpan.innerHTML = '<span class="text-amber-400">Querying local endpoint for served models...</span>';
    }
  }

  try {
    const res = await fetch("/api/llm/detect-local", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ base_url: baseUrl }),
    });
    const data = await res.json();

    if (data.online) {
      localEndpointOnline = true;
      detectedLocalModels = Array.isArray(data.models) ? data.models : [];

      if (data.active_model && modelInput) {
        if (manual || !modelInput.value.trim()) {
          modelInput.value = data.active_model.id;
        }
      }

      rebuildModelDropdowns(currentModel);
      updateModelBadge(currentModel);
      refreshAuthStatusBadge();

      if (resultSpan) {
        if (data.active_model) {
          const extraCount = Math.max(0, detectedLocalModels.length - 1);
          const extraNote = extraCount > 0 ? ` (+${extraCount} other model${extraCount > 1 ? "s" : ""} available)` : "";
          resultSpan.innerHTML = `<span class="text-emerald-400 font-medium">✓ Active model detected: ${escapeHtml(data.active_model.display_name)} (${escapeHtml(data.active_model.id)})${escapeHtml(extraNote)}</span>`;
        } else {
          resultSpan.innerHTML = `<span class="text-amber-400 font-medium">Connected to ${escapeHtml(data.base_url)}, but no chat/vision models were listed.</span>`;
        }
      }
      return data;
    } else {
      localEndpointOnline = false;
      detectedLocalModels = [];
      rebuildModelDropdowns(currentModel);
      updateModelBadge(currentModel);
      refreshAuthStatusBadge();

      if (resultSpan) {
        if (manual) {
          resultSpan.innerHTML = `<span class="text-rose-400 font-medium">✕ ${escapeHtml(data.message || "Cannot reach local endpoint")}</span>`;
        } else {
          resultSpan.innerHTML = `<span class="text-slate-500">Local endpoint offline (${escapeHtml(baseUrl)})</span>`;
        }
      }
      return data;
    }
  } catch (err) {
    localEndpointOnline = false;
    if (resultSpan && manual) {
      resultSpan.innerHTML = `<span class="text-rose-400">✕ Error: ${escapeHtml(err.message)}</span>`;
    }
    return { online: false };
  } finally {
    if (btn) btn.disabled = false;
  }
}

function refreshAuthStatusBadge() {
  const credsBadge = document.getElementById("badge-creds");
  const credsDot = document.getElementById("badge-creds-dot");
  const credsText = document.getElementById("badge-creds-text");
  if (!credsBadge || !credsDot || !credsText) return;

  if (isLocalModelId(currentModel)) {
    if (localEndpointOnline) {
      credsBadge.className = "flex items-center space-x-2 px-3 py-1.5 rounded-full text-xs font-medium bg-emerald-950/70 border border-emerald-700/60 text-emerald-300";
      credsDot.className = "w-2 h-2 rounded-full bg-emerald-400";
      credsText.textContent = "Local LLM: Online";
    } else {
      credsBadge.className = "flex items-center space-x-2 px-3 py-1.5 rounded-full text-xs font-medium bg-amber-950/60 border border-amber-800 text-amber-300";
      credsDot.className = "w-2 h-2 rounded-full bg-amber-400";
      credsText.textContent = "Local LLM: Offline";
    }
    return;
  }

  if (lastGeminiCredsValid === true) {
    credsBadge.className = "flex items-center space-x-2 px-3 py-1.5 rounded-full text-xs font-medium bg-emerald-950/70 border border-emerald-700/60 text-emerald-300";
    credsDot.className = "w-2 h-2 rounded-full bg-emerald-400";
    credsText.textContent = "Gemini: Ready";
  } else if (lastGeminiCredsValid === false) {
    credsBadge.className = "flex items-center space-x-2 px-3 py-1.5 rounded-full text-xs font-medium bg-rose-950/60 border border-rose-800 text-rose-300";
    credsDot.className = "w-2 h-2 rounded-full bg-rose-400";
    credsText.textContent = "Gemini: Unverified";
  }
}

async function loadSettings() {
  try {
    const res = await fetch("/api/env");
    const data = await res.json();

    document.getElementById("cfg-base-url").value = data.base_url || "http://microscope.local:5000";
    document.getElementById("cfg-mock-mode").checked = !!data.mock_mode;

    const apiKeyInput = document.getElementById("cfg-api-key");
    const savedKeyStatus = document.getElementById("saved-api-key-status");
    const clearKeyBtn = document.getElementById("clear-api-key-btn");
    clearSavedApiKey = false;
    if (apiKeyInput) {
      apiKeyInput.value = "";
      apiKeyInput.placeholder = data.has_api_key
        ? `Saved (${data.google_api_key_masked || "********"}) — leave blank to keep, or enter new key`
        : "AIzaSy...";
    }
    if (savedKeyStatus) {
      if (data.has_api_key) {
        savedKeyStatus.textContent = `✓ Saved: ${data.google_api_key_masked || "********"}`;
        savedKeyStatus.classList.remove("hidden");
      } else {
        savedKeyStatus.textContent = "";
        savedKeyStatus.classList.add("hidden");
      }
    }
    if (clearKeyBtn) {
      if (data.has_api_key) {
        clearKeyBtn.classList.remove("hidden");
      } else {
        clearKeyBtn.classList.add("hidden");
      }
    }

    document.getElementById("cfg-use-vertex").checked = !!data.google_genai_use_vertexai;
    document.getElementById("cfg-vertex-project").value = data.google_cloud_project || "";
    document.getElementById("cfg-vertex-location").value = data.google_cloud_location || "global";
    document.getElementById("cfg-vertex-creds").value = data.google_application_credentials || "";

    if (document.getElementById("cfg-local-llm-url")) {
      document.getElementById("cfg-local-llm-url").value = data.local_llm_base_url || "http://127.0.0.1:1234";
    }
    if (document.getElementById("cfg-local-llm-model")) {
      document.getElementById("cfg-local-llm-model").value = data.local_llm_model || "";
    }

    if (document.getElementById("cfg-capture-dir")) {
      document.getElementById("cfg-capture-dir").value = data.default_capture_dir || "captures";
    }
    if (document.getElementById("cfg-save-on-microscope")) {
      document.getElementById("cfg-save-on-microscope").checked = !!data.save_on_microscope;
    }

    const savedDefault = data.default_gemini_model || "gemini-4-hydrogen";
    const resolvedModel = SUPPORTED_MODELS.includes(savedDefault)
      ? savedDefault
      : (isLocalModelId(savedDefault) ? toLocalSelectValue(savedDefault) : "gemini-4-hydrogen");

    currentModel = resolvedModel;
    rebuildModelDropdowns(resolvedModel, resolvedModel);
    updateModelBadge(resolvedModel);

    currentMicroscopeBaseUrl = data.base_url || "http://microscope.local:5000";
    currentMicroscopeMockMode = !!data.mock_mode;
    initCameraFeed();

    if (data.google_genai_use_vertexai) {
      setAuthMode("vertex");
    } else {
      setAuthMode("studio");
    }

    // Automatically detect models served by the local endpoint, load captures, and verify Gemini credentials
    detectLocalModels(false);
    loadCapturedImages(true);
    verifyCredentials(false);
  } catch (err) {
    console.error("Failed to load settings:", err);
  }
}

function setAuthMode(mode) {
  currentAuthMode = mode;
  const studioBtn = document.getElementById("auth-mode-studio-btn");
  const vertexBtn = document.getElementById("auth-mode-vertex-btn");
  const studioSec = document.getElementById("section-studio");
  const vertexSec = document.getElementById("section-vertex");

  if (mode === "studio") {
    studioBtn.className = "px-3 py-1 rounded-lg font-medium bg-teal-500/20 text-teal-300 border border-teal-500/30 transition";
    vertexBtn.className = "px-3 py-1 rounded-lg font-medium text-slate-400 hover:text-slate-200 transition";
    studioSec.classList.remove("hidden");
    vertexSec.classList.add("hidden");
  } else {
    vertexBtn.className = "px-3 py-1 rounded-lg font-medium bg-teal-500/20 text-teal-300 border border-teal-500/30 transition";
    studioBtn.className = "px-3 py-1 rounded-lg font-medium text-slate-400 hover:text-slate-200 transition";
    studioSec.classList.add("hidden");
    vertexSec.classList.remove("hidden");
    document.getElementById("cfg-use-vertex").checked = true;
  }
}

function togglePasswordVisibility(inputId) {
  const input = document.getElementById(inputId);
  if (input.type === "password") {
    input.type = "text";
  } else {
    input.type = "password";
  }
}

function onApiKeyInput() {
  const input = document.getElementById("cfg-api-key");
  if (input && input.value.trim()) {
    clearSavedApiKey = false;
  }
}

function markClearSavedApiKey() {
  clearSavedApiKey = true;
  const input = document.getElementById("cfg-api-key");
  const statusEl = document.getElementById("saved-api-key-status");
  const clearBtn = document.getElementById("clear-api-key-btn");
  if (input) {
    input.value = "";
    input.placeholder = "Saved key will be removed when you click Save Configuration";
  }
  if (statusEl) {
    statusEl.textContent = "Pending removal on Save";
    statusEl.classList.remove("hidden");
  }
  if (clearBtn) {
    clearBtn.classList.add("hidden");
  }
}

async function handleSettingsSave(e) {
  e.preventDefault();
  const btn = document.getElementById("save-settings-btn");
  const toast = document.getElementById("save-settings-toast");
  btn.disabled = true;

  const typedApiKey = document.getElementById("cfg-api-key").value.trim();
  const payload = {
    base_url: document.getElementById("cfg-base-url").value.trim(),
    timeout_seconds: 10.0,
    action_timeout_seconds: 120.0,
    mock_mode: document.getElementById("cfg-mock-mode").checked,
    google_api_key: typedApiKey || null,
    clear_google_api_key: !typedApiKey && clearSavedApiKey,
    google_genai_use_vertexai: document.getElementById("cfg-use-vertex").checked,
    google_cloud_project: document.getElementById("cfg-vertex-project").value.trim() || null,
    google_cloud_location: document.getElementById("cfg-vertex-location").value.trim() || "global",
    google_application_credentials: document.getElementById("cfg-vertex-creds").value.trim() || null,
    local_llm_base_url: document.getElementById("cfg-local-llm-url") ? (document.getElementById("cfg-local-llm-url").value.trim() || "http://127.0.0.1:1234") : "http://127.0.0.1:1234",
    local_llm_model: document.getElementById("cfg-local-llm-model") ? (document.getElementById("cfg-local-llm-model").value.trim() || null) : null,
    default_gemini_model: document.getElementById("cfg-default-model").value,
    default_capture_dir: document.getElementById("cfg-capture-dir") ? (document.getElementById("cfg-capture-dir").value.trim() || "captures") : "captures",
    save_on_microscope: document.getElementById("cfg-save-on-microscope") ? document.getElementById("cfg-save-on-microscope").checked : false,
  };

  try {
    const res = await fetch("/api/env", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const result = await res.json();

    toast.textContent = "✓ Settings successfully saved to .env!";
    toast.classList.remove("hidden");
    setTimeout(() => toast.classList.add("hidden"), 4000);

    await loadSettings();
    refreshMicroscopeState();
  } catch (err) {
    alert("Failed to save settings: " + err.message);
  } finally {
    btn.disabled = false;
  }
}

async function verifyCredentials(manual = true) {
  const resultSpan = document.getElementById("verify-creds-result");
  const btn = document.getElementById("verify-creds-btn");
  const credsBadge = document.getElementById("badge-creds");
  const credsDot = document.getElementById("badge-creds-dot");
  const credsText = document.getElementById("badge-creds-text");

  if (manual && btn) {
    btn.disabled = true;
    if (resultSpan) resultSpan.innerHTML = '<span class="text-amber-400">Verifying Gemini API credentials...</span>';
  }

  const payload = {
    google_api_key: document.getElementById("cfg-api-key") ? document.getElementById("cfg-api-key").value.trim() : null,
    google_genai_use_vertexai: document.getElementById("cfg-use-vertex") ? document.getElementById("cfg-use-vertex").checked : false,
    google_cloud_project: document.getElementById("cfg-vertex-project") ? document.getElementById("cfg-vertex-project").value.trim() : null,
    google_cloud_location: document.getElementById("cfg-vertex-location") ? document.getElementById("cfg-vertex-location").value.trim() : "global",
    google_application_credentials: document.getElementById("cfg-vertex-creds") ? document.getElementById("cfg-vertex-creds").value.trim() : null,
    model: (!isLocalModelId(currentModel) && currentModel) ? currentModel : "gemini-4-hydrogen",
  };

  try {
    const res = await fetch("/api/env/verify-credentials", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();

    lastGeminiCredsValid = !!data.valid;
    refreshAuthStatusBadge();

    if (data.valid) {
      if (resultSpan) {
        resultSpan.innerHTML = `<span class="text-emerald-400 font-medium">✓ ${escapeHtml(data.message)}</span>`;
      }
    } else {
      if (resultSpan) {
        resultSpan.innerHTML = `<span class="text-rose-400 font-medium">✕ ${escapeHtml(data.message || data.error || "Verification failed")}</span>`;
      }
    }
    return data.valid;
  } catch (err) {
    lastGeminiCredsValid = false;
    refreshAuthStatusBadge();
    if (resultSpan) {
      resultSpan.innerHTML = `<span class="text-rose-400">✕ Error: ${escapeHtml(err.message)}</span>`;
    }
    return false;
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function testConnection() {
  const resultSpan = document.getElementById("test-conn-result");
  const urlInput = document.getElementById("cfg-base-url");
  const mockInput = document.getElementById("cfg-mock-mode");
  const formUrl = urlInput ? urlInput.value.trim() : "";
  const formMock = mockInput ? !!mockInput.checked : false;

  resultSpan.innerHTML = `<span class="text-amber-400">Pinging ${formMock ? "mock simulator" : "microscope hardware"}...</span>`;

  try {
    const res = await fetch("/api/env/test-connection", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        base_url: formUrl || null,
        mock_mode: formMock,
      }),
    });
    const data = await res.json();

    if (data.online) {
      const unsavedHint =
        (formMock !== currentMicroscopeMockMode ||
          (formUrl && formUrl.replace(/\/+$/, "") !== (currentMicroscopeBaseUrl || "").replace(/\/+$/, "")))
          ? ' — click "Save Configuration to .env" below to apply'
          : "";
      resultSpan.innerHTML = `<span class="text-emerald-400 font-medium">✓ Online (${escapeHtml(data.title)} — ${escapeHtml(data.version)}, ${escapeHtml(data.latency_ms)}ms)${escapeHtml(unsavedHint)}</span>`;
    } else {
      resultSpan.innerHTML = `<span class="text-rose-400 font-medium">✕ Offline: ${escapeHtml(data.error || "Cannot reach host")} (${escapeHtml(data.latency_ms)}ms)</span>`;
    }
  } catch (err) {
    resultSpan.innerHTML = `<span class="text-rose-400">✕ Error: ${escapeHtml(err.message)}</span>`;
  }
}

// --- Microscope Hardware State & Viewport ---

async function refreshMicroscopeState(silent = false) {
  try {
    const res = await fetch("/api/microscope/state");
    const data = await res.json();

    const badge = document.getElementById("badge-microscope");
    const banner = document.getElementById("chat-hardware-banner");

    if (data.status === "connected") {
      badge.className = "flex items-center space-x-2 px-3 py-1.5 rounded-full text-xs font-medium bg-emerald-950/70 border border-emerald-700/60 text-emerald-300";
      badge.innerHTML = '<span class="w-2 h-2 rounded-full bg-emerald-400"></span><span>Microscope: Online</span>';
      if (banner) banner.classList.add("hidden");

      document.getElementById("pos-x").textContent = data.position.x;
      document.getElementById("pos-y").textContent = data.position.y;
      document.getElementById("pos-z").textContent = data.position.z;

      if (data.sharpness !== null && data.sharpness !== undefined) {
        document.getElementById("sharpness-value").textContent = data.sharpness.toFixed(1);
        const pct = Math.min(100, Math.max(0, data.sharpness));
        document.getElementById("sharpness-bar").style.width = pct + "%";
      }

      // Sync self-test status card if diagnostic routine has already been run
      syncLatestSelfTestCard();
    } else {
      badge.className = "flex items-center space-x-2 px-3 py-1.5 rounded-full text-xs font-medium bg-slate-800/90 border border-slate-700 text-slate-300";
      badge.innerHTML = '<span class="w-2 h-2 rounded-full bg-amber-400"></span><span>Microscope: Offline (Chat Enabled)</span>';
      if (banner) banner.classList.remove("hidden");
    }
  } catch (err) {
    if (!silent) console.error("Error refreshing microscope state:", err);
  }
}

function toggleReadinessFold(forceState) {
  const body = document.getElementById("self-test-body");
  const chevron = document.getElementById("self-test-chevron");
  if (!body) return;

  const willBeFolded = typeof forceState === "boolean" ? forceState : !body.classList.contains("hidden");

  if (willBeFolded) {
    body.classList.add("hidden");
    if (chevron) chevron.classList.remove("rotate-180");
  } else {
    body.classList.remove("hidden");
    if (chevron) chevron.classList.add("rotate-180");
  }
}

function renderSelfTestCard(data) {
  if (!data) return;
  const scoreBadge = document.getElementById("self-test-score");
  const checklist = document.getElementById("self-test-checklist");
  const summary = document.getElementById("self-test-summary");

  if (scoreBadge) {
    if (data.ready) {
      scoreBadge.className = "text-[10px] bg-emerald-950/80 border border-emerald-700/50 text-emerald-300 px-2 py-0.5 rounded-full font-mono";
      scoreBadge.textContent = `${data.score} Passed (${data.total_latency_ms}ms)`;
    } else {
      scoreBadge.className = "text-[10px] bg-rose-950/80 border border-rose-700/50 text-rose-300 px-2 py-0.5 rounded-full font-mono";
      scoreBadge.textContent = `${data.score} Passed (Warnings)`;
    }
  }

  if (summary) {
    summary.innerHTML = `<span class="${data.ready ? 'text-emerald-400' : 'text-amber-400'} font-medium">✓ ${escapeHtml(data.message)}</span>`;
  }

  if (checklist && data.checks) {
    checklist.innerHTML = data.checks
      .map(
        c => `
        <div class="flex items-start space-x-1.5 leading-snug">
          <span>${c.passed ? "✅" : "❌"}</span>
          <span class="text-slate-200 font-semibold">${escapeHtml(c.name)}:</span>
          <span class="text-slate-400">${escapeHtml(c.details)}</span>
          <span class="text-slate-500 text-[10px]">(${escapeHtml(c.latency_ms)}ms)</span>
        </div>
      `
      )
      .join("");
  }
}

async function syncLatestSelfTestCard() {
  try {
    const res = await fetch("/api/microscope/self-test");
    const data = await res.json();
    if (data.has_run && data.latest) {
      renderSelfTestCard(data.latest);
    }
  } catch (err) {
    // silent
  }
}

async function runMicroscopeSelfTest(automatic = false) {
  if (isSelfTesting) return;
  isSelfTesting = true;

  const btn = document.getElementById("btn-self-test");
  const spinner = document.getElementById("self-test-spinner");
  const scoreBadge = document.getElementById("self-test-score");
  const checklist = document.getElementById("self-test-checklist");
  const summary = document.getElementById("self-test-summary");

  if (btn) btn.disabled = true;
  if (spinner) spinner.classList.add("animate-spin");
  toggleReadinessFold(false);
  if (scoreBadge) {
    scoreBadge.className = "text-[10px] bg-amber-950/80 border border-amber-700/50 text-amber-300 px-2 py-0.5 rounded-full font-mono animate-pulse";
    scoreBadge.textContent = "Testing...";
  }
  if (summary) {
    summary.innerHTML = `<span class="text-amber-400">⏳ Testing controller, camera, stage (±1000 steps), and optics...</span>`;
  }
  if (checklist) {
    checklist.innerHTML = "";
  }

  try {
    const res = await fetch("/api/microscope/self-test", { method: "POST" });
    const data = await res.json();

    renderSelfTestCard(data);

    // Append notification card in AI Operator Chat
    const messagesContainer = document.getElementById("chat-messages");
    if (messagesContainer) {
      const selfTestHtml = `
        <div class="flex space-x-3 max-w-full">
          <div class="w-8 h-8 rounded-lg bg-emerald-500/20 border border-emerald-500/30 flex items-center justify-center shrink-0">
            <i data-lucide="check-check" class="w-4 h-4 text-emerald-400"></i>
          </div>
          <div class="bg-slate-900 border border-emerald-700/40 rounded-2xl rounded-tl-sm px-4 py-3 max-w-[85%] lg:max-w-2xl text-sm leading-relaxed shadow-sm min-w-0 overflow-hidden break-words">
            <div class="flex items-center justify-between mb-1">
              <span class="font-medium text-emerald-400 text-xs">Microscope Readiness Self-Test (${automatic ? "Session Startup" : "Manual Check"})</span>
              <span class="text-[10px] text-emerald-300 font-mono bg-emerald-950/80 px-2 py-0.5 rounded-full border border-emerald-700/50">${escapeHtml(data.score)} Passed</span>
            </div>
            <p class="text-slate-200 text-xs break-words">${escapeHtml(data.message)}</p>
            <div class="mt-2.5 space-y-1 text-[11px] font-mono text-slate-300 bg-slate-950/80 p-2.5 rounded-xl border border-slate-800 break-words break-all">
              ${data.checks.map(c => `<div class="break-words break-all">${c.passed ? "✅" : "❌"} <strong class="text-slate-200">${escapeHtml(c.name)}</strong>: ${escapeHtml(c.details)} <span class="text-slate-500">(${escapeHtml(c.latency_ms)}ms)</span></div>`).join("")}
            </div>
          </div>
        </div>
      `;
      messagesContainer.insertAdjacentHTML("beforeend", selfTestHtml);
      messagesContainer.scrollTop = messagesContainer.scrollHeight;
      if (window.lucide) window.lucide.createIcons();
    }

    refreshMicroscopeState(true);
    refreshSnapshot();
  } catch (err) {
    if (scoreBadge) {
      scoreBadge.className = "text-[10px] bg-rose-950/80 border border-rose-700/50 text-rose-300 px-2 py-0.5 rounded-full font-mono";
      scoreBadge.textContent = "Self-Test Error";
    }
    if (checklist) {
      checklist.innerHTML = `<div class="text-rose-400">Error running self-test: ${escapeHtml(err.message)}</div>`;
    }
  } finally {
    isSelfTesting = false;
    const curBtn = document.getElementById("btn-self-test");
    const curSpinner = document.getElementById("self-test-spinner");
    const curIcon = document.getElementById("self-test-icon");
    if (curBtn) curBtn.disabled = false;
    if (curSpinner) curSpinner.classList.remove("animate-spin");
    if (curIcon) curIcon.classList.remove("animate-spin");
  }
}

let currentMicroscopeBaseUrl = "http://microscope.local:5000";
let currentMicroscopeMockMode = false;
let cameraMode = "stream"; // "stream" | "snapshot"
let streamFallbackToProxy = false;
let streamReconnectTimer = null;

function getStreamUrl() {
  if (currentMicroscopeMockMode || streamFallbackToProxy) {
    return "/api/microscope/stream?t=" + Date.now();
  }
  const base = (currentMicroscopeBaseUrl || "http://microscope.local:5000").replace(/\/+$/, "");
  return `${base}/api/v2/streams/mjpeg`;
}

function initCameraFeed() {
  const img = document.getElementById("live-snapshot-img");
  if (!img) return;

  if (cameraMode === "stream") {
    img.src = getStreamUrl();
  } else {
    img.src = "/api/microscope/snapshot?t=" + Date.now();
  }
}

function setCameraMode(mode) {
  cameraMode = mode;
  const streamBtn = document.getElementById("cam-mode-stream");
  const snapBtn = document.getElementById("cam-mode-snapshot");
  const dot = document.getElementById("stream-live-dot");
  const label = document.getElementById("stream-mode-label");
  const img = document.getElementById("live-snapshot-img");

  if (mode === "stream") {
    if (streamBtn) streamBtn.className = "px-2 py-0.5 rounded text-[10px] font-medium bg-teal-500/20 text-teal-300 border border-teal-500/30 transition";
    if (snapBtn) snapBtn.className = "px-2 py-0.5 rounded text-[10px] font-medium text-slate-400 hover:text-slate-200 transition";
    if (dot) dot.classList.remove("hidden");
    if (label) label.textContent = streamFallbackToProxy ? "MJPEG Stream (Proxy)" : "MJPEG Live Stream";
    if (img) {
      streamFallbackToProxy = false;
      img.src = getStreamUrl();
    }
  } else {
    if (streamBtn) streamBtn.className = "px-2 py-0.5 rounded text-[10px] font-medium text-slate-400 hover:text-slate-200 transition";
    if (snapBtn) snapBtn.className = "px-2 py-0.5 rounded text-[10px] font-medium bg-teal-500/20 text-teal-300 border border-teal-500/30 transition";
    if (dot) dot.classList.add("hidden");
    if (label) label.textContent = "JPEG Snapshot";
    if (img) img.src = "/api/microscope/snapshot?t=" + Date.now();
  }
}

function handleStreamRefresh() {
  const spinner = document.getElementById("snap-refresh-spinner");
  if (spinner) spinner.classList.add("animate-spin");

  const img = document.getElementById("live-snapshot-img");
  if (img) {
    if (cameraMode === "stream") {
      streamFallbackToProxy = false;
      img.src = getStreamUrl();
    } else {
      img.src = "/api/microscope/snapshot?t=" + Date.now();
    }
  }

  setTimeout(() => {
    const curSpinner = document.getElementById("snap-refresh-spinner");
    if (curSpinner) curSpinner.classList.remove("animate-spin");
  }, 600);
}

function onStreamError() {
  if (cameraMode !== "stream") return;
  const img = document.getElementById("live-snapshot-img");
  if (!img) return;

  // If direct stream fails (e.g. cross-network access), try proxy
  if (!streamFallbackToProxy) {
    console.warn("Direct hardware stream failed, falling back to server proxy /api/microscope/stream...");
    streamFallbackToProxy = true;
    const label = document.getElementById("stream-mode-label");
    if (label) label.textContent = "MJPEG Stream (Proxy)";
    img.src = getStreamUrl();
    return;
  }

  // If proxy also fails, show reconnect banner and retry after 2.5s
  const banner = document.getElementById("stream-reconnecting-banner");
  if (banner) banner.classList.remove("hidden");

  if (streamReconnectTimer) clearTimeout(streamReconnectTimer);
  streamReconnectTimer = setTimeout(() => {
    streamFallbackToProxy = false;
    initCameraFeed();
  }, 2500);
}

function onStreamLoaded() {
  const banner = document.getElementById("stream-reconnecting-banner");
  if (banner) banner.classList.add("hidden");
  if (streamReconnectTimer) {
    clearTimeout(streamReconnectTimer);
    streamReconnectTimer = null;
  }
}

function refreshSnapshot() {
  if (cameraMode === "snapshot") {
    handleStreamRefresh();
  }
}

let currentJogStep = 5000;

function setJogStep(step) {
  currentJogStep = step;
  [100, 1000, 5000, 20000].forEach((s) => {
    const btn = document.getElementById(`jog-step-${s}`);
    if (btn) {
      if (s === step) {
        btn.className = "px-2 py-0.5 rounded-lg text-[10px] font-mono transition bg-teal-500/20 text-teal-300 border border-teal-500/30";
      } else {
        btn.className = "px-2 py-0.5 rounded-lg text-[10px] font-mono transition text-slate-400 hover:text-slate-200";
      }
    }
  });
}

async function jogDirection(dir) {
  let dx = 0, dy = 0, dz = 0;
  if (dir === "up") dy = currentJogStep;
  else if (dir === "down") dy = -currentJogStep;
  else if (dir === "left") dx = -currentJogStep;
  else if (dir === "right") dx = currentJogStep;
  else if (dir === "zup") dz = Math.max(10, Math.round(currentJogStep / 5));
  else if (dir === "zdown") dz = -Math.max(10, Math.round(currentJogStep / 5));
  await jogMove(dx, dy, dz);
}

async function jogMove(dx, dy, dz) {
  try {
    const res = await fetch("/api/microscope/action", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "move", params: { x: dx, y: dy, z: dz, absolute: false } }),
    });
    const data = await res.json();
    if (data.position) {
      document.getElementById("pos-x").textContent = data.position.x;
      document.getElementById("pos-y").textContent = data.position.y;
      document.getElementById("pos-z").textContent = data.position.z;
    }
    if (cameraMode === "snapshot") {
      refreshSnapshot();
    }
  } catch (err) {
    console.error("Jog move error:", err);
  }
}

async function quickAction(actionName) {
  try {
    const res = await fetch("/api/microscope/action", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: actionName }),
    });
    const data = await res.json();
    refreshMicroscopeState();
    if (cameraMode === "snapshot") {
      refreshSnapshot();
    }
    if (actionName === "capture") {
      loadCapturedImages(false);
    }
  } catch (err) {
    console.error("Quick action error:", err);
  }
}

// --- MCP Server Management ---

async function refreshMCPStatus(silent = false) {
  try {
    const res = await fetch("/api/mcp/status");
    const data = await res.json();

    const badgeDot = document.getElementById("badge-mcp-dot");
    const badgeText = document.getElementById("badge-mcp-text");
    const statusText = document.getElementById("mcp-status-text");
    const transportText = document.getElementById("mcp-transport-text");
    const portText = document.getElementById("mcp-port-text");
    const uptimeText = document.getElementById("mcp-uptime-text");
    const logsPre = document.getElementById("mcp-logs-pre");

    transportText.textContent = data.transport ? data.transport.toUpperCase() : "SSE";
    portText.textContent = data.port || 8000;
    uptimeText.textContent = data.uptime_seconds ? `${data.uptime_seconds}s` : "0s";

    if (data.running) {
      badgeDot.className = "w-2 h-2 rounded-full bg-emerald-400 animate-pulse";
      badgeText.textContent = `MCP: Running (:${data.port})`;
      statusText.innerHTML = `<span class="text-emerald-400 font-semibold">Running (PID ${escapeHtml(data.pid)})</span>`;
      document.getElementById("mcp-start-btn").disabled = true;
      document.getElementById("mcp-stop-btn").disabled = false;
    } else {
      badgeDot.className = "w-2 h-2 rounded-full bg-slate-500";
      badgeText.textContent = "MCP: Stopped";
      statusText.innerHTML = '<span class="text-slate-400">Stopped</span>';
      document.getElementById("mcp-start-btn").disabled = false;
      document.getElementById("mcp-stop-btn").disabled = true;
    }

    if (data.logs && data.logs.length > 0) {
      logsPre.textContent = data.logs.join("\n");
      logsPre.scrollTop = logsPre.scrollHeight;
    }
  } catch (err) {
    if (!silent) console.error("Error refreshing MCP status:", err);
  }
}

async function startMCPServer() {
  const btn = document.getElementById("mcp-start-btn");
  btn.disabled = true;
  try {
    await fetch("/api/mcp/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ transport: "sse", port: 8000 }),
    });
    setTimeout(refreshMCPStatus, 600);
  } catch (err) {
    alert("Failed to start MCP server: " + err.message);
  } finally {
    btn.disabled = false;
  }
}

async function stopMCPServer() {
  const btn = document.getElementById("mcp-stop-btn");
  btn.disabled = true;
  try {
    await fetch("/api/mcp/stop", { method: "POST" });
    setTimeout(refreshMCPStatus, 600);
  } catch (err) {
    alert("Failed to stop MCP server: " + err.message);
  } finally {
    btn.disabled = false;
  }
}

async function loadMCPTools() {
  const container = document.getElementById("mcp-tools-container");
  try {
    const res = await fetch("/api/mcp/tools");
    const tools = await res.json();

    if (!tools || tools.length === 0) {
      container.innerHTML = '<div class="text-slate-500">No tools found.</div>';
      return;
    }

    container.innerHTML = tools
      .map(
        t => `
        <div class="p-3 bg-slate-950 rounded-xl border border-slate-800/80 hover:border-slate-700 transition">
          <div class="font-mono text-teal-400 font-semibold text-xs flex items-center space-x-1.5">
            <span>⚙️</span>
            <span>${escapeHtml(t.name)}</span>
          </div>
          <div class="text-slate-400 text-[11px] mt-1 leading-relaxed">${escapeHtml(t.description || "Microscope tool.")}</div>
        </div>
      `
      )
      .join("");
  } catch (err) {
    container.innerHTML = `<div class="text-rose-400">Error loading tools: ${escapeHtml(err.message)}</div>`;
  }
}

// --- Agent Console & Chat ---

const AGENT_AUTHOR_LABELS = {
  microscope_operator: "OpenFlexure AI Operator",
  medical_assistant: "Medical & Histology Assistant",
  scanner_specialist: "Automated Scanner Specialist",
};

function getAgentAuthorLabel(author) {
  return AGENT_AUTHOR_LABELS[author] || "OpenFlexure AI Operator";
}

function onModelChange(val) {
  currentModel = val;
  updateModelBadge(val);
  refreshAuthStatusBadge();
}

function updateModelBadge(modelName) {
  const badgeText = document.getElementById("badge-model-text");
  if (!badgeText) return;
  if (modelName === "gemini-3.8-flash") {
    badgeText.textContent = "Gemini 3.8 Flash";
  } else if (modelName === "gemini-4-hydrogen") {
    badgeText.textContent = "Gemini 4 Hydrogen";
  } else if (isLocalModelId(modelName)) {
    const rawId = stripLocalModelPrefix(modelName);
    const match = detectedLocalModels.find((m) => m.id === rawId || m.select_value === modelName);
    badgeText.textContent = match ? `Local: ${match.display_name}` : `Local: ${rawId}`;
  } else {
    badgeText.textContent = modelName;
  }
}

function sendQuickPrompt(promptText) {
  document.getElementById("chat-input").value = promptText;
  handleChatSubmit(new Event("submit"));
}

function triggerReadinessTestFromChat() {
  const input = document.getElementById("chat-input");
  if (!input) return;
  input.value = "Please run the microscope self-test routine now and describe the tests status in detail.";
  handleChatSubmit(new Event("submit"));
}

function clearChat() {
  currentSessionId = "session_" + Date.now();
  const container = document.getElementById("chat-messages");
  container.innerHTML = `
    <div class="flex space-x-3 max-w-full">
      <div class="w-8 h-8 rounded-lg bg-teal-500/20 border border-teal-500/30 flex items-center justify-center shrink-0">
        <i data-lucide="bot" class="w-4 h-4 text-teal-400"></i>
      </div>
      <div class="bg-slate-900 border border-slate-800 rounded-2xl rounded-tl-sm px-4 py-3 max-w-[85%] lg:max-w-2xl text-sm leading-relaxed shadow-sm min-w-0 overflow-hidden break-words">
        <p class="font-medium text-teal-400 mb-1">OpenFlexure AI Multi-Agent Team</p>
        <p class="text-slate-300">New session started with our 3-agent team: <strong>Microscope Operator</strong>, <strong>Medical &amp; Histopathology Assistant</strong>, and <strong>Automated Scanner Specialist</strong>. Would you like me to run the readiness test routine?</p>
        <div class="mt-3 flex items-center space-x-2">
          <button type="button" onclick="triggerReadinessTestFromChat()" class="px-3 py-1.5 bg-teal-500/20 hover:bg-teal-500/30 text-teal-300 border border-teal-500/40 rounded-xl text-xs font-semibold flex items-center space-x-1.5 transition">
            <i data-lucide="play-circle" class="w-3.5 h-3.5 text-teal-400"></i>
            <span>Run Tests</span>
          </button>
          <span class="text-[11px] text-slate-400">or click <strong>Run Tests</strong> above.</span>
        </div>
      </div>
    </div>
  `;
  if (window.lucide) window.lucide.createIcons();
}

async function handleChatSubmit(e) {
  if (e) e.preventDefault();
  const input = document.getElementById("chat-input");
  const sendBtn = document.getElementById("chat-send-btn");
  const message = input.value.trim();
  if (!message) return;

  const messagesContainer = document.getElementById("chat-messages");

  // 1. Append User Message Bubble
  const userHtml = `
    <div class="flex justify-end space-x-3 max-w-full">
      <div class="bg-teal-600 text-slate-950 font-medium rounded-2xl rounded-tr-sm px-4 py-3 max-w-[85%] lg:max-w-2xl text-sm leading-relaxed shadow-sm min-w-0 break-words whitespace-pre-wrap">${escapeHtml(message)}</div>
    </div>
  `;
  messagesContainer.insertAdjacentHTML("beforeend", userHtml);
  input.value = "";
  messagesContainer.scrollTop = messagesContainer.scrollHeight;

  // 2. Loading Placeholder
  const loadingId = "msg-" + Date.now();
  const loadingHtml = `
    <div id="${loadingId}" class="flex space-x-3 max-w-full">
      <div class="w-8 h-8 rounded-lg bg-teal-500/20 border border-teal-500/30 flex items-center justify-center shrink-0">
        <i data-lucide="bot" class="w-4 h-4 text-teal-400"></i>
      </div>
      <div class="bg-slate-900 border border-slate-800 rounded-2xl rounded-tl-sm px-4 py-3 text-sm text-slate-400 flex items-center space-x-2 min-w-0">
        <span class="w-2 h-2 rounded-full bg-teal-400 animate-ping"></span>
        <span>Operator reasoning and executing tools...</span>
      </div>
    </div>
  `;
  messagesContainer.insertAdjacentHTML("beforeend", loadingHtml);
  messagesContainer.scrollTop = messagesContainer.scrollHeight;
  if (window.lucide) window.lucide.createIcons();

  sendBtn.disabled = true;

  try {
    const res = await fetch("/api/agent/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: message,
        model: currentModel,
        use_mcp: document.getElementById("agent-use-mcp").checked,
        session_id: currentSessionId,
      }),
    });
    const data = await res.json();

    // Replace Loading Placeholder with Agent Response
    const loadingEl = document.getElementById(loadingId);

    let toolCallsHtml = "";
    if (data.tool_calls && data.tool_calls.length > 0) {
      toolCallsHtml = `
        <div class="my-2.5 p-3 rounded-xl bg-slate-950/90 border border-slate-800 text-xs font-mono space-y-2 overflow-hidden break-words break-all">
          <div class="text-[10px] uppercase text-teal-400 font-bold tracking-wider">Executed Tool Calls:</div>
          ${data.tool_calls.map(tc => {
            const isCall = tc.type === "call";
            const payload = tc.args || tc.response || {};
            const payloadStr = JSON.stringify(payload, null, 2);
            const isLarge = payloadStr.length > 80;
            if (isLarge) {
              return `
                <details class="group bg-slate-900/60 rounded-lg p-2 border border-slate-800/80">
                  <summary class="cursor-pointer text-amber-400 hover:text-amber-300 font-semibold flex items-center justify-between select-none">
                    <span class="flex items-center space-x-1.5 break-all">
                      <span>${isCall ? "→ Call:" : "← Result:"}</span>
                      <span class="text-teal-300">${escapeHtml(tc.name)}</span>
                    </span>
                    <span class="text-[10px] text-slate-500 font-normal group-open:hidden">▶ view details</span>
                    <span class="text-[10px] text-slate-500 font-normal hidden group-open:inline">▼ hide</span>
                  </summary>
                  <pre class="mt-2 p-2 bg-slate-950 rounded text-[10px] text-slate-300 overflow-x-auto whitespace-pre-wrap break-all border border-slate-800 leading-normal">${escapeHtml(payloadStr)}</pre>
                </details>
              `;
            }
            return `
              <div class="break-words break-all text-[11px] leading-relaxed">
                <span class="${isCall ? 'text-amber-400' : 'text-emerald-400'} font-semibold">${isCall ? '→' : '←'} ${escapeHtml(tc.name)}</span>
                <span class="text-slate-400 font-mono">(${escapeHtml(JSON.stringify(payload))})</span>
              </div>
            `;
          }).join("")}
        </div>
      `;
    }

    let inlineImagesHtml = "";
    if (data.tool_calls && data.tool_calls.length > 0) {
      const seenImageUrls = new Set();
      const imageCards = [];
      for (const tc of data.tool_calls) {
        if (tc.type !== "response" || !tc.response) continue;
        const previewUrl = tc.response.preview_url ? String(tc.response.preview_url) : "";
        const gPath = tc.response.gallery_path ? String(tc.response.gallery_path) : "";
        const imgUrl = previewUrl || (gPath ? `/api/captures/file?path=${encodeURIComponent(gPath)}` : "");
        if (!imgUrl || seenImageUrls.has(imgUrl)) continue;
        seenImageUrls.add(imgUrl);
        const countBadge = typeof tc.response.count === "number"
          ? `<span class="px-2 py-0.5 rounded-full bg-teal-500/20 border border-teal-500/40 text-teal-300 text-[10px] font-mono">${tc.response.count} detected (${escapeHtml(tc.response.prompt || "object")})</span>`
          : "";
        const saveBtn = (tc.response.preview_id && !tc.response.saved_locally)
          ? `<button type="button" data-preview-id="${escapeHtml(tc.response.preview_id)}" onclick="saveSegmentedPreview(this.dataset.previewId, this)" class="px-2.5 py-1 rounded-lg bg-teal-500 hover:bg-teal-400 text-slate-950 text-[10px] font-semibold transition shrink-0">Save to Captures</button>`
          : "";
        const labelText = tc.response.filename || tc.response.suggested_filename || gPath || "Segmented Preview";
        imageCards.push(`
          <div class="my-2.5 rounded-xl overflow-hidden border border-slate-800 bg-slate-950/90">
            <div class="px-3 py-1.5 border-b border-slate-800 flex items-center justify-between gap-2 text-[11px]">
              <span class="font-mono text-slate-300 truncate">${escapeHtml(labelText)}</span>
              <div class="flex items-center gap-2 shrink-0">
                ${countBadge}
                ${saveBtn}
              </div>
            </div>
            <a href="${imgUrl}" target="_blank" rel="noopener" class="block bg-black">
              <img src="${imgUrl}" alt="Tool output image" class="max-h-72 w-full object-contain mx-auto" />
            </a>
          </div>
        `);
      }
      inlineImagesHtml = imageCards.join("");
    }

    const activeAuthorLabel = getAgentAuthorLabel(data.agent_author);
    const agentHtml = `
      <div class="flex space-x-3 max-w-full">
        <div class="w-8 h-8 rounded-lg bg-teal-500/20 border border-teal-500/30 flex items-center justify-center shrink-0">
          <i data-lucide="bot" class="w-4 h-4 text-teal-400"></i>
        </div>
        <div class="bg-slate-900 border border-slate-800 rounded-2xl rounded-tl-sm px-4 py-3 max-w-[85%] lg:max-w-2xl text-sm leading-relaxed shadow-sm min-w-0 overflow-hidden break-words">
          <div class="flex items-center justify-between mb-1">
            <span class="font-medium text-teal-400 text-xs">${escapeHtml(activeAuthorLabel)}</span>
            <span class="text-[10px] text-slate-500 font-mono">${escapeHtml(data.model_used || currentModel)}</span>
          </div>
          ${toolCallsHtml}
          ${inlineImagesHtml}
          <div class="markdown-content break-words">${formatMarkdown(data.response)}</div>
        </div>
      </div>
    `;

    if (loadingEl) loadingEl.outerHTML = agentHtml;
    refreshMicroscopeState();
    refreshSnapshot();
    syncLatestSelfTestCard();
    loadCapturedImages(false);
  } catch (err) {
    const loadingEl = document.getElementById(loadingId);
    if (loadingEl) {
      loadingEl.outerHTML = `
        <div class="flex space-x-3 max-w-full">
          <div class="w-8 h-8 rounded-lg bg-rose-500/20 border border-rose-500/30 flex items-center justify-center shrink-0">
            <i data-lucide="alert-triangle" class="w-4 h-4 text-rose-400"></i>
          </div>
          <div class="bg-rose-950/50 border border-rose-800/80 text-rose-200 rounded-2xl rounded-tl-sm px-4 py-3 text-sm min-w-0 break-words">
            Error contacting agent: ${escapeHtml(err.message)}
          </div>
        </div>
      `;
    }
  } finally {
    sendBtn.disabled = false;
    messagesContainer.scrollTop = messagesContainer.scrollHeight;
    if (window.lucide) window.lucide.createIcons();
  }
}

function formatMarkdown(text) {
  if (!text) return "";

  // 1. Primary path: full GitHub-Flavored Markdown via Marked.js + DOMPurify
  if (window.marked && typeof window.marked.parse === "function") {
    try {
      const rawHtml = window.marked.parse(String(text), {
        gfm: true,
        breaks: true,
      });
      if (window.DOMPurify && typeof window.DOMPurify.sanitize === "function") {
        return window.DOMPurify.sanitize(rawHtml, { USE_PROFILES: { html: true } });
      }
      return rawHtml;
    } catch (err) {
      console.warn("Marked parser failed, falling back to built-in Markdown parser:", err);
    }
  }

  // 2. Offline fallback parser (headings, fenced code blocks, lists, bold, italic, inline code, links)
  const codeBlocks = [];
  let src = String(text).replace(/\r\n/g, "\n");

  // Extract fenced code blocks ```lang ... ```
  src = src.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
    const idx = codeBlocks.length;
    codeBlocks.push(`<pre><code>${escapeHtml(code.replace(/\n$/, ""))}</code></pre>`);
    return `@@CODEBLOCK_${idx}@@`;
  });

  const formatInline = (line) => {
    let s = escapeHtml(line);
    s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/\*([^*]+)\*/g, "<em>$1</em>");
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    return s;
  };

  const lines = src.split("\n");
  const out = [];
  let inUl = false;
  let inOl = false;

  const closeLists = () => {
    if (inUl) {
      out.push("</ul>");
      inUl = false;
    }
    if (inOl) {
      out.push("</ol>");
      inOl = false;
    }
  };

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();

    if (/^@@CODEBLOCK_\d+@@$/.test(trimmed)) {
      closeLists();
      out.push(trimmed);
      continue;
    }

    if (!trimmed) {
      closeLists();
      continue;
    }

    if (/^(-{3,}|\*{3,})$/.test(trimmed)) {
      closeLists();
      out.push("<hr>");
      continue;
    }

    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      closeLists();
      const level = headingMatch[1].length;
      out.push(`<h${level}>${formatInline(headingMatch[2])}</h${level}>`);
      continue;
    }

    const quoteMatch = trimmed.match(/^>\s*(.+)$/);
    if (quoteMatch) {
      closeLists();
      out.push(`<blockquote><p>${formatInline(quoteMatch[1])}</p></blockquote>`);
      continue;
    }

    const ulMatch = trimmed.match(/^[*-]\s+(.+)$/);
    if (ulMatch) {
      if (inOl) {
        out.push("</ol>");
        inOl = false;
      }
      if (!inUl) {
        out.push("<ul>");
        inUl = true;
      }
      out.push(`<li>${formatInline(ulMatch[1])}</li>`);
      continue;
    }

    const olMatch = trimmed.match(/^\d+\.\s+(.+)$/);
    if (olMatch) {
      if (inUl) {
        out.push("</ul>");
        inUl = false;
      }
      if (!inOl) {
        out.push("<ol>");
        inOl = true;
      }
      out.push(`<li>${formatInline(olMatch[1])}</li>`);
      continue;
    }

    closeLists();
    out.push(`<p>${formatInline(rawLine)}</p>`);
  }

  closeLists();

  let html = out.join("\n");
  codeBlocks.forEach((blockHtml, idx) => {
    html = html.replace(`@@CODEBLOCK_${idx}@@`, blockHtml);
  });
  return html;
}

function escapeHtml(text) {
  if (!text) return "";
  const map = {
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#039;",
  };
  return String(text).replace(/[&<>"']/g, m => map[m]);
}

// --- Captured Images Browser & Full-Resolution Lightbox ---

function formatFileSize(bytes) {
  if (!Number.isFinite(bytes) || bytes < 1024) return `${bytes || 0} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatCaptureTimestamp(epochSeconds) {
  if (!epochSeconds) return "";
  try {
    const dt = new Date(epochSeconds * 1000);
    return dt.toLocaleString([], {
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch (_) {
    return "";
  }
}

function toggleCapturesFold() {
  capturesFolded = !capturesFolded;
  const body = document.getElementById("captured-images-body");
  const chevron = document.getElementById("captures-chevron");
  if (!body) return;
  if (capturesFolded) {
    body.classList.add("hidden");
    if (chevron) chevron.style.transform = "rotate(180deg)";
  } else {
    body.classList.remove("hidden");
    if (chevron) chevron.style.transform = "rotate(0deg)";
  }
}

function getFilteredCaptures() {
  if (!selectedCaptureTagFilter) return capturedImagesList;
  return capturedImagesList.filter(
    (item) => Array.isArray(item.tags) && item.tags.includes(selectedCaptureTagFilter)
  );
}

function setCaptureTagFilter(tag) {
  selectedCaptureTagFilter = tag || null;
  renderCapturedImagesGrid();
}

async function loadCapturedImages(silent = false) {
  const folderBadge = document.getElementById("captures-folder-badge");
  const countBadge = document.getElementById("captures-count-badge");
  const refreshSpinner = document.getElementById("captures-refresh-spinner");

  if (!silent && refreshSpinner) {
    refreshSpinner.classList.add("animate-spin");
  }

  try {
    const res = await fetch("/api/captures/local", { cache: "no-store" });
    if (!res.ok) {
      const grid = document.getElementById("captures-grid");
      if (grid && (!silent || lastCapturesFingerprint === "")) {
        const msg =
          res.status === 404
            ? "New backend API routes detected — please restart the OpenFlexure UI server in your terminal to activate the Captured Images browser."
            : `Unable to load captured images (HTTP ${res.status}).`;
        grid.innerHTML = `
          <div class="col-span-full py-5 px-4 text-center rounded-xl bg-amber-950/40 border border-amber-700/50 text-xs text-amber-200 leading-relaxed">
            ${escapeHtml(msg)}
          </div>
        `;
      }
      return;
    }
    const data = await res.json();

    const folderText = data.folder || "captures";
    if (folderBadge) {
      folderBadge.textContent = folderText;
      folderBadge.title = data.folder_resolved || folderText;
    }

    const total = Number(data.count || 0);
    if (countBadge) {
      countBadge.textContent = `${total} image${total === 1 ? "" : "s"}`;
    }

    const fingerprint = JSON.stringify({
      folder: data.folder_resolved,
      items: (data.captures || []).map((c) => [c.path, c.modified_at, c.tags, c.notes || ""]),
    });

    if (silent && fingerprint === lastCapturesFingerprint) {
      return;
    }

    lastCapturesFingerprint = fingerprint;
    capturedImagesList = Array.isArray(data.captures) ? data.captures : [];
    allCaptureTags = Array.isArray(data.all_tags) ? data.all_tags : [];

    if (selectedCaptureTagFilter && !allCaptureTags.includes(selectedCaptureTagFilter)) {
      selectedCaptureTagFilter = null;
    }

    if (selectedCapturePath && !capturedImagesList.some((c) => c.path === selectedCapturePath)) {
      selectedCapturePath = null;
      captureNotesDirty = false;
    }

    renderCapturedImagesGrid();
    syncCaptureNotesPanel(false);
  } catch (err) {
    const grid = document.getElementById("captures-grid");
    if (grid && lastCapturesFingerprint === "") {
      grid.innerHTML = `
        <div class="col-span-full py-5 px-4 text-center rounded-xl bg-rose-950/40 border border-rose-800/60 text-xs text-rose-300">
          Failed to load captured images: ${escapeHtml(err.message)}
        </div>
      `;
    }
    if (!silent) {
      console.error("Failed to load captured images:", err);
    }
  } finally {
    if (!silent) {
      setTimeout(() => {
        const curSpinner = document.getElementById("captures-refresh-spinner");
        const curIcon = document.getElementById("captures-refresh-icon");
        if (curSpinner) curSpinner.classList.remove("animate-spin");
        if (curIcon) curIcon.classList.remove("animate-spin");
      }, 250);
    }
  }
}

function renderCapturedImagesGrid() {
  const grid = document.getElementById("captures-grid");
  const filterBar = document.getElementById("captures-tag-filter-bar");
  if (!grid) return;

  // Render Tag Filter Pills if any tags exist
  if (filterBar) {
    if (allCaptureTags.length > 0) {
      filterBar.classList.remove("hidden");
      const allActive = !selectedCaptureTagFilter;
      const pills = [
        `<button type="button" onclick="setCaptureTagFilter(null)" class="px-2 py-0.5 rounded-full text-[10px] font-medium transition border ${
          allActive
            ? "bg-teal-500/20 border-teal-500/50 text-teal-300"
            : "bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200"
        }">All (${capturedImagesList.length})</button>`,
        ...allCaptureTags.map((tag) => {
          const isActive = selectedCaptureTagFilter === tag;
          const encodedTag = JSON.stringify(tag).replace(/"/g, "&quot;");
          return `<button type="button" onclick="setCaptureTagFilter(${encodedTag})" class="px-2 py-0.5 rounded-full text-[10px] font-mono transition border ${
            isActive
              ? "bg-teal-500/20 border-teal-500/50 text-teal-300"
              : "bg-slate-950 border-slate-800 text-slate-400 hover:text-teal-300"
          }">#${escapeHtml(tag)}</button>`;
        }),
      ];
      filterBar.innerHTML = `<span class="text-[10px] text-slate-500 mr-1">Tags:</span>${pills.join("")}`;
    } else {
      filterBar.classList.add("hidden");
      filterBar.innerHTML = "";
    }
  }

  const hintEl = document.getElementById("captures-interaction-hint");
  const visibleItems = getFilteredCaptures();
  if (visibleItems.length === 0) {
    if (hintEl) hintEl.classList.add("hidden");
    const folderLabel = document.getElementById("captures-folder-badge")?.textContent || "captures";
    grid.innerHTML = `
      <div class="col-span-full py-6 px-4 text-center rounded-xl bg-slate-950/60 border border-slate-800/80 text-xs text-slate-400">
        No captured images ${selectedCaptureTagFilter ? `matching tag <strong>#${escapeHtml(selectedCaptureTagFilter)}</strong>` : `in <code class="text-teal-400 font-mono">${escapeHtml(folderLabel)}</code> yet`}.
      </div>
    `;
    return;
  }

  if (hintEl) hintEl.classList.remove("hidden");

  grid.innerHTML = visibleItems
    .map((item, idx) => {
      const isSelected = selectedCapturePath === item.path;
      const tags = Array.isArray(item.tags) ? item.tags : [];
      const noteText = (item.notes || "").trim();
      const tagsHtml =
        tags.length > 0
          ? `<div class="flex flex-wrap gap-1 mt-1.5">
              ${tags
                .map(
                  (t) =>
                    `<span class="capture-tag-chip" title="Tag: ${escapeHtml(t)}">#${escapeHtml(t)}</span>`
                )
                .join("")}
            </div>`
          : `<div class="text-[10px] text-slate-500 italic mt-1">No tags</div>`;

      const notesPreviewHtml = noteText
        ? `<div class="mt-1.5 text-[10px] text-teal-300 bg-teal-950/40 border border-teal-800/40 rounded-md px-1.5 py-0.5 truncate" title="${escapeHtml(noteText)}">📝 ${escapeHtml(noteText)}</div>`
        : "";

      const selectedBadge = isSelected
        ? `<span class="px-1.5 py-0.5 rounded bg-teal-500 text-[9px] font-semibold text-slate-950 shadow shrink-0">✓ Selected</span>`
        : "";

      const subfolderPill = item.subfolder
        ? `<span class="px-1.5 py-0.5 rounded bg-black/75 text-[9px] font-mono text-amber-300 border border-amber-500/30 truncate max-w-[75%]" title="Subfolder: ${escapeHtml(item.subfolder)}">📁 ${escapeHtml(item.subfolder)}</span>`
        : "";

      return `
        <div
          onclick="handleCaptureCardClick(event, ${idx})"
          ondblclick="handleCaptureCardDblClick(event, ${idx})"
          class="capture-thumb-card select-none group cursor-pointer rounded-xl bg-slate-950 border ${isSelected ? "capture-thumb-selected border-teal-400" : "border-slate-800 hover:border-teal-500/60"} overflow-hidden flex flex-col transition shadow-sm"
          title="${isSelected ? "Single-click to unselect" : "Single-click to select &amp; write notes"} • Double-click for high-res popup (${escapeHtml(item.path)})"
        >
          <div class="relative aspect-video bg-black overflow-hidden">
            <img
              src="${escapeHtml(item.url)}"
              alt="${escapeHtml(item.name)}"
              loading="lazy"
              class="w-full h-full object-cover group-hover:scale-105 transition-transform duration-200"
            />
            <div class="absolute top-1.5 left-1.5 right-1.5 flex items-center justify-between gap-1 pointer-events-none">
              <div class="flex items-center gap-1 min-w-0">
                <button
                  type="button"
                  onclick="event.stopPropagation(); deleteCaptureByIndex(${idx});"
                  ondblclick="event.stopPropagation();"
                  title="Delete image (${escapeHtml(item.name)})"
                  aria-label="Delete image ${escapeHtml(item.name)}"
                  class="pointer-events-auto p-1 rounded-md bg-black/70 hover:bg-rose-600/90 text-rose-400 hover:text-white opacity-0 group-hover:opacity-100 transition-opacity shrink-0"
                >
                  <i data-lucide="trash-2" class="w-3 h-3"></i>
                </button>
                ${selectedBadge}
                ${subfolderPill}
              </div>
              <button
                type="button"
                onclick="event.stopPropagation(); openCaptureLightbox(${idx});"
                ondblclick="event.stopPropagation();"
                title="Open high-resolution popup"
                class="pointer-events-auto p-1 rounded-md bg-black/70 hover:bg-black/90 text-slate-200 opacity-0 group-hover:opacity-100 transition-opacity shrink-0"
              >
                <i data-lucide="maximize-2" class="w-3 h-3 text-teal-300"></i>
              </button>
            </div>
          </div>
          <div class="p-2 flex-1 flex flex-col justify-between min-w-0">
            <div>
              <div class="text-[11px] font-mono font-semibold text-slate-200 truncate" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</div>
              <div class="text-[10px] text-slate-500 flex items-center justify-between mt-0.5">
                <span>${escapeHtml(formatFileSize(item.size_bytes))}</span>
                <span>${escapeHtml(formatCaptureTimestamp(item.modified_at))}</span>
              </div>
            </div>
            <div>
              ${tagsHtml}
              ${notesPreviewHtml}
            </div>
          </div>
        </div>
      `;
    })
    .join("");

  if (window.lucide) {
    window.lucide.createIcons();
  }
}

function getSelectedCaptureItem() {
  if (!selectedCapturePath) return null;
  return capturedImagesList.find((c) => c.path === selectedCapturePath) || null;
}

function updateCaptureNotesStatusBadge(mode) {
  const badge = document.getElementById("capture-notes-status");
  if (!badge) return;

  if (mode === "saving") {
    badge.className = "text-[10px] bg-amber-950/80 border border-amber-700/60 text-amber-300 px-2 py-0.5 rounded-full font-mono";
    badge.textContent = "Saving...";
  } else if (mode === "dirty") {
    badge.className = "text-[10px] bg-amber-950/80 border border-amber-700/60 text-amber-300 px-2 py-0.5 rounded-full font-mono";
    badge.textContent = "Unsaved changes";
  } else if (mode === "saved_just_now") {
    badge.className = "text-[10px] bg-emerald-950/80 border border-emerald-700/60 text-emerald-300 px-2 py-0.5 rounded-full font-mono";
    badge.textContent = "✓ Notes saved";
  } else if (mode === "has_notes") {
    badge.className = "text-[10px] bg-teal-950/80 border border-teal-700/60 text-teal-300 px-2 py-0.5 rounded-full font-mono";
    badge.textContent = "Saved";
  } else if (mode === "error") {
    badge.className = "text-[10px] bg-rose-950/80 border border-rose-700/60 text-rose-300 px-2 py-0.5 rounded-full font-mono";
    badge.textContent = "Save error";
  } else {
    badge.className = "text-[10px] bg-slate-800 border border-slate-700 text-slate-400 px-2 py-0.5 rounded-full font-mono";
    badge.textContent = "No notes yet";
  }
}

function handleCaptureCardClick(event, filteredIndex) {
  // Ignore the 2nd+ click of a multi-click sequence (handled by ondblclick)
  if (event && event.detail > 1) return;

  const visibleItems = getFilteredCaptures();
  if (!visibleItems || filteredIndex < 0 || filteredIndex >= visibleItems.length) return;
  const targetItem = visibleItems[filteredIndex];

  if (captureDeselectTimer) {
    clearTimeout(captureDeselectTimer);
    captureDeselectTimer = null;
  }

  // Single-clicking an already-selected capture unselects it (deferred briefly so double-clicking a selected card opens the popup cleanly)
  if (selectedCapturePath === targetItem.path) {
    captureDeselectTimer = setTimeout(() => {
      captureDeselectTimer = null;
      if (selectedCapturePath === targetItem.path) {
        deselectCapture();
      }
    }, 200);
    return;
  }

  selectCaptureByIndex(filteredIndex);
}

function handleCaptureCardDblClick(event, filteredIndex) {
  if (captureDeselectTimer) {
    clearTimeout(captureDeselectTimer);
    captureDeselectTimer = null;
  }
  const visibleItems = getFilteredCaptures();
  if (visibleItems && filteredIndex >= 0 && filteredIndex < visibleItems.length) {
    if (selectedCapturePath !== visibleItems[filteredIndex].path) {
      selectCaptureByIndex(filteredIndex);
    }
  }
  openCaptureLightbox(filteredIndex);
}

function selectCaptureByIndex(filteredIndex) {
  const visibleItems = getFilteredCaptures();
  if (!visibleItems || filteredIndex < 0 || filteredIndex >= visibleItems.length) return;

  const nextItem = visibleItems[filteredIndex];
  const textarea = document.getElementById("capture-notes-textarea");

  // Preserve any unsaved draft on the previously selected capture before switching
  if (selectedCapturePath && captureNotesDirty && textarea) {
    unsavedCaptureNotesDrafts[selectedCapturePath] = textarea.value;
  }

  const selectionChanged = selectedCapturePath !== nextItem.path;
  selectedCapturePath = nextItem.path;

  renderCapturedImagesGrid();
  syncCaptureNotesPanel(selectionChanged);

  if (selectionChanged) {
    const notesCard = document.getElementById("capture-notes-card");
    if (notesCard && typeof notesCard.scrollIntoView === "function") {
      notesCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }
}

function deselectCapture() {
  const textarea = document.getElementById("capture-notes-textarea");
  if (selectedCapturePath && captureNotesDirty && textarea) {
    unsavedCaptureNotesDrafts[selectedCapturePath] = textarea.value;
  }
  selectedCapturePath = null;
  captureNotesDirty = false;
  syncCaptureNotesPanel(false);
  renderCapturedImagesGrid();
}

function recomputeAllCaptureTags() {
  const tagSet = new Set();
  for (const c of capturedImagesList) {
    if (Array.isArray(c.tags)) {
      for (const t of c.tags) {
        if (t) tagSet.add(t);
      }
    }
  }
  allCaptureTags = Array.from(tagSet).sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()));
  if (selectedCaptureTagFilter && !allCaptureTags.includes(selectedCaptureTagFilter)) {
    selectedCaptureTagFilter = null;
  }
}

function renderSelectedCaptureTags(item) {
  const container = document.getElementById("capture-notes-tags-list");
  if (!container) return;

  const tags = item && Array.isArray(item.tags) ? item.tags : [];
  if (tags.length === 0) {
    container.innerHTML = `<span class="text-[11px] text-slate-500 italic">No tags attached yet — include <code class="font-mono text-teal-400">#hashtag</code> words in notes to add tags.</span>`;
    return;
  }

  container.innerHTML = tags
    .map(
      (tag, idx) => `
      <span class="capture-tag-chip inline-flex items-center gap-1 pr-1">
        <span title="Tag: ${escapeHtml(tag)}">#${escapeHtml(tag)}</span>
        <button
          type="button"
          onclick="removeSelectedCaptureTagByIndex(${idx})"
          title="Delete tag #${escapeHtml(tag)}"
          aria-label="Delete tag ${escapeHtml(tag)}"
          class="ml-0.5 rounded-full px-1 py-0.2 hover:bg-rose-500/30 text-teal-200 hover:text-rose-300 transition leading-none font-sans font-bold"
        >✕</button>
      </span>
    `
    )
    .join("");
}

async function removeSelectedCaptureTagByIndex(tagIndex) {
  const item = getSelectedCaptureItem();
  if (!item || !Array.isArray(item.tags) || tagIndex < 0 || tagIndex >= item.tags.length) return;

  const tagToRemove = item.tags[tagIndex];
  const textarea = document.getElementById("capture-notes-textarea");

  try {
    const res = await fetch("/api/captures/tags/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        path: item.path,
        tag: tagToRemove,
      }),
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const updated = await res.json();
    item.tags = Array.isArray(updated.tags) ? updated.tags : [];
    const previousSavedNotes = item.notes || "";
    item.notes = updated.notes || "";

    // If the user has an active draft in the textarea containing `#<tagToRemove>`, strip its '#' prefix in the draft too
    if (textarea) {
      const escapedTag = tagToRemove.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const draftTagRegex = new RegExp(`(^|[\\s(\\[{,;])#(${escapedTag})(?![\\w-])`, "g");
      if (captureNotesDirty) {
        const nextDraft = textarea.value.replace(draftTagRegex, "$1$2");
        textarea.value = nextDraft;
        unsavedCaptureNotesDrafts[item.path] = nextDraft;
        captureNotesDirty = nextDraft !== item.notes;
      } else if (previousSavedNotes !== item.notes) {
        textarea.value = item.notes;
      }
    }

    recomputeAllCaptureTags();
    lastCapturesFingerprint = JSON.stringify({
      folder: document.getElementById("captures-folder-badge")?.title || "",
      items: capturedImagesList.map((c) => [c.path, c.modified_at, c.tags, c.notes || ""]),
    });

    renderSelectedCaptureTags(item);
    renderCapturedImagesGrid();
    if (activeLightboxIndex >= 0) {
      openCaptureLightbox(activeLightboxIndex);
    }
  } catch (err) {
    console.error("Failed to delete capture tag:", err);
    updateCaptureNotesStatusBadge("error");
  }
}

function syncCaptureNotesPanel(forcePopulate = false) {
  const card = document.getElementById("capture-notes-card");
  const filenameEl = document.getElementById("capture-notes-filename");
  const textarea = document.getElementById("capture-notes-textarea");
  if (!card) return;

  const item = getSelectedCaptureItem();
  if (!item) {
    card.classList.add("hidden");
    return;
  }

  card.classList.remove("hidden");
  if (filenameEl) {
    filenameEl.textContent = item.subfolder ? `${item.subfolder}/${item.name}` : item.name;
    filenameEl.title = item.path;
  }

  renderSelectedCaptureTags(item);

  if (textarea) {
    const savedNotes = item.notes || "";
    const hasDraft = Object.prototype.hasOwnProperty.call(unsavedCaptureNotesDrafts, item.path);
    if (forcePopulate) {
      textarea.value = hasDraft ? unsavedCaptureNotesDrafts[item.path] : savedNotes;
      captureNotesDirty = hasDraft && unsavedCaptureNotesDrafts[item.path] !== savedNotes;
    } else if (!captureNotesDirty && document.activeElement !== textarea) {
      textarea.value = savedNotes;
    }

    if (captureNotesDirty) {
      updateCaptureNotesStatusBadge("dirty");
    } else if (savedNotes.trim()) {
      updateCaptureNotesStatusBadge("has_notes");
    } else {
      updateCaptureNotesStatusBadge("empty");
    }
  }

  if (window.lucide) {
    window.lucide.createIcons();
  }
}

function onCaptureNotesInput() {
  const item = getSelectedCaptureItem();
  const textarea = document.getElementById("capture-notes-textarea");
  if (!item || !textarea) return;

  const savedNotes = item.notes || "";
  const currentVal = textarea.value;
  if (currentVal !== savedNotes) {
    captureNotesDirty = true;
    unsavedCaptureNotesDrafts[item.path] = currentVal;
    updateCaptureNotesStatusBadge("dirty");
  } else {
    captureNotesDirty = false;
    delete unsavedCaptureNotesDrafts[item.path];
    updateCaptureNotesStatusBadge(savedNotes.trim() ? "has_notes" : "empty");
  }
}

function onCaptureNotesKeydown(e) {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
    e.preventDefault();
    saveSelectedCaptureNotes();
  }
}

async function saveSelectedCaptureNotes() {
  if (isSavingCaptureNotes) return;
  const item = getSelectedCaptureItem();
  const textarea = document.getElementById("capture-notes-textarea");
  const saveBtn = document.getElementById("btn-save-capture-notes");
  if (!item || !textarea) return;

  isSavingCaptureNotes = true;
  if (saveBtn) saveBtn.disabled = true;
  updateCaptureNotesStatusBadge("saving");

  try {
    const res = await fetch("/api/captures/notes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        path: item.path,
        notes: textarea.value,
      }),
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const saved = await res.json();
    const cleanedNotes = saved.notes || "";

    item.notes = cleanedNotes;
    if (Array.isArray(saved.tags)) {
      item.tags = saved.tags;
    }
    textarea.value = cleanedNotes;
    captureNotesDirty = false;
    delete unsavedCaptureNotesDrafts[item.path];

    recomputeAllCaptureTags();
    lastCapturesFingerprint = JSON.stringify({
      folder: document.getElementById("captures-folder-badge")?.title || "",
      items: capturedImagesList.map((c) => [c.path, c.modified_at, c.tags, c.notes || ""]),
    });

    updateCaptureNotesStatusBadge(cleanedNotes ? "saved_just_now" : "empty");
    renderSelectedCaptureTags(item);
    renderCapturedImagesGrid();
    renderLightboxNotes(item);
  } catch (err) {
    console.error("Failed to save capture notes:", err);
    updateCaptureNotesStatusBadge("error");
  } finally {
    isSavingCaptureNotes = false;
    if (saveBtn) saveBtn.disabled = false;
  }
}

async function clearSelectedCaptureNotes() {
  const textarea = document.getElementById("capture-notes-textarea");
  if (!textarea) return;
  textarea.value = "";
  onCaptureNotesInput();
  await saveSelectedCaptureNotes();
}

async function deleteCaptureByIndex(filteredIndex) {
  const visibleItems = getFilteredCaptures();
  if (!visibleItems || filteredIndex < 0 || filteredIndex >= visibleItems.length) return;

  const item = visibleItems[filteredIndex];
  if (!window.confirm(`Delete "${item.name}" from the captures folder? This cannot be undone.`)) {
    return;
  }

  try {
    const res = await fetch("/api/captures/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: item.path }),
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }

    // Cancel any pending deselect timer and clear selection/drafts if the deleted image was selected
    if (captureDeselectTimer) {
      clearTimeout(captureDeselectTimer);
      captureDeselectTimer = null;
    }
    delete unsavedCaptureNotesDrafts[item.path];

    const wasSelected = selectedCapturePath === item.path;
    if (wasSelected) {
      selectedCapturePath = null;
      captureNotesDirty = false;
    }

    capturedImagesList = capturedImagesList.filter((c) => c.path !== item.path);
    recomputeAllCaptureTags();

    const countBadge = document.getElementById("captures-count-badge");
    if (countBadge) {
      const total = capturedImagesList.length;
      countBadge.textContent = `${total} image${total === 1 ? "" : "s"}`;
    }

    lastCapturesFingerprint = JSON.stringify({
      folder: document.getElementById("captures-folder-badge")?.title || "",
      items: capturedImagesList.map((c) => [c.path, c.modified_at, c.tags, c.notes || ""]),
    });

    if (activeLightboxIndex >= 0) {
      closeCaptureLightbox();
    }

    renderCapturedImagesGrid();
    syncCaptureNotesPanel(false);
  } catch (err) {
    console.error("Failed to delete capture:", err);
    window.alert(`Failed to delete "${item.name}": ${err.message}`);
  }
}

function openSelectedCaptureLightbox() {
  const item = getSelectedCaptureItem();
  if (!item) return;
  const visibleItems = getFilteredCaptures();
  const idx = visibleItems.findIndex((c) => c.path === item.path);
  if (idx >= 0) {
    openCaptureLightbox(idx);
  }
}

async function executeSegmentationRequest({ prompt, imagePath = null, highlightMode = "overlay", triggerBtn = null }) {
  const cleanPrompt = (prompt || "").trim();
  if (!cleanPrompt) {
    alert("Please enter an object prompt (e.g., 'blood cell' or 'cell nucleus').");
    return;
  }

  const messagesContainer = document.getElementById("chat-messages");
  const loadingId = "seg-loading-" + Date.now();
  if (messagesContainer) {
    messagesContainer.insertAdjacentHTML("beforeend", `
      <div id="${loadingId}" class="flex space-x-3 max-w-full">
        <div class="w-8 h-8 rounded-lg bg-teal-500/20 border border-teal-500/30 flex items-center justify-center shrink-0">
          <i data-lucide="scan-search" class="w-4 h-4 text-teal-400 animate-pulse"></i>
        </div>
        <div class="bg-slate-900 border border-slate-800 rounded-2xl rounded-tl-sm px-4 py-3 text-sm text-slate-300 flex items-center space-x-2">
          <span class="w-2 h-2 bg-teal-400 rounded-full animate-bounce"></span>
          <span>Segmenting <code class="font-mono text-teal-300">${escapeHtml(cleanPrompt)}</code> with SAM 3...</span>
        </div>
      </div>
    `);
    messagesContainer.scrollTop = messagesContainer.scrollHeight;
    if (window.lucide) window.lucide.createIcons();
  }

  if (triggerBtn) triggerBtn.disabled = true;
  try {
    const res = await fetch("/api/vision/segment", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        prompt: cleanPrompt,
        image_path: imagePath,
        highlight_mode: highlightMode,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || "Segmentation request failed");
    }

    const imgUrl = data.preview_url || `/api/captures/file?path=${encodeURIComponent(data.gallery_path || data.filename)}`;
    const resultHtml = `
      <div class="flex space-x-3 max-w-full">
        <div class="w-8 h-8 rounded-lg bg-teal-500/20 border border-teal-500/30 flex items-center justify-center shrink-0">
          <i data-lucide="scan-search" class="w-4 h-4 text-teal-400"></i>
        </div>
        <div class="bg-slate-900 border border-slate-800 rounded-2xl rounded-tl-sm px-4 py-3 max-w-[85%] lg:max-w-2xl text-sm leading-relaxed shadow-sm min-w-0 overflow-hidden break-words">
          <div class="flex items-center justify-between mb-1.5 gap-2">
            <span class="font-medium text-teal-400 text-xs">SAM 3 Object Segmentation</span>
            <span class="text-[10px] text-slate-500 font-mono">${escapeHtml(data.model_id || "facebook/sam3")} (${escapeHtml(data.device || "auto")})</span>
          </div>
          <p class="text-slate-200 mb-2">
            Detected <strong>${data.count}</strong> instance(s) matching <code class="font-mono text-teal-300">${escapeHtml(data.prompt)}</code>.
            Preview ready (not saved to captures yet).
          </p>
          <div class="rounded-xl overflow-hidden border border-slate-800 bg-black">
            <div class="px-3 py-1.5 bg-slate-950 border-b border-slate-800 flex items-center justify-between gap-2 text-[11px]">
              <span class="font-mono text-slate-400 truncate">${escapeHtml(data.suggested_filename || data.preview_id)}</span>
              <button type="button" data-preview-id="${escapeHtml(data.preview_id)}" onclick="saveSegmentedPreview(this.dataset.previewId, this)" class="px-2.5 py-1 rounded-lg bg-teal-500 hover:bg-teal-400 text-slate-950 text-[10px] font-semibold transition shrink-0">
                Save to Captures
              </button>
            </div>
            <a href="${imgUrl}" target="_blank" rel="noopener" class="block">
              <img src="${imgUrl}" alt="Segmented overlay" class="max-h-80 w-full object-contain mx-auto" />
            </a>
          </div>
        </div>
      </div>
    `;
    const loadingEl = document.getElementById(loadingId);
    if (loadingEl) loadingEl.outerHTML = resultHtml;
  } catch (err) {
    const loadingEl = document.getElementById(loadingId);
    if (loadingEl) {
      loadingEl.outerHTML = `
        <div class="flex space-x-3 max-w-full">
          <div class="w-8 h-8 rounded-lg bg-rose-500/20 border border-rose-500/30 flex items-center justify-center shrink-0">
            <i data-lucide="alert-triangle" class="w-4 h-4 text-rose-400"></i>
          </div>
          <div class="bg-rose-950/50 border border-rose-800/80 text-rose-200 rounded-2xl rounded-tl-sm px-4 py-3 text-sm min-w-0 break-words">
            Segmentation error: ${escapeHtml(err.message)}
          </div>
        </div>
      `;
    }
  } finally {
    if (triggerBtn) triggerBtn.disabled = false;
    if (messagesContainer) messagesContainer.scrollTop = messagesContainer.scrollHeight;
    if (window.lucide) window.lucide.createIcons();
  }
}

async function runLiveSegmentation() {
  const promptEl = document.getElementById("live-segment-prompt");
  const modeEl = document.getElementById("live-segment-mode");
  const btnEl = document.getElementById("btn-live-segment");
  await executeSegmentationRequest({
    prompt: promptEl ? promptEl.value : "blood cell",
    imagePath: null,
    highlightMode: modeEl ? modeEl.value : "overlay",
    triggerBtn: btnEl,
  });
}

async function runCaptureSegmentation() {
  const item = getSelectedCaptureItem();
  if (!item) return;
  const defaultPrompt = (document.getElementById("live-segment-prompt")?.value || "blood cell").trim();
  const prompt = window.prompt("Enter object or structure to segment (e.g., 'blood cell', 'cell nucleus'):", defaultPrompt);
  if (!prompt) return;
  const modeEl = document.getElementById("live-segment-mode");
  await executeSegmentationRequest({
    prompt,
    imagePath: item.path,
    highlightMode: modeEl ? modeEl.value : "overlay",
  });
}

async function runLightboxSegmentation() {
  await runCaptureSegmentation();
}

async function saveSegmentedPreview(previewId, btnEl) {
  if (!previewId) return;
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.textContent = "Saving...";
  }
  try {
    const res = await fetch("/api/vision/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ preview_id: previewId }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || "Failed to save segmented image");
    }
    if (btnEl) {
      btnEl.textContent = `Saved (${data.filename})`;
      btnEl.classList.remove("bg-teal-500", "hover:bg-teal-400", "text-slate-950");
      btnEl.classList.add("bg-emerald-500/20", "border", "border-emerald-500/40", "text-emerald-300");
    }
    loadCapturedImages(false);
  } catch (err) {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.textContent = "Save to Captures";
    }
    alert(`Save error: ${err.message}`);
  }
}

function renderLightboxNotes(item) {
  const notesContainer = document.getElementById("lightbox-notes-container");
  if (!notesContainer) return;
  const noteText = (item && item.notes ? item.notes : "").trim();
  if (noteText) {
    notesContainer.classList.remove("hidden");
    notesContainer.innerHTML = `<span class="text-teal-400 font-semibold mr-1.5">📝 Notes:</span>${escapeHtml(noteText)}`;
  } else {
    notesContainer.classList.add("hidden");
    notesContainer.innerHTML = "";
  }
}

function openCaptureLightbox(filteredIndex) {
  const visibleItems = getFilteredCaptures();
  if (!visibleItems || filteredIndex < 0 || filteredIndex >= visibleItems.length) return;

  activeLightboxIndex = filteredIndex;
  const item = visibleItems[filteredIndex];

  const modal = document.getElementById("capture-lightbox-modal");
  const img = document.getElementById("lightbox-full-img");
  const titleEl = document.getElementById("lightbox-title");
  const metaEl = document.getElementById("lightbox-meta");
  const dlLink = document.getElementById("lightbox-download-link");
  const tagsContainer = document.getElementById("lightbox-tags-container");
  const dimsEl = document.getElementById("lightbox-dimensions");
  const prevBtn = document.getElementById("lightbox-prev-btn");
  const nextBtn = document.getElementById("lightbox-next-btn");

  if (!modal || !img) return;

  if (titleEl) titleEl.textContent = item.name;
  if (metaEl) {
    const folderNote = item.subfolder ? `Folder: ${item.subfolder}  •  ` : "";
    metaEl.textContent = `${folderNote}${formatFileSize(item.size_bytes)}  •  ${formatCaptureTimestamp(item.modified_at)}  •  ${filteredIndex + 1} of ${visibleItems.length}`;
  }
  if (dimsEl) dimsEl.textContent = "Loading full resolution...";
  img.src = item.url;
  img.alt = item.name;

  if (dlLink) {
    dlLink.href = item.url;
    dlLink.setAttribute("download", item.name);
  }

  if (tagsContainer) {
    const tags = Array.isArray(item.tags) ? item.tags : [];
    if (tags.length > 0) {
      tagsContainer.innerHTML =
        `<span class="text-slate-400 font-medium mr-1">Attached Tags:</span>` +
        tags.map((t) => `<span class="capture-tag-chip">#${escapeHtml(t)}</span>`).join("");
    } else {
      tagsContainer.innerHTML = `<span class="text-slate-500 italic">No tags attached to this capture</span>`;
    }
  }

  renderLightboxNotes(item);

  if (prevBtn) prevBtn.disabled = filteredIndex <= 0;
  if (nextBtn) nextBtn.disabled = filteredIndex >= visibleItems.length - 1;

  modal.classList.remove("hidden");
  modal.classList.add("flex");
  if (window.lucide) window.lucide.createIcons();
}

function onLightboxImageLoaded(imgEl) {
  const dimsEl = document.getElementById("lightbox-dimensions");
  if (dimsEl && imgEl && imgEl.naturalWidth) {
    dimsEl.textContent = `Full Resolution: ${imgEl.naturalWidth} × ${imgEl.naturalHeight} px`;
  }
}

function navigateCaptureLightbox(delta) {
  const visibleItems = getFilteredCaptures();
  const nextIdx = activeLightboxIndex + delta;
  if (nextIdx >= 0 && nextIdx < visibleItems.length) {
    openCaptureLightbox(nextIdx);
  }
}

function closeCaptureLightbox() {
  const modal = document.getElementById("capture-lightbox-modal");
  const img = document.getElementById("lightbox-full-img");
  if (modal) {
    modal.classList.add("hidden");
    modal.classList.remove("flex");
  }
  if (img) {
    img.src = "";
  }
  activeLightboxIndex = -1;
}

function onLightboxBackdropClick(e) {
  if (e.target && e.target.id === "capture-lightbox-modal") {
    closeCaptureLightbox();
  }
}
