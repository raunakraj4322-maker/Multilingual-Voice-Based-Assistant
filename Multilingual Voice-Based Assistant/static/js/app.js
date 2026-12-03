/* Sharp — main application logic: assistant, voice chat, avatar, bridge, docs, learning, planner. */
(function () {
  "use strict";

  /* ================= personas / avatar ================= */
  const PERSONAS = {
    ava:  { name: "Ava",  gender: "female", hue: 265, skin: "#f4cba4", hair: "#4a2f5e", cloth: ["#7c6cff", "#4dd8ff"], style: "bob",   glasses: false },
    rex:  { name: "Rex",  gender: "male",   hue: 28,  skin: "#e8b98c", hair: "#2e2118", cloth: ["#f59e0b", "#ef4444"], style: "short", glasses: false },
    mira: { name: "Mira", gender: "female", hue: 335, skin: "#c98d5f", hair: "#191009", cloth: ["#f472b6", "#a78bfa"], style: "long",  glasses: true  },
    kai:  { name: "Kai",  gender: "male",   hue: 165, skin: "#9c6b43", hair: "#0f0f0f", cloth: ["#10b981", "#0ea5e9"], style: "short", glasses: false },
  };

  function avatarSVG(p) {
    const hairBack = p.style === "long"
      ? `<path d="M26 44 Q24 18 50 16 Q76 18 74 44 L74 66 Q74 74 66 72 L34 72 Q26 74 26 66 Z" fill="${p.hair}"/>`
      : "";
    const hairTop = p.style === "bob"
      ? `<path d="M27 46 Q25 16 50 15 Q75 16 73 46 L71 52 Q66 34 50 32 Q34 34 29 52 Z" fill="${p.hair}"/>
         <path d="M27 46 Q24 62 30 70 Q34 60 33 50 Z" fill="${p.hair}"/>
         <path d="M73 46 Q76 62 70 70 Q66 60 67 50 Z" fill="${p.hair}"/>`
      : `<path d="M28 44 Q28 17 50 16 Q72 17 72 44 L68 38 Q60 28 50 28 Q40 28 32 38 Z" fill="${p.hair}"/>`;
    const glasses = p.glasses
      ? `<g stroke="#222" stroke-width="2" fill="rgba(255,255,255,.15)">
           <circle cx="41" cy="41" r="7"/><circle cx="59" cy="41" r="7"/>
           <line x1="48" y1="41" x2="52" y2="41"/></g>`
      : "";
    return `<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">
      <defs><linearGradient id="clothg" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stop-color="${p.cloth[0]}"/><stop offset="1" stop-color="${p.cloth[1]}"/>
      </linearGradient></defs>
      <g class="body">
        <path d="M18 100 Q20 74 50 72 Q80 74 82 100 Z" fill="url(#clothg)"/>
        <rect x="43" y="62" width="14" height="14" rx="4" fill="${p.skin}"/>
      </g>
      <g class="head">
        ${hairBack}
        <circle cx="50" cy="42" r="23" fill="${p.skin}"/>
        ${hairTop}
        <circle cx="42" cy="41" r="2.6" fill="#222"/>
        <circle cx="58" cy="41" r="2.6" fill="#222"/>
        <circle cx="43" cy="40" r=".8" fill="#fff"/><circle cx="59" cy="40" r=".8" fill="#fff"/>
        ${glasses}
        <ellipse class="mouth" cx="50" cy="55" rx="7" ry="4" fill="#a33a3a"/>
      </g>
    </svg>`;
  }

  /* ================= state ================= */
  const state = {
    sessionId: localStorage.getItem("sharp_session") || crypto.randomUUID().slice(0, 16),
    learnSessionId: localStorage.getItem("sharp_learn_session") || crypto.randomUUID().slice(0, 16),
    persona: localStorage.getItem("sharp_persona") || "ava",
    voiceEnabled: true,
    speechRate: 1.0,
    view: "assistant",
    listening: false,
    recController: null,
    voiceChat: { active: false, rec: null, processing: false, heard: "", pending: null,
                 collecting: false, pendingText: "", stopTimer: null, convoUntil: 0, errCount: 0 },
    bridge: { active: "a", paused: false, recController: null, listening: false, entries: [] },
    currentDoc: null,
  };
  localStorage.setItem("sharp_session", state.sessionId);
  localStorage.setItem("sharp_learn_session", state.learnSessionId);

  const $ = (id) => document.getElementById(id);

  /* ================= avatar ================= */
  function currentPersona() { return PERSONAS[state.persona] || PERSONAS.ava; }

  function renderAvatar() {
    const p = currentPersona();
    const av3d = window.SharpAvatar3D;
    let ok3d = false;
    if (av3d && typeof THREE !== "undefined") {
      av3d.setPersona(state.persona);
      const box = $("avatar");
      if (box.querySelector("svg")) box.innerHTML = "";   // clear SVG fallback once
      box.style.position = "relative";
      ok3d = av3d.attach(box);
    }
    if (!ok3d) {
      $("avatar").classList.remove("has-3d");
      $("avatar").innerHTML = avatarSVG(p);
    } else {
      $("avatar").classList.add("has-3d");
    }
    $("avatar-name").textContent = p.name;
    document.documentElement.style.setProperty("--avatar-hue", p.hue);
    Speech.genderPref = p.gender;
    // picker selection state
    document.querySelectorAll("#avatar-picker button").forEach(b =>
      b.classList.toggle("sel", b.dataset.persona === state.persona));
  }

  function avatarSetStatus(mode, text) {
    const av = $("avatar");
    if (window.SharpAvatar3D && window.SharpAvatar3D.ready) {
      window.SharpAvatar3D.setState(
        mode === "speaking" ? "speaking" : mode === "thinking" ? "thinking" :
        mode === "listening" ? "listening" : "idle");
    }
    av.classList.remove("talking", "thinking", "listening");
    if (mode === "speaking") av.classList.add("talking");
    if (mode === "thinking") av.classList.add("thinking");
    if (mode === "listening") av.classList.add("listening");
    $("avatar-status").textContent = text || "";
    const stage = $("avatar-stage");
    stage.classList.toggle("st-speaking", mode === "speaking");
    stage.classList.toggle("st-thinking", mode === "thinking");
    stage.classList.toggle("st-listening", mode === "listening");
    // ring: spin only while active
    $("avatar-ring").style.animationPlayState = mode === "idle" ? "paused" : "running";
  }

  function initAvatarPicker() {
    const wrap = $("avatar-picker");
    wrap.innerHTML = "";
    for (const [key, p] of Object.entries(PERSONAS)) {
      const b = el(`<button data-persona="${key}" role="menuitem">
        <span class="mini-av">${avatarSVG(p)}</span><span>${p.name} · ${p.gender}</span></button>`);
      b.onclick = () => {
        state.persona = key;
        localStorage.setItem("sharp_persona", key);
        renderAvatar();
        wrap.classList.add("hidden");
        toast(`Avatar set to ${p.name}. Voice changed to ${p.gender} preference.`);
      };
      wrap.appendChild(b);
    }
    $("btn-avatar-menu").onclick = (e) => {
      e.stopPropagation();
      wrap.classList.toggle("hidden");
    };
    document.addEventListener("click", (e) => {
      if (!wrap.contains(e.target)) wrap.classList.add("hidden");
    });
  }

  /* ================= speech hooks → avatar ================= */
  Speech.onSpeakStart = () => {
    if (state.view === "assistant") avatarSetStatus("speaking", `${currentPersona().name} is speaking…`);
  };
  Speech.onSpeakEnd = () => {
    // Short echo guard so the tail of TTS audio isn't re-transcribed as a command.
    if (state.voiceChat.active) state.voiceChat.echoGuardUntil = Date.now() + 1400;
    if (state.view === "assistant" && !state.voiceChat.active) avatarSetStatus("idle", "Idle — say “Sharp”, “hello bro” or tap voice chat");
    if (state.view === "assistant" && state.voiceChat.active && !state.voiceChat.processing) avatarSetStatus("listening", "Listening… say “Sharp” or “hello bro” then speak");
  };

  /* ================= settings ================= */
  async function loadSettings() {
    try {
      const s = await Api.settings();
      state.voiceEnabled = s.voice_enabled !== "0";
      state.speechRate = parseFloat(s.speech_rate || "1");
    } catch { /* defaults */ }
    applySettingsToUI();
  }

  function applySettingsToUI() {
    const theme = localStorage.getItem("sharp_theme") || document.documentElement.dataset.theme || "dark";
    document.documentElement.dataset.theme = theme;
    $("set-theme").value = theme;
    const ts = localStorage.getItem("sharp_textsize") || "medium";
    document.documentElement.style.setProperty("--font-scale",
      ts === "small" ? "0.9" : ts === "large" ? "1.15" : "1");
    $("set-textsize").value = ts;
    const hc = localStorage.getItem("sharp_contrast") === "1";
    if (hc) document.documentElement.dataset.contrast = "high"; else delete document.documentElement.dataset.contrast;
    $("set-contrast").checked = hc;
    $("set-voice").checked = state.voiceEnabled;
    $("set-rate").value = state.speechRate;
    $("set-rate-val").textContent = state.speechRate.toFixed(1);
  }

  function saveSetting(key, value) { Api.setSetting(key, value).catch(() => {}); }

  function speakIfEnabled(text, lang) {
    if (state.voiceEnabled && text) return Speech.speak(text, lang || "en", state.speechRate);
    return Promise.resolve();
  }

  /* ================= navigation ================= */
  function switchView(name) {
    if (state.voiceChat.active && name !== "assistant") stopVoiceChat();
    state.view = name;
    document.querySelectorAll(".view").forEach(v => v.classList.remove("active"));
    $("view-" + name).classList.add("active");
    document.querySelectorAll(".nav-btn").forEach(b => {
      const on = b.dataset.view === name;
      b.classList.toggle("active", on);
      if (on) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
    });
    if (name === "documents") loadDocuments();
    if (name === "planner") { loadTasks(); loadReminders(); }
  }

  /* ================= status ================= */
  async function checkHealth() {
    try {
      const h = await Api.health();
      $("status-dot").className = "status-dot " + (h.llm_available ? "ok" : "err");
      $("status-text").textContent = h.llm_available ? "Online" : "AI offline";
    } catch {
      $("status-dot").className = "status-dot err";
      $("status-text").textContent = "Offline";
    }
  }

  /* ================= ASSISTANT chat ================= */
  function addChatMsg(role, text, meta) {
    const log = $("chat-log");
    const wrap = el(`<div class="msg msg-${role}"><div>
      <div class="msg-bubble"></div><div class="msg-meta"></div></div></div>`);
    wrap.querySelector(".msg-bubble").textContent = text;
    if (meta) wrap.querySelector(".msg-meta").innerHTML = meta;
    log.appendChild(wrap);
    log.scrollTop = log.scrollHeight;
    return wrap;
  }

  async function sendChat(text) {
    text = (text || "").trim();
    if (!text) return;
    addChatMsg("user", text);
    const lang = $("lang-select").value;
    const pending = $("pending-badge");
    const thinking = addChatMsg("assistant", "…");
    avatarSetStatus("thinking", `${currentPersona().name} is thinking…`);
    try {
      const r = await Api.chat(text, state.sessionId, lang === "auto" ? null : lang);
      thinking.remove();
      const conf = typeof r.confidence === "number" ? r.confidence : 1;
      const meta = `<span class="${conf < 0.6 ? "conf-low" : ""}">` +
        `${r.detected_language || ""}${r.intent ? " · " + r.intent : ""}</span>`;
      const bubble = addChatMsg("assistant", r.reply, meta);
      if (r.needs_clarification) {
        pending.textContent = "The assistant needs clarification — please answer its question.";
        pending.classList.remove("hidden");
      } else {
        pending.classList.add("hidden");
      }
      await speakIfEnabled(r.reply, r.detected_language);
      const actions = el(`<div class="entry-actions"><button class="btn btn-ghost small">&#128266; Replay</button></div>`);
      actions.querySelector("button").onclick = () => speakIfEnabled(r.reply, r.detected_language);
      if (r.data && r.data.open_url) {
        const ob = el(`<button class="btn btn-primary small">Open ${escapeHtml(r.data.app || "link")} ↗</button>`);
        ob.onclick = () => openExternal(r.data.open_url);
        actions.appendChild(ob);
      }
      if (r.data && r.data.open_app) {
        Api.openApp(r.data.open_app)
          .then(() => toast(`${r.data.app} opening…`))
          .catch(e => toast(`Couldn't open ${r.data.app}: ${e.message}`));
      }
      if (r.data && r.data.control) {
        const ctrl = r.data.control;
        if (r.data.needs_confirm) {
          const cf = el(`<div class="entry-actions">
            <button class="btn btn-primary small confirm-btn">Confirm</button>
            <button class="btn btn-ghost small cancel-btn">Cancel</button></div>`);
          cf.querySelector(".confirm-btn").onclick = () => {
            cf.remove();
            Api.pcControl(ctrl).then(() => toast("Done.")).catch(e => toast(e.message));
          };
          cf.querySelector(".cancel-btn").onclick = () => { cf.remove(); toast("Cancelled."); };
          bubble.querySelector(".msg-bubble").after(cf);
        } else {
          Api.pcControl(ctrl).then(() => toast("Done.")).catch(e => toast(e.message));
        }
      }
      if (r.data && r.data.close_app) {
        Api.closeApp(r.data.close_app)
          .then(() => toast(`${r.data.close_app} closed.`))
          .catch(e => toast(e.message));
      }
      bubble.querySelector(".msg-bubble").after(actions);
    } catch (e) {
      thinking.querySelector(".msg-bubble").textContent =
        "Sorry, I couldn't reach the assistant service. " + e.message;
      avatarSetStatus("idle", "Idle");
    }
  }

  /* ================= VOICE CHAT (continuous + wake word + barge-in) ================= */
  const WAKE_RE = /\b(?:hey|hi|hello|hii|ok|okay|yo)\s+(?:bro|sharp|yaar|there|boss)\b|\bsharp\b/i;
  const STOP_RE = /^\s*(stop|bye|goodbye|that's all|bas itna|shut up|stop listening|band karo|chat band|theek hai bas|ok stop)\b/i;

  function vcRecognitionLang() {
    const sel = $("lang-select").value;
    return sel === "auto" ? "en-US" : (LANG_BCP47[sel] || "en-US");
  }

  function stripWake(text) {
    // remove the wake word; return {hadWake, rest}
    const m = text.match(WAKE_RE);
    if (!m) return { hadWake: false, rest: text.trim() };
    const rest = (text.slice(0, m.index) + " " + text.slice(m.index + m[0].length)).replace(/\s+/g, " ").trim();
    return { hadWake: true, rest };
  }

  /* ---- open websites/apps via the Open button (user click = no popup block) ---- */
  function openExternal(url) {
    try { return !!window.open(url, "_blank"); } catch { return false; }
  }

  function startVoiceChat() {
    if (!Speech.sttSupported()) {
      toast("Speech recognition isn't supported in this browser. Try Chrome or Edge.");
      return;
    }
    const vc = state.voiceChat;
    vc.active = true;
    vc.processing = false;
    vc.heard = "";
    $("btn-voice-chat").classList.add("on");
    $("btn-voice-chat").setAttribute("aria-pressed", "true");
    $("voice-strip").classList.remove("hidden");
    $("voice-strip-text").textContent = "Say “Sharp” or “hello bro”, then speak…";
    document.body.classList.add("vc-live");
    avatarSetStatus("listening", "Listening — say “Sharp” or “hello bro”");
    startVoiceChat_rec();
  }

  async function handleVoiceTurn(text) {
    const vc = state.voiceChat;
    try {
      await sendChat(text);
    } finally {
      vc.processing = false;
      if (vc.active) {
        // Conversation mode: 45s of free-talk after each turn (sliding window)
        vc.convoUntil = Date.now() + 45000;
        avatarSetStatus("listening", "Listening… just talk (convo mode)");
        $("voice-strip-text").textContent = "Convo mode — just talk, no wake word needed";
        if (!vc.rec) setTimeout(() => { if (vc.active && !vc.rec) startVoiceChat_rec(); }, 300);
      }
    }
  }

  function endVoiceConvo() {
    const vc = state.voiceChat;
    vc.convoUntil = 0;
    vc.collecting = false;
    vc.pendingText = "";
    clearTimeout(vc.stopTimer);
    const msg = "Alright — call me whenever you need me.";
    addChatMsg("assistant", msg);
    vc.processing = true;
    avatarSetStatus("speaking", `${currentPersona().name} is speaking…`);
    Speech.speak(msg, "en", state.speechRate).finally(() => {
      vc.processing = false;
      if (vc.active) {
        avatarSetStatus("listening", "Listening — say “Sharp” or “hello bro”");
        $("voice-strip-text").textContent = "Say “Sharp” or “hello bro” to start again";
        setTimeout(() => { if (vc.active && !vc.rec) startVoiceChat_rec(); }, 300);
      }
    });
  }

  /* After the user stops speaking: wait 2s of silence, then turn the mic
   * OFF until Sharp finishes thinking + replying, then turn it back on. */
  function scheduleMicOff() {
    const vc = state.voiceChat;
    clearTimeout(vc.stopTimer);
    vc.stopTimer = setTimeout(() => {
      if (!vc.active || !vc.collecting) return;
      vc.collecting = false;
      const cmd = (vc.pendingText || "").trim();
      vc.pendingText = "";
      vc.processing = true;                       // mic stays off while thinking/speaking
      if (vc.rec) { try { vc.rec.stop(); } catch {} }
      if (cmd) {
        avatarSetStatus("thinking", `${currentPersona().name} is thinking…`);
        $("voice-strip-text").textContent = "";
        handleVoiceTurn(cmd);
      } else {
        // bare wake word → greet, then conversation mode opens
        vc.convoUntil = Date.now() + 45000;
        const greet = `Yes? I'm listening — ${currentPersona().name} here. What can I do for you?`;
        addChatMsg("assistant", greet);
        avatarSetStatus("speaking", `${currentPersona().name} is speaking…`);
        Speech.speak(greet, "en", state.speechRate).finally(() => {
          vc.processing = false;
          if (vc.active) {
            avatarSetStatus("listening", "Listening… say “Sharp” or “hello bro”");
            setTimeout(() => { if (vc.active && !vc.rec) startVoiceChat_rec(); }, 300);
          }
        });
      }
    }, 2000);
  }

  function startVoiceChat_rec() {
    const vc = state.voiceChat;
    if (!vc.active || vc.rec) return;
    const lang = vcRecognitionLang();
    vc.rec = Speech.listen({
      lang, continuous: true, interim: true,
      onResult: (text, isFinal, interim) => {
        $("voice-strip-text").textContent = text || "…";
        const vc = state.voiceChat;
        // While Sharp is thinking or speaking, recognized audio is TTS echo —
        // never treat it as a new command (this caused an infinite loop).
        if (vc.processing || Speech.speaking) {
          // Barge-in: speech during TTS playback cuts the reply short.
          if (Speech.speaking && (interim || text)) {
            Speech.stopSpeak();
            vc.echoGuardUntil = Date.now() + 1500;
            avatarSetStatus("listening", "Listening… (interrupted)");
          }
          return;
        }
        if (Date.now() < (vc.echoGuardUntil || 0)) return; // echo tail

        // Mid-command: user is still speaking — keep collecting, reset timer.
        if (vc.collecting) {
          if (interim) { scheduleMicOff(); return; }
          if (!isFinal || !text) return;
          vc.errCount = 0;
          if (STOP_RE.test(text)) { endVoiceConvo(); return; }
          const { hadWake, rest } = stripWake(text);
          const piece = hadWake ? rest : text;
          if (piece) vc.pendingText = (vc.pendingText + " " + piece).trim();
          scheduleMicOff();
          return;
        }

        if (!isFinal || !text) return;
        vc.errCount = 0;
        const { hadWake, rest } = stripWake(text);
        const probe = (hadWake ? rest : text).toLowerCase();
        if (STOP_RE.test(probe)) { endVoiceConvo(); return; }
        // Conversation mode: within 45s of the last turn, no wake word needed.
        if (!hadWake && Date.now() < vc.convoUntil) {
          vc.collecting = true;
          vc.pendingText = text;
          scheduleMicOff();
          return;
        }
        // Every command must start with the wake word — anything else is
        // background speech or delayed TTS echo and is never executed.
        if (!hadWake) {
          $("voice-strip-text").textContent = `${text}  —  (say “Sharp” or “hello bro” first)`;
          return;
        }
        vc.collecting = true;
        vc.pendingText = rest || "";
        scheduleMicOff();
      },
      onError: (msg) => {
        if (/no speech/i.test(msg)) return;   // silence timeout — normal, keep listening
        $("voice-strip-text").textContent = msg;
        vc.errCount = (vc.errCount || 0) + 1;
        if (vc.errCount > 5) {
          stopVoiceChat();
          toast("Speech recognition keeps failing — try the mic button or typing.");
          return;
        }
        if (msg.includes("permission") || msg.includes("not supported")) stopVoiceChat();
      },
      onEnd: () => {
        vc.rec = null;
        if (vc.active && !vc.processing) setTimeout(startVoiceChat_rec, 250);
      },
    });
  }

  function stopVoiceChat() {
    const vc = state.voiceChat;
    vc.active = false;
    vc.processing = false;
    vc.pending = null;
    vc.collecting = false;
    vc.pendingText = "";
    clearTimeout(vc.stopTimer);
    if (vc.rec) { try { vc.rec.stop(); } catch {} vc.rec = null; }
    $("btn-voice-chat").classList.remove("on");
    $("btn-voice-chat").setAttribute("aria-pressed", "false");
    $("voice-strip").classList.add("hidden");
    document.body.classList.remove("vc-live");
    avatarSetStatus("idle", "Idle — say “Sharp”, “hello bro” or tap voice chat");
  }

  /* push-to-talk mic (manual) */
  function assistantMic() {
    if (state.listening) { state.recController && state.recController.stop(); return; }
    if (!Speech.sttSupported()) { toast("Speech recognition isn't supported in this browser. Try Chrome or Edge."); return; }
    const langSel = $("lang-select").value;
    const bcp = langSel === "auto" ? "en-US" : (LANG_BCP47[langSel] || "en-US");
    $("rec-status").textContent = "Listening…";
    $("btn-mic").classList.add("listening");
    avatarSetStatus("listening", "Listening…");
    state.listening = true;
    state.recController = Speech.listen({
      lang: bcp,
      interim: true,
      onResult: (text) => { $("chat-input").value = text; },
      onError: (msg) => { $("rec-status").textContent = msg; },
      onEnd: (finalText) => {
        state.listening = false;
        $("btn-mic").classList.remove("listening");
        $("rec-status").textContent = "";
        if (finalText) sendChat(finalText);
        else if (state.view === "assistant" && !state.voiceChat.active) avatarSetStatus("idle", "Idle");
      },
    });
    if (!state.recController) { state.listening = false; $("btn-mic").classList.remove("listening"); }
  }

  /* ================= BRIDGE ================= */
  function bridgeSpeakerName(sp) {
    const sel = $(sp === "a" ? "bridge-lang-a" : "bridge-lang-b");
    return sel.options[sel.selectedIndex].text;
  }
  function otherSpeaker(sp) { return sp === "a" ? "b" : "a"; }
  function bridgeSpeakerLang(sp) {
    return $(sp === "a" ? "bridge-lang-a" : "bridge-lang-b").value;
  }
  function bridgeLang(code) { return code === "hinglish" ? "hi" : code; }

  function bridgeSetStatus(stateName, text) {
    $("bridge-status-text").textContent = text;
    $("bridge-pulse").className = "pulse-dot" + (stateName ? " " + stateName : "");
  }

  function bridgeAddEntry(sp, original, translated, targetLang) {
    const log = $("bridge-log");
    const entry = el(`<div class="bridge-entry">
      <div class="speaker-tag"></div>
      <div class="original"></div>
      <div class="translated"></div>
      <div class="entry-actions">
        <button class="btn btn-ghost small edit-btn">Edit transcript</button>
        <button class="btn btn-ghost small replay-btn">&#128266; Replay</button>
      </div></div>`);
    entry.querySelector(".speaker-tag").textContent = `Speaker ${sp.toUpperCase()} → ${bridgeSpeakerName(otherSpeaker(sp))}`;
    entry.querySelector(".original").textContent = original;
    entry.querySelector(".translated").textContent = translated;
    entry.querySelector(".replay-btn").onclick = () => speakIfEnabled(translated, targetLang);
    const edit = entry.querySelector(".edit-btn");
    edit.onclick = async () => {
      const corrected = prompt("Correct the transcript:", original);
      if (!corrected || corrected.trim() === original.trim()) return;
      edit.disabled = true;
      try {
        const r = await Api.translate(corrected.trim(), bridgeLang(bridgeSpeakerLang(sp)), bridgeLang(bridgeSpeakerLang(otherSpeaker(sp))));
        entry.querySelector(".original").textContent = corrected.trim();
        entry.querySelector(".translated").textContent = r.translated_text;
        speakIfEnabled(r.translated_text, bridgeLang(bridgeSpeakerLang(otherSpeaker(sp))));
      } catch (e) { toast("Re-translation failed: " + e.message); }
      finally { edit.disabled = false; }
    };
    log.appendChild(entry);
    log.scrollTop = log.scrollHeight;
    state.bridge.entries.push({ sp, original, translated });
    return entry;
  }

  async function bridgeProcess(text) {
    const b = state.bridge;
    if (!text || b.paused) return;
    const sp = b.active;
    const srcLang = bridgeSpeakerLang(sp);
    const tgtSp = otherSpeaker(sp);
    const tgtLang = bridgeSpeakerLang(tgtSp);
    bridgeSetStatus("translating", `Translating for Speaker ${tgtSp.toUpperCase()}…`);
    try {
      const r = await Api.translate(text, bridgeLang(srcLang), bridgeLang(tgtLang));
      bridgeAddEntry(sp, text, r.translated_text, tgtLang);
      bridgeSetStatus("speaking", `Speaking to Speaker ${tgtSp.toUpperCase()}…`);
      if (state.voiceEnabled) {
        await Speech.speak(r.translated_text, tgtLang, state.speechRate);
      } else {
        await new Promise(r2 => setTimeout(r2, 400));
      }
      b.active = tgtSp;
      $("turn-a").classList.toggle("active", b.active === "a");
      $("turn-b").classList.toggle("active", b.active === "b");
      bridgeSetStatus("", `Ready — Speaker ${b.active.toUpperCase()} (${bridgeSpeakerName(b.active)}), tap the mic`);
    } catch (e) {
      bridgeSetStatus("", "Translation failed: " + e.message);
      toast("Translation failed. You can retry or type the message.");
    }
  }

  function bridgeMic() {
    const b = state.bridge;
    if (b.listening) { b.recController && b.recController.stop(); return; }
    if (b.paused) { toast("Bridge is paused. Resume first."); return; }
    if (Speech.speaking) { toast("The translated reply is still playing — please wait a moment."); return; }
    if (!Speech.sttSupported()) { toast("Speech recognition isn't supported in this browser."); return; }
    const lang = bridgeSpeakerLang(b.active);
    const bcp = LANG_BCP47[lang] || "en-US";
    $("bridge-rec-status").textContent = `Listening for Speaker ${b.active.toUpperCase()} (${bridgeSpeakerName(b.active)})…`;
    $("bridge-mic").classList.add("listening");
    b.listening = true;
    bridgeSetStatus("listening", `Listening to Speaker ${b.active.toUpperCase()}…`);
    b.recController = Speech.listen({
      lang: bcp,
      interim: true,
      onResult: (text) => { $("bridge-input").value = text; },
      onError: (msg) => { $("bridge-rec-status").textContent = msg; bridgeSetStatus("", msg); },
      onEnd: (finalText) => {
        b.listening = false;
        $("bridge-mic").classList.remove("listening");
        $("bridge-rec-status").textContent = "";
        if (finalText) bridgeProcess(finalText);
        else bridgeSetStatus("", `Ready — Speaker ${b.active.toUpperCase()}, tap the mic`);
      },
    });
    if (!b.recController) { b.listening = false; $("bridge-mic").classList.remove("listening"); }
  }

  function bridgeInit() {
    $("turn-a").onclick = () => { state.bridge.active = "a"; $("turn-a").classList.add("active"); $("turn-b").classList.remove("active"); };
    $("turn-b").onclick = () => { state.bridge.active = "b"; $("turn-b").classList.add("active"); $("turn-a").classList.remove("active"); };
    $("bridge-mic").onclick = bridgeMic;
    $("bridge-send").onclick = () => {
      const v = $("bridge-input").value;
      $("bridge-input").value = "";
      bridgeProcess(v);
    };
    $("bridge-input").addEventListener("keydown", e => { if (e.key === "Enter") $("bridge-send").click(); });
    $("bridge-pause").onclick = () => {
      state.bridge.paused = !state.bridge.paused;
      $("bridge-pause").textContent = state.bridge.paused ? "Resume" : "Pause";
      if (state.bridge.paused) {
        Speech.stopSpeak();
        if (state.bridge.recController) state.bridge.recController.stop();
        bridgeSetStatus("", "Paused");
      } else {
        bridgeSetStatus("", `Ready — Speaker ${state.bridge.active.toUpperCase()}, tap the mic`);
      }
    };
    $("bridge-clear").onclick = () => {
      state.bridge.entries = [];
      $("bridge-log").innerHTML = "";
      toast("Bridge conversation cleared.");
    };
  }

  /* ================= DOCUMENTS ================= */
  async function loadDocuments() {
    try {
      const d = await Api.documents();
      const ul = $("doc-list");
      ul.innerHTML = "";
      if (!d.documents.length) { ul.innerHTML = '<li class="muted">No documents yet.</li>'; return; }
      for (const doc of d.documents) {
        const li = el(`<li><span class="doc-name" title="${escapeHtml(doc.filename)}">${escapeHtml(doc.filename)}</span>
          <span><button class="btn btn-ghost small use-doc">Use</button>
          <button class="btn btn-danger small del-doc">✕</button></span></li>`);
        li.querySelector(".use-doc").onclick = () => selectDocument(doc);
        li.querySelector(".del-doc").onclick = async () => {
          if (!confirm(`Delete "${doc.filename}"?`)) return;
          try { await Api.delDocument(doc.id); loadDocuments(); if (state.currentDoc && state.currentDoc.id === doc.id) { $("doc-chat").classList.add("hidden"); $("doc-empty").classList.remove("hidden"); } }
          catch (e) { toast(e.message); }
        };
        ul.appendChild(li);
      }
    } catch (e) { toast("Couldn't load documents: " + e.message); }
  }

  function selectDocument(doc) {
    state.currentDoc = doc;
    $("doc-empty").classList.add("hidden");
    $("doc-chat").classList.remove("hidden");
    $("doc-title").textContent = `${doc.filename}${doc.pages ? ` · ${doc.pages} pages` : ""}`;
    $("doc-log").innerHTML = "";
    addDocMsg("assistant", `Loaded "${doc.filename}". Ask me anything about its content — I can also explain sections in your language.`);
    $("doc-input").focus();
  }

  function addDocMsg(role, text) {
    const log = $("doc-log");
    const wrap = el(`<div class="msg msg-${role}"><div><div class="msg-bubble"></div></div></div>`);
    wrap.querySelector(".msg-bubble").textContent = text;
    log.appendChild(wrap);
    log.scrollTop = log.scrollHeight;
    return wrap;
  }

  async function askDocument() {
    const q = $("doc-input").value.trim();
    if (!q || !state.currentDoc) return;
    $("doc-input").value = "";
    addDocMsg("user", q);
    const thinking = addDocMsg("assistant", "…");
    const lang = $("lang-select").value;
    try {
      const r = await Api.askDocument(state.currentDoc.id, q, lang === "auto" ? null : lang);
      thinking.querySelector(".msg-bubble").textContent = r.answer;
      speakIfEnabled(r.answer, r.language);
    } catch (e) {
      thinking.querySelector(".msg-bubble").textContent = "Error: " + e.message;
    }
  }

  function docsInit() {
    $("doc-upload").onclick = async () => {
      const f = $("doc-file").files[0];
      if (!f) { toast("Choose a PDF or TXT file first."); return; }
      $("doc-upload-status").textContent = "Uploading…";
      try {
        const doc = await Api.uploadDocument(f);
        $("doc-upload-status").textContent = `Uploaded "${doc.filename}".`;
        loadDocuments();
        selectDocument(doc);
      } catch (e) {
        $("doc-upload-status").textContent = "Upload failed: " + e.message;
      }
    };
    $("doc-ask").onclick = askDocument;
    $("doc-input").addEventListener("keydown", e => { if (e.key === "Enter") askDocument(); });
    $("doc-mic").onclick = () => {
      if (!Speech.sttSupported()) { toast("Speech recognition not supported."); return; }
      Speech.listen({
        lang: "en-US", interim: true,
        onResult: t => { $("doc-input").value = t; },
        onError: m => toast(m),
        onEnd: t => { if (t) askDocument(); },
      });
    };
  }

  /* ================= LEARNING ================= */
  function addLearnMsg(role, text) {
    const log = $("learn-log");
    const wrap = el(`<div class="msg msg-${role}"><div><div class="msg-bubble"></div></div></div>`);
    wrap.querySelector(".msg-bubble").textContent = text;
    log.appendChild(wrap);
    log.scrollTop = log.scrollHeight;
  }

  async function learnSend() {
    const t = $("learn-chat-input").value.trim();
    if (!t) return;
    $("learn-chat-input").value = "";
    addLearnMsg("user", t);
    const think = el(`<div class="msg msg-assistant"><div><div class="msg-bubble">…</div></div></div>`);
    $("learn-log").appendChild(think);
    try {
      const r = await Api.chat(t, state.learnSessionId, "en");
      think.querySelector(".msg-bubble").textContent = r.reply;
      speakIfEnabled(r.reply, "en");
    } catch (e) {
      think.querySelector(".msg-bubble").textContent = "Error: " + e.message;
    }
  }

  function learnInit() {
    $("learn-send").onclick = learnSend;
    $("learn-chat-input").addEventListener("keydown", e => { if (e.key === "Enter") learnSend(); });
    $("learn-check").onclick = async () => {
      const s = $("learn-input").value.trim();
      if (!s) return;
      $("learn-feedback").style.display = "block";
      $("learn-feedback").textContent = "Checking…";
      try {
        const r = await Api.learnCorrect(s, "hinglish");
        $("learn-feedback").textContent = r.feedback;
        speakIfEnabled(r.feedback, "hinglish");
      } catch (e) {
        $("learn-feedback").textContent = "Error: " + e.message;
      }
    };
    $("learn-mic").onclick = () => {
      if (!Speech.sttSupported()) { toast("Speech recognition not supported."); return; }
      Speech.listen({
        lang: "en-US", interim: true,
        onResult: t => { $("learn-input").value = t; },
        onError: m => toast(m),
        onEnd: t => { if (t) $("learn-check").click(); },
      });
    };
  }

  /* ================= PLANNER ================= */
  function prioBadge(p) {
    return `<span class="prio-${p === "high" ? "high" : p === "low" ? "low" : ""}">${p}</span>`;
  }

  async function loadTasks() {
    try {
      const d = await Api.tasks();
      const ul = $("task-list");
      ul.innerHTML = "";
      if (!d.tasks.length) { ul.innerHTML = '<li class="muted">No pending tasks.</li>'; return; }
      for (const t of d.tasks) {
        const li = el(`<li>
          <input type="checkbox" class="task-done" aria-label="Mark done" ${t.done ? "checked" : ""} ${t.done ? "disabled" : ""}/>
          <span class="grow">${escapeHtml(t.title)} ${t.due_date ? `<span class="due">· ${t.due_date}</span>` : ""}</span>
          ${prioBadge(t.priority)}
          <button class="btn btn-danger small task-del">✕</button></li>`);
        li.querySelector(".task-done").onchange = async (e) => {
          try { await Api.patchTask(t.id, { done: e.target.checked ? 1 : 0 }); if (e.target.checked) loadTasks(); }
          catch (err) { toast(err.message); }
        };
        li.querySelector(".task-del").onclick = async () => {
          if (!confirm(`Delete task "${t.title}"?`)) return;
          try { await Api.delTask(t.id); loadTasks(); } catch (e) { toast(e.message); }
        };
        ul.appendChild(li);
      }
    } catch (e) { toast(e.message); }
  }

  async function loadReminders() {
    try {
      const d = await Api.reminders();
      const ul = $("rem-list");
      ul.innerHTML = "";
      if (!d.reminders.length) { ul.innerHTML = '<li class="muted">No reminders.</li>'; return; }
      for (const r of d.reminders) {
        const dt = new Date(r.due_at);
        const li = el(`<li>
          <span class="grow">${escapeHtml(r.title)} <span class="due">· ${dt.toLocaleString()}</span></span>
          <button class="btn btn-danger small rem-del">✕</button></li>`);
        li.querySelector(".rem-del").onclick = async () => {
          if (!confirm(`Delete reminder "${r.title}"?`)) return;
          try { await Api.delReminder(r.id); loadReminders(); } catch (e) { toast(e.message); }
        };
        ul.appendChild(li);
      }
    } catch (e) { toast(e.message); }
  }

  function plannerInit() {
    $("task-form").onsubmit = async (e) => {
      e.preventDefault();
      const title = $("task-title").value.trim();
      if (!title) return;
      try {
        await Api.addTask(title, $("task-priority").value, $("task-due").value || null);
        $("task-title").value = ""; $("task-due").value = "";
        loadTasks();
      } catch (err) { toast(err.message); }
    };
    $("rem-form").onsubmit = async (e) => {
      e.preventDefault();
      const title = $("rem-title").value.trim();
      const due = $("rem-due").value;
      if (!title || !due) return;
      try {
        await Api.addReminder(title, new Date(due).toISOString(), null);
        $("rem-title").value = ""; $("rem-due").value = "";
        loadReminders();
      } catch (err) { toast(err.message); }
    };
  }

  /* ================= SETTINGS ================= */
  function settingsInit() {
    $("set-theme").onchange = (e) => {
      document.documentElement.dataset.theme = e.target.value;
      localStorage.setItem("sharp_theme", e.target.value);
      saveSetting("theme", e.target.value);
    };
    $("set-textsize").onchange = (e) => {
      localStorage.setItem("sharp_textsize", e.target.value);
      applySettingsToUI();
      saveSetting("text_size", e.target.value);
    };
    $("set-contrast").onchange = (e) => {
      if (e.target.checked) document.documentElement.dataset.contrast = "high";
      else delete document.documentElement.dataset.contrast;
      localStorage.setItem("sharp_contrast", e.target.checked ? "1" : "0");
      saveSetting("high_contrast", e.target.checked ? "1" : "0");
    };
    $("set-voice").onchange = (e) => {
      state.voiceEnabled = e.target.checked;
      saveSetting("voice_enabled", e.target.checked ? "1" : "0");
      if (!e.target.checked) Speech.stopSpeak();
    };
    $("set-rate").oninput = (e) => {
      state.speechRate = parseFloat(e.target.value);
      $("set-rate-val").textContent = state.speechRate.toFixed(1);
      saveSetting("speech_rate", String(state.speechRate));
    };
    $("btn-delete-data").onclick = async () => {
      if (!confirm("Delete ALL reminders, tasks, documents and settings? This cannot be undone.")) return;
      if (!confirm("Are you absolutely sure?")) return;
      try {
        await Api.deleteAllData();
        state.sessionId = crypto.randomUUID().slice(0, 16);
        state.learnSessionId = crypto.randomUUID().slice(0, 16);
        localStorage.setItem("sharp_session", state.sessionId);
        localStorage.setItem("sharp_learn_session", state.learnSessionId);
        toast("All data deleted.");
        loadTasks(); loadReminders(); loadDocuments();
      } catch (e) { toast(e.message); }
    };
  }

  /* ================= chat history (persisted) ================= */
  async function loadHistory() {
    try {
      const h = await Api.history(state.sessionId);
      if (h.messages && h.messages.length) {
        $("chat-log").innerHTML = "";
        for (const m of h.messages) addChatMsg(m.role, m.content);
      }
    } catch { /* history is best-effort */ }
  }

  /* ================= boot ================= */
  function fitViewport() {
    // Track the *visible* viewport so mobile browser chrome and the on-screen
    // keyboard resize the app instead of covering the composer.
    const h = window.visualViewport ? window.visualViewport.height : window.innerHeight;
    document.documentElement.style.setProperty("--app-h", h + "px");
    if (window.visualViewport && window.visualViewport.offsetTop > 0)
      window.scrollTo(0, 0);
  }

  function init() {
    Speech.init();
    fitViewport();
    if (window.visualViewport) window.visualViewport.addEventListener("resize", fitViewport);
    window.addEventListener("resize", fitViewport);
    window.addEventListener("orientationchange", () => setTimeout(fitViewport, 120));
    // iOS: keep the focused input above the keyboard
    document.addEventListener("focusin", e => {
      if (e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName))
        setTimeout(() => e.target.scrollIntoView({ block: "center", behavior: "smooth" }), 300);
    });
    renderAvatar();
    initAvatarPicker();
    applySettingsToUI();
    loadSettings();
    loadHistory();
    checkHealth();
    setInterval(checkHealth, 60000);

    document.querySelectorAll(".nav-btn").forEach(b => b.onclick = () => switchView(b.dataset.view));

    $("btn-send").onclick = () => { sendChat($("chat-input").value); $("chat-input").value = ""; };
    $("chat-input").addEventListener("keydown", e => { if (e.key === "Enter") $("btn-send").click(); });
    $("btn-mic").onclick = assistantMic;
    $("btn-voice-chat").onclick = () => { state.voiceChat.active ? stopVoiceChat() : startVoiceChat(); };
    $("btn-clear-chat").onclick = async () => {
      $("chat-log").innerHTML = '<div class="msg msg-assistant"><div class="msg-bubble">Conversation cleared. How can I help?</div></div>';
      try { await Api.clearChat(state.sessionId); } catch {}
    };

    bridgeInit();
    docsInit();
    learnInit();
    plannerInit();
    settingsInit();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
