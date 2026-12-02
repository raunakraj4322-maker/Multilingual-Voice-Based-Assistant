/* API client for the Vaani backend. */
const Api = {
  async req(method, path, body) {
    const opts = { method, headers: {} };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(path, opts);
    let data = null;
    try { data = await res.json(); } catch { /* empty */ }
    if (!res.ok) {
      const msg = (data && (data.detail || data.message)) || `Request failed (${res.status})`;
      const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
      err.status = res.status;
      throw err;
    }
    return data;
  },
  get: (p) => Api.req("GET", p),
  post: (p, b) => Api.req("POST", p, b ?? {}),
  patch: (p, b) => Api.req("PATCH", p, b),
  del: (p) => Api.req("DELETE", p),

  chat: (message, sessionId, language) =>
    Api.post("/api/chat", { message, session_id: sessionId, language }),
  clearChat: (sessionId) => Api.post("/api/chat/clear", { session_id: sessionId }),
  history: (sessionId, limit = 300) =>
    Api.get(`/api/history?session_id=${encodeURIComponent(sessionId)}&limit=${limit}`),
  openApp: (app) => Api.post("/api/open", { app }),
  pcControl: (action) => Api.post("/api/pc", { action }),
  closeApp: (app) => Api.post("/api/close", { app }),
  translate: (text, source, target) =>
    Api.post("/api/translate", { text, source, target }),
  health: () => Api.get("/api/health"),
  languages: () => Api.get("/api/languages"),

  reminders: (all) => Api.get(`/api/reminders${all ? "?all=true" : ""}`),
  addReminder: (title, due_at, recur) => Api.post("/api/reminders", { title, due_at, recur }),
  patchReminder: (id, patch) => Api.patch(`/api/reminders/${id}`, patch),
  delReminder: (id) => Api.del(`/api/reminders/${id}`),

  tasks: (all) => Api.get(`/api/tasks${all ? "?all=true" : ""}`),
  addTask: (title, priority, due_date) => Api.post("/api/tasks", { title, priority, due_date }),
  patchTask: (id, patch) => Api.patch(`/api/tasks/${id}`, patch),
  delTask: (id) => Api.del(`/api/tasks/${id}`),

  documents: () => Api.get("/api/documents"),
  uploadDocument: async (file) => {
    const fd = new FormData();
    fd.append("file", file);
    const res = await fetch("/api/documents", { method: "POST", body: fd });
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new Error((data && data.detail) || `Upload failed (${res.status})`);
    return data;
  },
  askDocument: (document_id, question, language) =>
    Api.post("/api/documents/ask", { document_id, question, language }),
  delDocument: (id) => Api.del(`/api/documents/${id}`),

  learnCorrect: (sentence, target) => Api.post("/api/learn/correct", { sentence, target }),

  settings: () => Api.get("/api/settings"),
  setSetting: (key, value) => Api.post("/api/settings", { key, value }),
  deleteAllData: () => Api.del("/api/data/all"),
};
