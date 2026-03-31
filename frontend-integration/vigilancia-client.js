const RECONNECT_BASE_MS  = 1_000;
const RECONNECT_MAX_MS   = 30_000;
const RECONNECT_FACTOR   = 2;

export class VigilanciaWS {
  /** @param {string} baseUrl  - e.g. 'http://192.168.1.200'  */
  /** @param {string} token    - JWT from /api/auth/token      */
  constructor(baseUrl, token) {
    this._baseUrl   = baseUrl.replace(/^http/, 'ws');
    this._token     = token;
    this._listeners = {};   // event_type → [callback, ...]
    this._ws        = null;
    this._retryMs   = RECONNECT_BASE_MS;
    this._stopped   = false;
  }

  // ── Public API ──────────────────────────────────────────────────
  connect() {
    this._stopped = false;
    this._open();
  }

  disconnect() {
    this._stopped = true;
    this._ws?.close();
  }

  /** Register a listener for a specific event type.
   *  Types: 'alerts' | 'camera_state' | 'ping'
   */
  on(type, callback) {
    if (!this._listeners[type]) this._listeners[type] = [];
    this._listeners[type].push(callback);
    return this;   // chainable
  }

  off(type, callback) {
    this._listeners[type] = (this._listeners[type] || []).filter(cb => cb !== callback);
  }

  updateToken(token) {
    this._token = token;
  }

  // ── Internal ────────────────────────────────────────────────────
  _open() {
    const url = `${this._baseUrl}/ws/live?token=${encodeURIComponent(this._token)}`;
    this._ws = new WebSocket(url);

    this._ws.onopen = () => {
      console.info('[VigilanciaWS] Connected');
      this._retryMs = RECONNECT_BASE_MS;
    };

    this._ws.onmessage = ({ data }) => {
      try {
        const { type, data: payload } = JSON.parse(data);
        this._emit(type, payload);
      } catch (e) {
        console.warn('[VigilanciaWS] Parse error', e);
      }
    };

    this._ws.onclose = ({ code }) => {
      if (this._stopped) return;
      if (code === 4001) {
        console.error('[VigilanciaWS] Auth failed — token invalid or expired');
        this._emit('auth_error', { code });
        return;
      }
      console.warn(`[VigilanciaWS] Closed (${code}) — reconnecting in ${this._retryMs}ms`);
      setTimeout(() => this._open(), this._retryMs);
      this._retryMs = Math.min(this._retryMs * RECONNECT_FACTOR, RECONNECT_MAX_MS);
    };

    this._ws.onerror = (err) => {
      console.error('[VigilanciaWS] Error', err);
    };
  }

  _emit(type, payload) {
    (this._listeners[type] || []).forEach(cb => {
      try { cb(payload); } catch (e) { console.error('[VigilanciaWS] Listener error', e); }
    });
  }
}


// ── REST API helpers ───────────────────────────────────────────────
export class VigilanciaAPI {
  constructor(baseUrl, token) {
    this._base  = baseUrl + '/api';
    this._token = token;
  }

  updateToken(token) { this._token = token; }

  _headers() {
    return {
      'Authorization': `Bearer ${this._token}`,
      'Content-Type':  'application/json',
    };
  }

  async _get(path, params = {}) {
    const url = new URL(this._base + path);
    Object.entries(params).forEach(([k, v]) => {
      if (Array.isArray(v)) v.forEach(val => url.searchParams.append(k, val));
      else if (v !== undefined && v !== null) url.searchParams.set(k, v);
    });
    const res = await fetch(url, { headers: this._headers() });
    if (!res.ok) throw new Error(`API ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async _patch(path, body) {
    const res = await fetch(this._base + path, {
      method:  'PATCH',
      headers: this._headers(),
      body:    JSON.stringify(body),
    });
    if (!res.ok) throw new Error(`API ${res.status}: ${await res.text()}`);
    return res.json();
  }

  // ── Auth ──────────────────────────────────────────────────────
  static async login(baseUrl, username, password) {
    const form = new FormData();
    form.append('username', username);
    form.append('password', password);
    const res = await fetch(`${baseUrl}/api/auth/token`, { method: 'POST', body: form });
    if (!res.ok) throw new Error('Login failed');
    return res.json();   // { access_token, role, username }
  }

  // ── Cameras ───────────────────────────────────────────────────
  getCameras()            { return this._get('/cameras'); }
  getCamera(id)           { return this._get(`/cameras/${id}`); }

  // ── Alerts ────────────────────────────────────────────────────
  getActiveAlerts()       { return this._get('/alerts/active'); }
  getAlert(id)            { return this._get(`/alerts/${id}`); }

  listAlerts(filters = {}) {
    return this._get('/alerts', filters);
    // filters: { camera_id, crime_type[], severity[], validation[],
    //            date_from, date_to, search, page, page_size }
  }

  validateAlert(id, status) {
    return this._patch(`/alerts/${id}/validate`, { status });
  }

  // ── Metrics ───────────────────────────────────────────────────
  getSystemMetrics()      { return this._get('/metrics/system'); }
  getCameraMetrics()      { return this._get('/metrics/cameras'); }

  // ── Export ────────────────────────────────────────────────────
  exportAlertsExcel(filters = {}) {
    const url = new URL(this._base + '/export/alerts/excel');
    Object.entries(filters).forEach(([k, v]) => {
      if (Array.isArray(v)) v.forEach(val => url.searchParams.append(k, val));
      else if (v !== undefined && v !== null) url.searchParams.set(k, v);
    });
    // Trigger download
    const a = document.createElement('a');
    a.href = url.toString();
    a.click();
  }

  exportAlertZip(alertId) {
    const url = `${this._base}/export/alerts/${alertId}/zip`;
    const a = document.createElement('a');
    a.href = url;
    a.click();
  }
}
