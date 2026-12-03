/* Speech: STT (Web Speech API) + TTS helpers with persona voice support. */

const LANG_BCP47 = {
  en: "en-US", hi: "hi-IN", ta: "ta-IN", te: "te-IN", ur: "ur-PK", bn: "bn-IN", hinglish: "hi-IN",
};

const FEMALE_VOICE_HINTS = ["zira","susan","hazel","eva","karen","moira","fiona","victoria","serena","allison","ava","joana","tessa","samantha","veena","heera","lekha","swara","female","woman"];
const MALE_VOICE_HINTS = ["david","mark","daniel","alex","fred","gordon","rishi","male","man "];

const Speech = {
  recognition: null,
  speaking: false,
  _voices: [],
  genderPref: null,          // "female" | "male" | null — set by avatar persona
  onSpeakStart: null,
  onSpeakEnd: null,

  supported() {
    return !!(window.SpeechRecognition || window.webkitSpeechRecognition);
  },
  sttSupported() { return this.supported(); },
  ttsSupported() { return "speechSynthesis" in window; },

  init() {
    if (this.ttsSupported()) {
      this._voices = speechSynthesis.getVoices();
      speechSynthesis.onvoiceschanged = () => { this._voices = speechSynthesis.getVoices(); };
    }
  },

  _voiceScore(v, lang, gender) {
    const want = LANG_BCP47[lang] || "en-US";
    const prefix = want.split("-")[0];
    let score = 0;
    if (v.lang === want) score += 100;
    else if (v.lang && v.lang.toLowerCase().startsWith(prefix)) score += 50;
    else return -1;
    const name = (v.name || "").toLowerCase();
    if (gender === "female" && FEMALE_VOICE_HINTS.some(h => name.includes(h))) score += 30;
    if (gender === "male" && MALE_VOICE_HINTS.some(h => name.includes(h))) score += 30;
    if (gender === "female" && MALE_VOICE_HINTS.some(h => name.includes(h))) score -= 10;
    if (gender === "male" && FEMALE_VOICE_HINTS.some(h => name.includes(h))) score -= 10;
    return score;
  },

  /** Pick best voice for a language + optional persona gender. */
  pickVoice(lang) {
    let best = null, bestScore = -1;
    for (const v of this._voices) {
      const s = this._voiceScore(v, lang, this.genderPref);
      if (s > bestScore) { bestScore = s; best = v; }
    }
    return bestScore > 0 ? best : null;
  },

  /** Speak text; resolves when done. Hooks: onSpeakStart/onSpeakEnd for avatar anim. */
  speak(text, lang = "en", rate = 1.0) {
    if (!this.ttsSupported() || !text) return Promise.resolve();
    return new Promise((resolve) => {
      const done = () => {
        this.speaking = false;
        this.onSpeakEnd && this.onSpeakEnd();
        resolve();
      };
      try {
        speechSynthesis.cancel();
        const u = new SpeechSynthesisUtterance(text);
        u.lang = LANG_BCP47[lang] || "en-US";
        const v = this.pickVoice(lang);
        if (v) u.voice = v;
        u.rate = rate;
        u.onstart = () => { this.speaking = true; this.onSpeakStart && this.onSpeakStart(); };
        u.onend = done;
        u.onerror = done;
        speechSynthesis.speak(u);
        // Fallback if onstart never fires
        setTimeout(() => { if (!this.speaking) { this.speaking = true; this.onSpeakStart && this.onSpeakStart(); } }, 150);
      } catch {
        done();
      }
    });
  },

  stopSpeak() {
    if (this.ttsSupported()) speechSynthesis.cancel();
    this.speaking = false;
    this.onSpeakEnd && this.onSpeakEnd();
  },

  /**
   * Start speech recognition.
   * opts: { lang, continuous, interim, onResult(text,isFinal,interim), onError(msg), onEnd() }
   */
  listen(opts = {}) {
    if (!this.supported()) {
      opts.onError && opts.onError("Voice input isn't supported in this browser. Use Chrome (Android/desktop) or Edge — typing works everywhere.");
      return null;
    }
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    const rec = new SR();
    rec.lang = opts.lang || "en-US";
    rec.continuous = !!opts.continuous;
    rec.interimResults = !!opts.interim;
    rec.maxAlternatives = 1;

    let finalText = "";
    rec.onresult = (e) => {
      let interim = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) finalText += r[0].transcript + " ";
        else interim += r[0].transcript;
      }
      opts.onResult && opts.onResult((finalText + interim).trim(), !!finalText, interim);
    };
    rec.onerror = (e) => {
      if (e.error === "aborted") return;   // intentional stop() — not an error
      let msg = "Speech recognition error";
      if (e.error === "not-allowed" || e.error === "service-not-allowed")
        msg = "Microphone permission denied. Please allow mic access or type instead.";
      else if (e.error === "no-speech") msg = "No speech detected. Try again.";
      else if (e.error === "network") msg = "Speech service network error. Check your connection.";
      else if (e.error === "language-not-supported") msg = "This language isn't supported for recognition here. Try typing.";
      else if (e.error === "audio-capture") msg = "Microphone not available — close other apps using the mic and check Windows Settings → Privacy → Microphone (allow desktop apps).";
      opts.onError && opts.onError(msg);
    };
    rec.onend = () => opts.onEnd && opts.onEnd(finalText.trim());
    try {
      rec.start();
    } catch (e) {
      opts.onError && opts.onError("Could not start microphone: " + e.message);
      return null;
    }
    return { stop: () => { try { rec.stop(); } catch {} }, rec };
  },
};

/* ---------- shared helpers ---------- */
function el(html) {
  const t = document.createElement("template");
  t.innerHTML = html.trim();
  return t.content.firstElementChild;
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function toast(msg, ms = 3500) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.add("hidden"), ms);
}
