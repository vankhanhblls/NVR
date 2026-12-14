let TOKEN = localStorage.getItem('nvr_token') || '';
let CURRENT_USER = null;
let CAMERAS = [];
let GRID_SIZE = 4;
let VIDEO_FIT = 'contain';
let CURRENT_TAB = 'live';
let SELECTED_CAM_ID = null;
let CURRENT_BROWSE_PATH = '';
let CURRENT_PARENT_PATH = null;
let SELECTED_DISK_META = { device: '', mountpoint: '', fstype: '' };
let SCHEDULE_STATE = {};
let RBAC_DATA = null;

function hasPerm(key) {
  if (!CURRENT_USER) return false;
  if (CURRENT_USER.role === 'admin') return true;
  return (CURRENT_USER.permissions || []).includes(key);
}

function applyUiPermissions() {
  const tabMap = { live: 'live_view', playback: 'playback', 'motion-preview': 'events_view', events: 'events_view' };
  document.querySelectorAll('.nav-tab').forEach((el) => {
    const req = tabMap[el.dataset.tab];
    if (req) el.style.display = hasPerm(req) ? 'flex' : 'none';
  });
  const paneMap = {
    's-cameras': 'camera_manage',
    's-recconfig': 'record_config',
    's-ai': 'record_config',
    's-storage': 'storage_manage',
    's-p2p': 'system_manage',
    's-schedule': 'record_config',
    's-system': 'system_manage',
  };
  document.querySelectorAll('.snav-item').forEach((el) => {
    const req = paneMap[el.dataset.pane];
    if (req) el.style.display = hasPerm(req) ? 'flex' : 'none';
  });
}

function formatRecBadge(c) {
  const modeMap = {
    continuous: ['● REC Liên tục', 'pill-red'],
    motion: ['● REC Chuyển động', 'pill-amber'],
    schedule: ['● REC Theo lịch', 'pill-green'],
    manual: ['● REC Thủ công', 'pill-red'],
    off: ['Tắt ghi', ''],
  };
  const [label, cls] = modeMap[c.record_mode] || [c.record_mode, ''];
  return `<span class="pill ${c.is_recording ? cls : ''}">${c.is_recording ? label : 'Tắt ghi'}</span>`;
}

// ---------- Utilities ----------
function togglePw(id, btn) {
  const el = document.getElementById(id);
  if (!el) return;
  const isPw = el.type === 'password';
  el.type = isPw ? 'text' : 'password';
  if (btn) btn.textContent = isPw ? '🙈' : '👁️';
}

function showToast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.style.display = 'block';
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => (t.style.display = 'none'), 3000);
}

async function api(url, opts = {}) {
  opts.headers = opts.headers || {};
  if (TOKEN) opts.headers['Authorization'] = 'Bearer ' + TOKEN;
  if (opts.body && typeof opts.body === 'object') {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(opts.body);
  }
  const res = await fetch(url, opts);
  if (res.status === 401) {
    TOKEN = '';
    localStorage.removeItem('nvr_token');
    document.getElementById('loginOverlay').style.display = 'flex';
    throw new Error('Unauthorized');
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || 'Lỗi API');
  return data;
}

function closeModal(id) {
  document.getElementById(id).classList.remove('open');
}

// ---------- Auth ----------
async function doLogin() {
  const username = document.getElementById('loginUser').value.trim();
  const password = document.getElementById('loginPass').value;
  const errEl = document.getElementById('loginErr');
  errEl.style.display = 'none';
  try {
    const data = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    }).then(async (r) => {
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Đăng nhập thất bại');
      return d;
    });
    TOKEN = data.token;
    CURRENT_USER = data.user;
    localStorage.setItem('nvr_token', TOKEN);
    document.getElementById('currentUser').textContent = `${data.user.username} (${data.user.role})`;
    document.getElementById('loginOverlay').style.display = 'none';
    applyUiPermissions();
    initApp();
  } catch (e) {
    errEl.textContent = e.message;
    errEl.style.display = 'block';
  }
}

async function doLogout() {
  try { await api('/api/auth/logout', { method: 'POST' }); } catch {}
  TOKEN = '';
  localStorage.removeItem('nvr_token');
  location.reload();
}

// ---------- Navigation ----------
function switchTab(tab) {
  CURRENT_TAB = tab;
  document.querySelectorAll('.nav-tab').forEach((el) => el.classList.toggle('active', el.dataset.tab === tab));
  document.querySelectorAll('.view-section').forEach((el) => el.classList.toggle('active', el.id === 'tab-' + tab));
  // Pause Live MJPEG streams when leaving Live tab to save CPU/bandwidth; resume when returning
  if (tab === 'live') {
    renderVideoGrid();
  } else {
    document.querySelectorAll('#videoGrid img').forEach((img) => { img.src = ''; });
  }
  if (tab === 'playback') initPlaybackTab();
  if (tab === 'motion-preview') loadMotionPreviews();
  if (tab === 'events') loadEvents();
  if (tab === 'settings') {
    loadCameras();
    loadStorageData();
    loadSystemInfo();
    loadUsers();
  }
}

function switchSettingPane(paneId) {
  document.querySelectorAll('.snav-item').forEach((el) => el.classList.toggle('active', el.dataset.pane === paneId));
  document.querySelectorAll('.settings-pane').forEach((el) => el.classList.toggle('active', el.id === paneId));
  if (paneId === 's-recconfig') loadRecordConfigForm();
  if (paneId === 's-ai') loadAiConfigForm();
  if (paneId === 's-storage') loadStorageData();
  if (paneId === 's-p2p') loadP2pConfig();
  if (paneId === 's-schedule') loadSchedule();
  if (paneId === 's-system') { loadSystemInfo(); loadUsers(); loadRbacMatrix(); }
}

// ---------- Live View ----------
async function loadCameras() {
  const data = await api('/api/cameras');
  CAMERAS = data.cameras || [];
  renderLiveSidebar();
  renderVideoGrid();
  renderSettingsCameras();
  populateCameraSelects();
}

function renderLiveSidebar() {
  const el = document.getElementById('liveCamList');
  el.innerHTML = CAMERAS.map((c) => `
    <div class="cam-item ${SELECTED_CAM_ID === c.id ? 'selected' : ''}" onclick="selectCamera(${c.id})">
      <div style="overflow:hidden;">
        <div>
          <span class="dot ${c.enabled ? 'dot-green' : 'dot-red'}"></span>
          <span>${c.name}</span>
        </div>
        <div style="font-size:10px;color:var(--text-muted);margin-left:14px;">
          ${c.enabled ? 'Online' : 'Offline'} · ${c.protocol} · ${c.resolution || '1080P'}
        </div>
      </div>
      <span style="font-size:10px;white-space:nowrap;color:${c.is_recording ? '#ef4444' : '#64748b'};">${c.is_recording ? '● REC' : 'OFF'}</span>
    </div>
  `).join('');
}

function setGrid(size, focusCamId = null) {
  GRID_SIZE = size;
  if (focusCamId) SELECTED_CAM_ID = focusCamId;
  [1, 4, 9, 16].forEach((s) => {
    const b = document.getElementById('gridBtn-' + s);
    if (b) b.classList.toggle('btn-primary', s === size);
  });
  const grid = document.getElementById('videoGrid');
  grid.className = 'video-grid grid-' + size;
  renderVideoGrid();
}

function toggleVideoFit() {
  VIDEO_FIT = VIDEO_FIT === 'contain' ? 'cover' : 'contain';
  const btn = document.getElementById('fitModeBtn');
  if (btn) btn.textContent = VIDEO_FIT === 'contain' ? '↔ Tỷ lệ: Vừa khung' : '↔ Tỷ lệ: Phủ kín';
  document.querySelectorAll('#videoGrid img').forEach((img) => { img.style.objectFit = VIDEO_FIT; });
}

function reloadAllStreams() {
  renderVideoGrid();
  showToast('Đã tải lại tất cả luồng trực tiếp');
}

function reloadSingleStream(camId) {
  const img = document.getElementById('liveImg_' + camId);
  if (img) img.src = `/api/stream/${camId}?token=${encodeURIComponent(TOKEN)}&t=${Date.now()}`;
}

function renderVideoGrid() {
  if (CURRENT_TAB !== 'live') return;
  const grid = document.getElementById('videoGrid');
  let displayCams = [];
  if (GRID_SIZE === 1) {
    const chosen = CAMERAS.find((c) => c.id === SELECTED_CAM_ID) || CAMERAS[0];
    displayCams = chosen ? [chosen] : [];
  } else {
    displayCams = CAMERAS.slice(0, GRID_SIZE);
  }

  let html = '';
  const ts = Date.now();
  for (let i = 0; i < GRID_SIZE; i++) {
    const cam = displayCams[i];
    if (cam && cam.enabled) {
      const isSel = SELECTED_CAM_ID === cam.id ? 'active-cell' : '';
      html += `
        <div class="video-cell ${isSel}" data-cam-id="${cam.id}" onclick="selectCamera(${cam.id})" ondblclick="setGrid(GRID_SIZE===1?4:1, ${cam.id})">
          <img id="liveImg_${cam.id}" src="/api/stream/${cam.id}?token=${encodeURIComponent(TOKEN)}&t=${ts}" alt="${cam.name}" style="object-fit:${VIDEO_FIT};" />
          <div class="cell-top-badge" id="topBadge_${cam.id}">
            <span class="pill" style="background:rgba(0,0,0,0.65);color:#fff;font-size:10px;">CH${String(cam.channel).padStart(2,'0')} · ${cam.name}</span>
            ${cam.is_recording ? '<span class="pill pill-red" style="background:rgba(239,68,68,0.85);color:#fff;font-size:10px;">● REC</span>' : ''}
          </div>
          <div class="cell-overlay">
            <span>${cam.name} ${formatRecBadge(cam)}</span>
            <div style="display:flex;gap:4px;">
              <button class="btn btn-sm" title="Tải lại luồng" onclick="event.stopPropagation();reloadSingleStream(${cam.id})">↻</button>
              <button class="btn btn-sm ${cam.is_recording ? 'btn-danger' : ''}" title="Bật/Tắt ghi thủ công" onclick="event.stopPropagation();toggleManualRecord(${cam.id})">${cam.is_recording ? '⏹' : '●'}</button>
              <button class="btn btn-sm" title="Chụp ảnh" onclick="event.stopPropagation();snapshotCamera(${cam.id})">📷</button>
              <button class="btn btn-sm" title="Phóng to / Thu nhỏ" onclick="event.stopPropagation();setGrid(GRID_SIZE===1?4:1, ${cam.id})">${GRID_SIZE===1?'⊞':'⛶'}</button>
            </div>
          </div>
        </div>`;
    } else {
      html += `<div class="video-cell"><span class="empty-cell">CH${String(i + 1).padStart(2, '0')} - Không có tín hiệu</span></div>`;
    }
  }
  grid.innerHTML = html;
  // Auto-hide camera info & REC pill after 3.5 seconds (reappears on hover)
  clearTimeout(window._liveHudTimer);
  window._liveHudTimer = setTimeout(() => {
    document.querySelectorAll('.cell-top-badge').forEach((el) => el.classList.add('hud-hidden'));
  }, 3500);
}

function selectCamera(id) {
  SELECTED_CAM_ID = id;
  const cam = CAMERAS.find((c) => c.id === id);
  document.getElementById('ptzTargetName').textContent = cam ? `${cam.name} (${cam.ptz_enabled ? 'PTZ Sẵn sàng' : 'Fixed'})` : 'Chưa chọn kênh';
  renderLiveSidebar();
  if (GRID_SIZE === 1) {
    renderVideoGrid();
  } else {
    document.querySelectorAll('#videoGrid .video-cell').forEach((cell) => {
      cell.classList.toggle('active-cell', Number(cell.dataset.camId) === id);
    });
  }
}

function toggleFullscreen() {
  const el = document.getElementById('videoGrid');
  if (!document.fullscreenElement) el.requestFullscreen?.();
  else document.exitFullscreen?.();
}

async function sendPtz(action, preset = null) {
  if (!SELECTED_CAM_ID && CAMERAS.length > 0) SELECTED_CAM_ID = CAMERAS[0].id;
  if (!SELECTED_CAM_ID) return showToast('Vui lòng chọn một camera');
  const speed = parseInt(document.getElementById('ptzSpeed').value, 10) || 5;
  try {
    await api(`/api/cameras/${SELECTED_CAM_ID}/ptz`, { method: 'POST', body: { action, speed, preset } });
    showToast(`PTZ: ${action.toUpperCase()}`);
  } catch (e) { showToast(e.message); }
}

async function snapshotSelected() {
  if (!SELECTED_CAM_ID && CAMERAS.length > 0) SELECTED_CAM_ID = CAMERAS[0].id;
  if (SELECTED_CAM_ID) await snapshotCamera(SELECTED_CAM_ID);
}

async function snapshotCamera(camId) {
  try {
    const res = await api(`/api/cameras/${camId}/snapshot`, { method: 'POST' });
    showToast('Đã lưu ảnh chụp: ' + res.filename);
    document.getElementById('snapshotPreview').innerHTML = `
      <a href="${res.url}" target="_blank">
        <img src="${res.url}" style="width:100%;border-radius:4px;border:1px solid var(--border);" />
      </a>
      <div style="margin-top:4px;">${res.filename}</div>`;
  } catch (e) { showToast(e.message); }
}

// ---------- Playback ----------
function populateCameraSelects() {
  const opts = CAMERAS.map((c) => `<option value="${c.id}">${c.name}</option>`).join('');
  document.getElementById('pbCamera').innerHTML = opts;
  document.getElementById('schedCamera').innerHTML = opts;
  const rcSel = document.getElementById('recCfgCam');
  if (rcSel) rcSel.innerHTML = opts;
  const aiSel = document.getElementById('aiCfgCam');
  if (aiSel) aiSel.innerHTML = opts;
  const mpSel = document.getElementById('mpCamera');
  if (mpSel) mpSel.innerHTML = '<option value="">Tất cả Camera</option>' + opts;
}

async function loadMotionPreviews() {
  const camId = document.getElementById('mpCamera').value;
  const etype = document.getElementById('mpType').value;
  let q = `/api/motion-previews?event_type=${encodeURIComponent(etype)}&limit=60`;
  if (camId) q += `&camera_id=${camId}`;
  const data = await api(q);
  document.getElementById('mpRetentionBadge').textContent = `Tự động lưu ${data.retention_days} ngày`;
  const grid = document.getElementById('motionPreviewGrid');
  const items = data.previews || [];
  if (!items.length) {
    grid.innerHTML = '<div style="color:var(--text-muted);padding:16px;">Chưa có cảnh báo xem trước chuyển động nào.</div>';
    return;
  }
  grid.innerHTML = items.map((ev) => {
    const badge = ev.event_type === 'ai_person' ? '<span class="pill pill-green">NGƯỜI</span>'
      : ev.event_type === 'ai_vehicle' ? '<span class="pill" style="color:#38bdf8;border-color:#38bdf8;">XE CỘ</span>'
      : '<span class="pill pill-amber">CHUYỂN ĐỘNG</span>';
    const imgHtml = ev.snapshot_path
      ? `<a href="${ev.snapshot_path}" target="_blank"><img src="${ev.snapshot_path}" style="width:100%;height:150px;object-fit:cover;border-radius:4px;border:1px solid var(--border);" /></a>`
      : `<div style="height:150px;display:flex;align-items:center;justify-content:center;background:#0b0e14;border-radius:4px;color:var(--text-muted);font-size:11px;">Ảnh đã hết hạn lưu trữ</div>`;
    return `
      <div class="stat-card" style="padding:10px;display:flex;flex-direction:column;gap:8px;">
        ${imgHtml}
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <b>${ev.camera_name || 'Camera'}</b>
          ${badge}
        </div>
        <div style="font-size:11px;color:var(--text-muted);font-family:monospace;">${ev.timestamp}</div>
        <div style="font-size:12px;">${ev.message}</div>
        <div style="display:flex;gap:6px;margin-top:auto;">
          ${ev.camera_id ? `<button class="btn btn-sm btn-primary" style="flex:1;" onclick="jumpToPlaybackFromPreview(${ev.camera_id}, '${ev.timestamp}')">⏪ Xem lại đoạn này</button>` : ''}
        </div>
      </div>`;
  }).join('');
}

function jumpToPlaybackFromPreview(camId, timestamp) {
  switchTab('playback');
  document.getElementById('pbCamera').value = String(camId);
  document.getElementById('pbDate').value = timestamp.slice(0, 10);
  searchRecordings().then(() => {
    pbSeekToSecond(isoToDaySec(timestamp));
  });
}

let AI_SCHED_STATE = {};

function defaultAiSched(val = 1) {
  const s = {};
  for (let d = 0; d < 7; d++) s[String(d)] = Array(24).fill(val);
  return s;
}

function renderAiSchedGrid() {
  const el = document.getElementById('aiSchedGrid');
  if (!el) return;
  let html = '<div class="sched-grid"><div></div>';
  for (let h = 0; h < 24; h++) html += `<div style="text-align:center;font-size:10px;color:var(--text-muted);">${h}h</div>`;
  for (let d = 0; d < 7; d++) {
    html += `<div class="sched-label">${DAY_NAMES[d]}</div>`;
    const hours = AI_SCHED_STATE[String(d)] || Array(24).fill(1);
    for (let h = 0; h < 24; h++) {
      const on = !!hours[h];
      html += `<div class="sched-cell" style="background:${on ? '#22c55e' : '#1f2937'};" title="${DAY_NAMES[d]} ${h}:00 - ${on ? 'Bật AI/CĐ' : 'Tắt'}" onclick="toggleAiSchedCell(${d},${h})"></div>`;
    }
  }
  html += '</div>';
  el.innerHTML = html;
}

function toggleAiSchedCell(d, h) {
  const arr = AI_SCHED_STATE[String(d)] || Array(24).fill(1);
  arr[h] = arr[h] ? 0 : 1;
  AI_SCHED_STATE[String(d)] = arr;
  renderAiSchedGrid();
}

function applyAiSchedPreset(preset) {
  if (preset === 'all') AI_SCHED_STATE = defaultAiSched(1);
  else if (preset === 'none') AI_SCHED_STATE = defaultAiSched(0);
  else if (preset === 'night') {
    for (let d = 0; d < 7; d++) {
      AI_SCHED_STATE[String(d)] = Array.from({ length: 24 }, (_, h) => (h >= 18 || h < 6 ? 1 : 0));
    }
  } else if (preset === 'offhours') {
    for (let d = 0; d < 7; d++) {
      const isWeekend = d === 0 || d === 6;
      AI_SCHED_STATE[String(d)] = Array.from({ length: 24 }, (_, h) => (isWeekend || h >= 18 || h < 7 ? 1 : 0));
    }
  }
  renderAiSchedGrid();
}

function loadAiConfigForm() {
  const camId = parseInt(document.getElementById('aiCfgCam').value, 10);
  const cam = CAMERAS.find((c) => c.id === camId) || CAMERAS[0];
  if (!cam) return;
  document.getElementById('aiEnabled').value = String(cam.ai_enabled !== undefined ? cam.ai_enabled : 1);
  document.getElementById('aiPerson').value = String(cam.ai_detect_person !== undefined ? cam.ai_detect_person : 1);
  document.getElementById('aiVehicle').value = String(cam.ai_detect_vehicle !== undefined ? cam.ai_detect_vehicle : 1);
  document.getElementById('aiAnimal').value = String(cam.ai_detect_animal !== undefined ? cam.ai_detect_animal : 0);
  document.getElementById('aiSens').value = cam.motion_sensitivity || 60;
  document.getElementById('aiCooldown').value = cam.ai_cooldown_sec || 15;
  document.getElementById('aiAntiWind').value = String(cam.ai_anti_wind !== undefined ? cam.ai_anti_wind : 1);
  document.getElementById('aiMinArea').value = cam.ai_min_area_pct !== undefined ? cam.ai_min_area_pct : 2.5;
  document.getElementById('aiMinFrames').value = cam.ai_min_frames !== undefined ? cam.ai_min_frames : 3;
  let z = { x1: 10, y1: 15, x2: 90, y2: 90 };
  try { if (cam.ai_zone_json) z = Object.assign(z, JSON.parse(cam.ai_zone_json)); } catch {}
  document.getElementById('aiZx1').value = z.x1;
  document.getElementById('aiZy1').value = z.y1;
  document.getElementById('aiZx2').value = z.x2;
  document.getElementById('aiZy2').value = z.y2;
  AI_SCHED_STATE = defaultAiSched(1);
  try { if (cam.ai_schedule_json) AI_SCHED_STATE = JSON.parse(cam.ai_schedule_json); } catch {}
  renderAiSchedGrid();
}

async function saveAiConfig() {
  const camId = parseInt(document.getElementById('aiCfgCam').value, 10);
  if (!camId) return showToast('Chưa có camera nào để cấu hình AI');
  const zone = {
    x1: parseInt(document.getElementById('aiZx1').value, 10) || 10,
    y1: parseInt(document.getElementById('aiZy1').value, 10) || 15,
    x2: parseInt(document.getElementById('aiZx2').value, 10) || 90,
    y2: parseInt(document.getElementById('aiZy2').value, 10) || 90,
  };
  try {
    await api(`/api/cameras/${camId}/ai-config`, {
      method: 'PUT',
      body: {
        ai_enabled: parseInt(document.getElementById('aiEnabled').value, 10),
        ai_detect_person: parseInt(document.getElementById('aiPerson').value, 10),
        ai_detect_vehicle: parseInt(document.getElementById('aiVehicle').value, 10),
        ai_detect_animal: parseInt(document.getElementById('aiAnimal').value, 10),
        motion_sensitivity: parseInt(document.getElementById('aiSens').value, 10) || 60,
        ai_cooldown_sec: parseInt(document.getElementById('aiCooldown').value, 10) || 15,
        ai_anti_wind: parseInt(document.getElementById('aiAntiWind').value, 10),
        ai_min_area_pct: parseFloat(document.getElementById('aiMinArea').value) || 2.5,
        ai_min_frames: parseInt(document.getElementById('aiMinFrames').value, 10) || 3,
        motion_preview_retention_days: parseInt(document.getElementById('aiPreviewDays').value, 10) || 7,
        ai_min_confidence: 60,
        ai_zone_json: JSON.stringify(zone),
        ai_schedule_json: JSON.stringify(AI_SCHED_STATE),
      },
    });
    await loadCameras();
    showToast('Đã lưu cấu hình AI Phát hiện (Người / Xe)');
  } catch (e) { showToast(e.message); }
}

async function toggleManualRecord(camId) {
  try {
    const res = await api(`/api/cameras/${camId}/manual-record`, { method: 'POST' });
    await loadCameras();
    showToast(res.is_recording ? 'Đã bật ghi hình thủ công' : 'Đã dừng ghi hình');
  } catch (e) { showToast(e.message); }
}

function loadRecordConfigForm() {
  const camId = parseInt(document.getElementById('recCfgCam').value, 10);
  const cam = CAMERAS.find((c) => c.id === camId) || CAMERAS[0];
  if (!cam) return;
  document.getElementById('rcMode').value = cam.record_mode || 'continuous';
  document.getElementById('rcRes').value = cam.resolution || '1920x1080';
  document.getElementById('rcFps').value = cam.fps || 25;
  document.getElementById('rcBitrate').value = cam.bitrate_kbps || 2048;
  document.getElementById('rcSegSec').value = cam.segment_sec || 300;
  document.getElementById('rcAudio').value = String(cam.record_audio !== undefined ? cam.record_audio : 1);
  document.getElementById('rcPre').value = cam.pre_record_sec !== undefined ? cam.pre_record_sec : 5;
  document.getElementById('rcPost').value = cam.post_record_sec !== undefined ? cam.post_record_sec : 10;
  document.getElementById('rcMotion').value = cam.motion_sensitivity || 60;
  document.getElementById('rcCodec').value = cam.compress_codec || 'h265';
  document.getElementById('rcCrf').value = String(cam.compress_crf || 28);
  document.getElementById('rcPreset').value = cam.compress_preset || 'veryfast';
}

async function saveRecordConfig() {
  const camId = parseInt(document.getElementById('recCfgCam').value, 10);
  if (!camId) return;
  try {
    await api(`/api/cameras/${camId}/record-config`, {
      method: 'PUT',
      body: {
        record_mode: document.getElementById('rcMode').value,
        resolution: document.getElementById('rcRes').value,
        fps: parseInt(document.getElementById('rcFps').value, 10) || 25,
        bitrate_kbps: parseInt(document.getElementById('rcBitrate').value, 10) || 2048,
        segment_sec: parseInt(document.getElementById('rcSegSec').value, 10) || 300,
        record_audio: parseInt(document.getElementById('rcAudio').value, 10),
        pre_record_sec: parseInt(document.getElementById('rcPre').value, 10) || 5,
        post_record_sec: parseInt(document.getElementById('rcPost').value, 10) || 10,
        motion_sensitivity: parseInt(document.getElementById('rcMotion').value, 10) || 60,
        compress_codec: document.getElementById('rcCodec').value,
        compress_crf: parseInt(document.getElementById('rcCrf').value, 10) || 28,
        compress_preset: document.getElementById('rcPreset').value,
      },
    });
    await loadCameras();
    showToast('Đã lưu cấu hình & nén ghi hình');
  } catch (e) { showToast(e.message); }
}

let PB_RECS = [];
let PB_EVENTS = [];
let PB_ACTIVE_REC = null;
let PB_ZOOM_MIN = 1440; // 1440=24h, 360=6h, 60=1h, 15=15m
let PB_WIN_START_SEC = 0;
let PB_CUR_SEC = 0;
let PB_DRAGGING = false;

function secToHms(sec) {
  sec = Math.max(0, Math.min(86399, Math.floor(sec)));
  const h = String(Math.floor(sec / 3600)).padStart(2, '0');
  const m = String(Math.floor((sec % 3600) / 60)).padStart(2, '0');
  const s = String(sec % 60).padStart(2, '0');
  return `${h}:${m}:${s}`;
}

function isoToDaySec(iso) {
  if (!iso || iso.length < 19) return 0;
  const p = iso.slice(11, 19).split(':').map(Number);
  return (p[0] || 0) * 3600 + (p[1] || 0) * 60 + (p[2] || 0);
}

let PB_CAL_YEAR = new Date().getFullYear();
let PB_CAL_MONTH = new Date().getMonth(); // 0..11

async function togglePbCalendar() {
  const popup = document.getElementById('pbCalPopup');
  const opening = !popup.classList.contains('open');
  popup.classList.toggle('open', opening);
  if (opening) {
    const cur = document.getElementById('pbDate').value;
    if (cur && cur.length >= 7) {
      PB_CAL_YEAR = parseInt(cur.slice(0, 4), 10);
      PB_CAL_MONTH = parseInt(cur.slice(5, 7), 10) - 1;
    }
    await renderPbCalendar();
  }
}

async function shiftPbCalMonth(delta) {
  PB_CAL_MONTH += delta;
  if (PB_CAL_MONTH < 0) { PB_CAL_MONTH = 11; PB_CAL_YEAR--; }
  if (PB_CAL_MONTH > 11) { PB_CAL_MONTH = 0; PB_CAL_YEAR++; }
  await renderPbCalendar();
}

async function renderPbCalendar() {
  const ym = `${PB_CAL_YEAR}-${String(PB_CAL_MONTH + 1).padStart(2, '0')}`;
  document.getElementById('pbCalTitle').textContent = `Tháng ${PB_CAL_MONTH + 1} / ${PB_CAL_YEAR}`;
  const camId = document.getElementById('pbCamera').value;
  let videoSet = new Set();
  let motionSet = new Set();
  try {
    const q = `/api/recordings/calendar?month=${ym}` + (camId ? `&camera_id=${camId}` : '');
    const data = await api(q);
    videoSet = new Set(data.video_days || []);
    motionSet = new Set(data.motion_days || []);
  } catch {}

  const selectedDate = document.getElementById('pbDate').value;
  const firstDow = (new Date(PB_CAL_YEAR, PB_CAL_MONTH, 1).getDay() + 6) % 7; // Mon=0..Sun=6
  const daysInMonth = new Date(PB_CAL_YEAR, PB_CAL_MONTH + 1, 0).getDate();

  let html = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN'].map((d) => `<div class="cal-dow">${d}</div>`).join('');
  for (let i = 0; i < firstDow; i++) html += '<div></div>';
  for (let day = 1; day <= daysInMonth; day++) {
    const iso = `${ym}-${String(day).padStart(2, '0')}`;
    const hasVid = videoSet.has(iso);
    const hasMot = motionSet.has(iso);
    const isSel = iso === selectedDate ? 'selected' : '';
    const title = [hasVid ? 'Có video' : '', hasMot ? 'Có chuyển động' : ''].filter(Boolean).join(' & ') || 'Không có dữ liệu';
    html += `
      <div class="cal-day ${isSel}" title="${title}" onclick="selectPbCalDate('${iso}')">
        <span>${day}</span>
        <div class="cal-dots">
          ${hasVid ? '<span class="cal-dot-green"></span>' : ''}
          ${hasMot ? '<span class="cal-dot-red"></span>' : ''}
        </div>
      </div>`;
  }
  document.getElementById('pbCalGrid').innerHTML = html;
}

function selectPbCalDate(iso) {
  document.getElementById('pbDate').value = iso;
  document.getElementById('pbCalPopup').classList.remove('open');
  searchRecordings();
}

function initPlaybackTab() {
  const d = document.getElementById('pbDate');
  if (!d.value) d.value = new Date().toISOString().slice(0, 10);
  bindTimelineInteractions();
  searchRecordings();
}

function bindTimelineInteractions() {
  const track = document.getElementById('timelineTrack');
  if (!track || track._bound) return;
  track._bound = true;

  const seekFromEvent = (e) => {
    const rect = track.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const targetSec = PB_WIN_START_SEC + ratio * (PB_ZOOM_MIN * 60);
    pbSeekToSecond(targetSec);
  };

  track.addEventListener('mousedown', (e) => {
    PB_DRAGGING = true;
    seekFromEvent(e);
  });
  window.addEventListener('mousemove', (e) => {
    if (PB_DRAGGING) seekFromEvent(e);
  });
  window.addEventListener('mouseup', () => {
    PB_DRAGGING = false;
  });
  track.addEventListener('wheel', (e) => {
    e.preventDefault();
    const levels = [1440, 360, 60, 15];
    const idx = levels.indexOf(PB_ZOOM_MIN);
    if (e.deltaY < 0 && idx < levels.length - 1) pbSetZoom(levels[idx + 1]);
    else if (e.deltaY > 0 && idx > 0) pbSetZoom(levels[idx - 1]);
  }, { passive: false });
}

function pbSetZoom(minutes) {
  PB_ZOOM_MIN = minutes;
  [1440, 360, 60, 15].forEach((m) => {
    const btn = document.getElementById('zoom-' + m);
    if (btn) btn.classList.toggle('btn-primary', m === minutes);
  });
  const winSec = PB_ZOOM_MIN * 60;
  PB_WIN_START_SEC = Math.max(0, Math.min(86400 - winSec, PB_CUR_SEC - winSec / 2));
  renderTimeline();
}

function pbPan(dir) {
  const winSec = PB_ZOOM_MIN * 60;
  const step = winSec * 0.5;
  PB_WIN_START_SEC = Math.max(0, Math.min(86400 - winSec, PB_WIN_START_SEC + dir * step));
  renderTimeline();
}

function pbTogglePlay() {
  const v = document.querySelector('#pbStage video');
  if (!v) return;
  if (v.paused) v.play();
  else v.pause();
}

function pbStep(deltaSec) {
  pbSeekToSecond(PB_CUR_SEC + deltaSec);
}

function pbSetSpeed(val) {
  const v = document.querySelector('#pbStage video');
  if (v) v.playbackRate = parseFloat(val) || 1.0;
}

function pbJumpEvent(dir) {
  if (!PB_EVENTS.length) return showToast('Không có sự kiện chuyển động/AI trong ngày này');
  const sorted = [...PB_EVENTS].sort((a, b) => a._sec - b._sec);
  let target = null;
  if (dir > 0) target = sorted.find((ev) => ev._sec > PB_CUR_SEC + 2) || sorted[0];
  else target = [...sorted].reverse().find((ev) => ev._sec < PB_CUR_SEC - 2) || sorted[sorted.length - 1];
  if (target) {
    pbSeekToSecond(target._sec);
    showToast(`${target.event_type.toUpperCase()} lúc ${secToHms(target._sec)}`);
  }
}

function pbSeekToSecond(targetSec) {
  PB_CUR_SEC = Math.max(0, Math.min(86399, targetSec));
  document.getElementById('pbClockReadout').textContent = secToHms(PB_CUR_SEC);
  updatePlayheadPosition();

  // Find recording covering targetSec
  const rec = PB_RECS.find((r) => PB_CUR_SEC >= r._startSec && PB_CUR_SEC <= r._endSec);
  if (rec) {
    const offset = Math.max(0, PB_CUR_SEC - rec._startSec);
    if (!PB_ACTIVE_REC || PB_ACTIVE_REC.id !== rec.id) {
      playRecording(rec, offset);
    } else {
      const v = document.querySelector('#pbStage video');
      if (v && isFinite(v.duration)) {
        v.currentTime = Math.min(v.duration || offset, offset);
      }
    }
  }
}

function updatePlayheadPosition() {
  const ph = document.getElementById('timelinePlayhead');
  if (!ph) return;
  const winSec = PB_ZOOM_MIN * 60;
  const pct = ((PB_CUR_SEC - PB_WIN_START_SEC) / winSec) * 100;
  ph.style.display = (pct >= 0 && pct <= 100) ? 'block' : 'none';
  ph.style.left = Math.max(0, Math.min(100, pct)) + '%';
}

function renderTimeline() {
  const track = document.getElementById('timelineTrack');
  const hoursEl = document.getElementById('timelineHours');
  const winSec = PB_ZOOM_MIN * 60;
  const winEnd = PB_WIN_START_SEC + winSec;

  let html = '';
  // Recording segments
  PB_RECS.forEach((r) => {
    if (r._endSec < PB_WIN_START_SEC || r._startSec > winEnd) return;
    const s = Math.max(PB_WIN_START_SEC, r._startSec);
    const e = Math.min(winEnd, r._endSec);
    const leftPct = ((s - PB_WIN_START_SEC) / winSec) * 100;
    const widthPct = Math.max(0.6, ((e - s) / winSec) * 100);
    html += `<div class="timeline-seg seg-${r.record_type}" style="left:${leftPct}%;width:${widthPct}%;"></div>`;
  });

  // Motion & AI Event pins
  PB_EVENTS.forEach((ev) => {
    if (ev._sec < PB_WIN_START_SEC || ev._sec > winEnd) return;
    const leftPct = ((ev._sec - PB_WIN_START_SEC) / winSec) * 100;
    const cls = ev.event_type === 'ai_person' ? 'ev-person' : ev.event_type === 'ai_vehicle' ? 'ev-vehicle' : 'ev-motion';
    html += `<div class="timeline-ev-pin ${cls}" style="left:${leftPct}%;" title="${ev.timestamp.slice(11)} - ${ev.message}" onclick="event.stopPropagation();pbSeekToSecond(${ev._sec})"></div>`;
  });

  html += `<div id="timelinePlayhead" class="timeline-playhead" style="left:0%;"></div>`;
  track.innerHTML = html;
  updatePlayheadPosition();

  // Dynamic time labels (8 ticks across visible window)
  let ticks = '';
  for (let i = 0; i <= 8; i++) {
    const tSec = PB_WIN_START_SEC + (winSec * i) / 8;
    ticks += `<span>${secToHms(tSec).slice(0, PB_ZOOM_MIN <= 60 ? 8 : 5)}</span>`;
  }
  hoursEl.innerHTML = ticks;
}

async function searchRecordings() {
  const camId = document.getElementById('pbCamera').value;
  const date = document.getElementById('pbDate').value;
  const rtype = document.getElementById('pbType').value;
  if (!camId) return;

  const [recData, evData] = await Promise.all([
    api(`/api/recordings?camera_id=${camId}&date=${date}&record_type=${rtype}`),
    api(`/api/events?limit=300`).catch(() => ({ events: [] })),
  ]);

  PB_RECS = (recData.recordings || []).map((r) => {
    const s = isoToDaySec(r.start_time);
    const e = Math.max(s + (r.duration_sec || 60), isoToDaySec(r.end_time));
    return Object.assign({}, r, { _startSec: s, _endSec: e });
  });

  PB_EVENTS = (evData.events || [])
    .filter((ev) => String(ev.camera_id) === String(camId) && ev.timestamp.startsWith(date) && ['ai_person', 'ai_vehicle', 'ai_animal', 'motion'].includes(ev.event_type))
    .map((ev) => Object.assign({}, ev, { _sec: isoToDaySec(ev.timestamp) }));

  document.getElementById('pbCount').textContent = `${PB_RECS.length} tệp · ${PB_EVENTS.length} sự kiện AI`;

  // Render file list
  const listEl = document.getElementById('pbFileList');
  listEl.innerHTML = PB_RECS.length ? PB_RECS.map((r) => `
    <div class="cam-item" style="border:1px solid var(--border);" onclick='playRecording(${JSON.stringify(r)}, 0)'>
      <div>
        <div style="font-weight:600;">${r.start_time.slice(11)} - ${r.end_time.slice(11)}</div>
        <div style="font-size:10px;color:var(--text-muted);">${r.record_type.toUpperCase()} · ${(r.file_size / 1024).toFixed(1)} KB</div>
      </div>
      <a class="btn btn-sm" href="/api/recordings/${r.id}/media?token=${encodeURIComponent(TOKEN)}&download=1" download onclick="event.stopPropagation()">⬇</a>
    </div>
  `).join('') : '<div style="color:var(--text-muted);font-size:12px;">Không có bản ghi trong ngày này.</div>';

  if (PB_RECS.length > 0) {
    PB_CUR_SEC = PB_RECS[0]._startSec;
    playRecording(PB_RECS[0], 0);
  }
  renderTimeline();
}

function playRecording(rec, seekOffset = 0) {
  PB_ACTIVE_REC = rec;
  PB_CUR_SEC = (rec._startSec || isoToDaySec(rec.start_time)) + seekOffset;
  document.getElementById('pbClockReadout').textContent = secToHms(PB_CUR_SEC);
  updatePlayheadPosition();

  const stage = document.getElementById('pbStage');
  const url = `/api/recordings/${rec.id}/media?token=${encodeURIComponent(TOKEN)}`;
  document.getElementById('pbSelectedInfo').textContent = `${rec.camera_name} | ${rec.start_time} → ${rec.end_time} [${rec.record_type}]`;
  if (rec.file_path.toLowerCase().endsWith('.mp4')) {
    stage.innerHTML = `<video id="pbVideo" src="${url}" controls autoplay></video>`;
    const v = document.getElementById('pbVideo');
    v.playbackRate = parseFloat(document.getElementById('pbSpeed').value) || 1.0;
    v.addEventListener('loadedmetadata', () => {
      if (seekOffset > 0 && isFinite(v.duration)) v.currentTime = Math.min(v.duration, seekOffset);
    });
    v.addEventListener('timeupdate', () => {
      if (!PB_DRAGGING && PB_ACTIVE_REC) {
        PB_CUR_SEC = (PB_ACTIVE_REC._startSec || 0) + v.currentTime;
        document.getElementById('pbClockReadout').textContent = secToHms(PB_CUR_SEC);
        updatePlayheadPosition();
      }
    });
  } else {
    stage.innerHTML = `<img src="${url}" alt="Playback preview" />`;
  }
}

// ---------- Events ----------
async function loadEvents() {
  const filter = document.getElementById('eventFilter').value;
  const data = await api(`/api/events?event_type=${filter}&limit=100`);
  const tbody = document.getElementById('eventsTableBody');
  tbody.innerHTML = (data.events || []).map((ev) => {
    const sevClass = ev.severity === 'danger' ? 'pill-red' : ev.severity === 'warning' ? 'pill-amber' : 'pill-green';
    return `
      <tr>
        <td style="font-family:monospace;">${ev.timestamp}</td>
        <td>${ev.camera_name || 'SYSTEM'}</td>
        <td>${ev.event_type}</td>
        <td><span class="pill ${sevClass}">${ev.severity}</span></td>
        <td>${ev.message} ${ev.snapshot_path ? `<a href="${ev.snapshot_path}" target="_blank" style="color:var(--accent);">[Ảnh]</a>` : ''}</td>
        <td>${ev.acknowledged ? '<span style="color:var(--text-muted);">Đã xem</span>' : `<button class="btn btn-sm" onclick="ackEvent(${ev.id})">Xác nhận</button>`}</td>
      </tr>`;
  }).join('');
}

async function ackEvent(id) {
  await api(`/api/events/${id}/ack`, { method: 'POST' });
  loadEvents();
}

async function ackAllEvents() {
  await api('/api/events/ack-all', { method: 'POST' });
  loadEvents();
  showToast('Đã xác nhận tất cả cảnh báo');
}

// ---------- Settings: Cameras ----------
function renderSettingsCameras() {
  const tbody = document.getElementById('settingsCamBody');
  tbody.innerHTML = CAMERAS.map((c) => `
    <tr>
      <td><b>CH${String(c.channel).padStart(2, '0')}</b></td>
      <td>${c.name}</td>
      <td>${c.enabled ? '<span class="pill pill-green">● Online</span>' : '<span class="pill pill-red">● Offline</span>'}</td>
      <td><span class="pill">${c.protocol}</span></td>
      <td>${formatRecBadge(c)}</td>
      <td style="font-size:11px;color:var(--text-muted);">${c.resolution || '1080P'} · ${c.fps || 25}fps · ${c.bitrate_kbps || 2048}k</td>
      <td>
        <button class="btn btn-sm" onclick="toggleManualRecord(${c.id})">${c.is_recording ? '⏹ Dừng ghi' : '● Ghi'}</button>
        <button class="btn btn-sm" title="Khởi động lại Camera (ONVIF Reboot + Luồng)" onclick="rebootCamera(${c.id}, '${c.name.replace(/'/g, '')}')">🔄 Khởi động lại</button>
        <button class="btn btn-sm" onclick='openCamModal(${JSON.stringify(c)})'>Sửa</button>
        <button class="btn btn-sm btn-danger" onclick="deleteCamera(${c.id})">Xóa</button>
      </td>
    </tr>
  `).join('');
}

function openCamModal(cam = null) {
  document.getElementById('editCamId').value = cam && cam.id ? cam.id : '';
  document.getElementById('fCamXaddr').value = cam && cam.xaddr ? cam.xaddr : '';
  document.getElementById('camModalTitle').textContent = cam && cam.id ? 'Sửa thông tin Camera' : 'Thêm Camera mới';
  document.getElementById('fCamCh').value = cam && cam.channel ? cam.channel : (CAMERAS.length + 1);
  document.getElementById('fCamName').value = cam && cam.name ? cam.name : `CH${String(CAMERAS.length + 1).padStart(2, '0')} - Camera mới`;
  document.getElementById('fCamProto').value = cam && cam.protocol ? cam.protocol : 'ONVIF';
  document.getElementById('fCamRec').value = cam && cam.record_mode ? cam.record_mode : 'continuous';
  document.getElementById('fCamIp').value = cam && cam.ip ? cam.ip : '192.168.1.105';
  document.getElementById('fCamPort').value = cam && cam.port ? cam.port : 554;
  document.getElementById('fCamUser').value = cam && cam.username !== undefined ? cam.username : 'admin';
  document.getElementById('fCamPass').value = cam && cam.password !== undefined ? cam.password : '';
  document.getElementById('fCamP2pUid').value = cam && cam.p2p_uid ? cam.p2p_uid : '';
  document.getElementById('fCamUrl').value = cam && cam.rtsp_url ? cam.rtsp_url : '';
  document.getElementById('fCamRes').value = cam && cam.resolution ? cam.resolution : '1920x1080';
  document.getElementById('fCamPtz').value = cam && cam.ptz_enabled ? String(cam.ptz_enabled) : '0';
  document.getElementById('probeHint').style.display = 'none';
  document.getElementById('probeCandidates').style.display = 'none';
  onProtoChange();
  document.getElementById('camModal').classList.add('open');
}

function onProtoChange() {
  const proto = document.getElementById('fCamProto').value;
  const portEl = document.getElementById('fCamPort');
  document.getElementById('p2pUidGroup').style.display = proto === 'P2P' ? 'block' : 'none';
  if (proto === 'HTTP_MJPEG' || proto === 'HTTP_SNAPSHOT') {
    if (portEl.value === '554') portEl.value = '80';
  } else if (proto === 'RTSP' || proto === 'ONVIF') {
    if (portEl.value === '80') portEl.value = '554';
  }
}

async function probeModalStream() {
  const ip = document.getElementById('fCamIp').value.trim();
  const port = parseInt(document.getElementById('fCamPort').value, 10) || 554;
  const username = document.getElementById('fCamUser').value.trim();
  const password = document.getElementById('fCamPass').value;
  const protocol = document.getElementById('fCamProto').value;
  const xaddr = document.getElementById('fCamXaddr').value.trim();
  if (!ip) return showToast('Vui lòng nhập IP Camera trước khi dò luồng');

  const hint = document.getElementById('probeHint');
  const sel = document.getElementById('probeCandidates');
  hint.style.display = 'block';
  hint.textContent = 'Đang kết nối tới ' + ip + ' để lấy RTSP / URL...';
  sel.style.display = 'none';

  try {
    const res = await api('/api/cameras/probe', {
      method: 'POST',
      body: { ip, port, username, password, xaddr, protocol },
    });
    document.getElementById('fCamUrl').value = res.rtsp_url || '';
    hint.textContent = res.message || 'Đã lấy luồng thành công';
    if (res.candidates && res.candidates.length > 1) {
      sel.innerHTML = res.candidates.map((u, idx) => `<option value="${u}">Luồng ${idx + 1}: ${u}</option>`).join('');
      sel.style.display = 'block';
    }
    showToast('Đã dò xong luồng từ ' + ip);
  } catch (e) {
    hint.textContent = 'Lỗi dò luồng: ' + e.message;
  }
}

async function saveCamera() {
  const id = document.getElementById('editCamId').value;
  const payload = {
    channel: parseInt(document.getElementById('fCamCh').value, 10),
    name: document.getElementById('fCamName').value.trim(),
    protocol: document.getElementById('fCamProto').value,
    record_mode: document.getElementById('fCamRec').value,
    ip: document.getElementById('fCamIp').value.trim(),
    port: parseInt(document.getElementById('fCamPort').value, 10) || 554,
    username: document.getElementById('fCamUser').value.trim(),
    password: document.getElementById('fCamPass').value,
    p2p_uid: document.getElementById('fCamP2pUid').value.trim(),
    rtsp_url: document.getElementById('fCamUrl').value.trim(),
    resolution: document.getElementById('fCamRes').value.trim(),
    ptz_enabled: parseInt(document.getElementById('fCamPtz').value, 10),
  };
  if (payload.protocol === 'P2P' && !payload.p2p_uid && !payload.rtsp_url) {
    return showToast('Vui lòng nhập P2P UID / Serial Number của camera');
  }
  if (payload.protocol !== 'P2P' && !payload.rtsp_url) {
    return showToast('Vui lòng nhập hoặc bấm "Dò & Lấy RTSP" để có đường dẫn luồng');
  }
  try {
    if (id) await api(`/api/cameras/${id}`, { method: 'PUT', body: payload });
    else await api('/api/cameras', { method: 'POST', body: payload });
    closeModal('camModal');
    await loadCameras();
    showToast('Đã lưu cấu hình Camera');
  } catch (e) { showToast(e.message); }
}

async function deleteCamera(id) {
  if (!confirm('Xóa camera này?')) return;
  await api(`/api/cameras/${id}`, { method: 'DELETE' });
  await loadCameras();
  showToast('Đã xóa Camera');
}

async function rebootCamera(id, name) {
  if (!confirm(`Khởi động lại camera "${name}"?`)) return;
  showToast(`Đang gửi lệnh khởi động lại ${name}...`);
  try {
    const res = await api(`/api/cameras/${id}/reboot`, { method: 'POST' });
    showToast(res.message || 'Đã khởi động lại camera');
  } catch (e) { showToast(e.message); }
}

async function scanOnvif() {
  const box = document.getElementById('onvifResults');
  box.style.display = 'block';
  box.innerHTML = 'Đang quét mạng LAN tìm IP Camera (ONVIF WS-Discovery)...';
  const data = await api('/api/cameras/discover', { method: 'POST' });
  if (!data.devices.length) {
    box.innerHTML = 'Không tìm thấy camera ONVIF nào trên mạng LAN hiện tại. Bạn có thể bấm "+ Thêm Camera", nhập IP + Tài khoản/Mật khẩu rồi bấm "Dò & Lấy RTSP".';
    return;
  }
  box.innerHTML = `<b>Bước 1: Tìm thấy ${data.count} IP Camera — Nhập Tài khoản/Mật khẩu để lấy RTSP:</b>` + data.devices.map((d, i) => `
    <div style="display:flex;flex-wrap:wrap;gap:8px;justify-content:space-between;align-items:center;margin-top:8px;padding-top:8px;border-top:1px solid var(--border);">
      <div><b>${d.name}</b> — IP: <code>${d.ip}</code></div>
      <div style="display:flex;gap:6px;align-items:center;">
        <input id="discUser_${i}" value="admin" placeholder="Username" style="width:100px;padding:4px 6px;" />
        <div class="pw-wrap" style="width:130px;">
          <input id="discPass_${i}" type="password" placeholder="Mật khẩu" style="padding:4px 28px 4px 6px;" />
          <button type="button" class="pw-toggle" onclick="togglePw('discPass_${i}', this)">👁️</button>
        </div>
        <button class="btn btn-sm btn-primary" onclick='probeDiscovered(${i}, ${JSON.stringify(d)})'>🔍 Lấy RTSP</button>
      </div>
    </div>`).join('');
}

async function probeDiscovered(idx, dev) {
  const username = document.getElementById('discUser_' + idx).value.trim();
  const password = document.getElementById('discPass_' + idx).value;
  showToast('Đang lấy RTSP từ ' + dev.ip + '...');
  try {
    const res = await api('/api/cameras/probe', {
      method: 'POST',
      body: { ip: dev.ip, port: dev.port || 554, username, password, xaddr: dev.xaddr || '', protocol: 'ONVIF' },
    });
    openCamModal({
      channel: CAMERAS.length + 1,
      name: dev.name,
      protocol: 'ONVIF',
      ip: dev.ip,
      port: dev.port || 554,
      username,
      password,
      xaddr: dev.xaddr || '',
      rtsp_url: res.rtsp_url || '',
      record_mode: 'continuous',
      resolution: '1920x1080',
      ptz_enabled: 1,
    });
    const hint = document.getElementById('probeHint');
    hint.style.display = 'block';
    hint.textContent = res.message || '';
    if (res.candidates && res.candidates.length > 1) {
      const sel = document.getElementById('probeCandidates');
      sel.innerHTML = res.candidates.map((u, i) => `<option value="${u}">Luồng ${i + 1}: ${u}</option>`).join('');
      sel.style.display = 'block';
    }
  } catch (e) {
    showToast('Lỗi lấy RTSP: ' + e.message);
  }
}

// ---------- Settings: Storage & Linux Hard Drives ----------
async function loadStorageData() {
  const [diskData, poolData] = await Promise.all([api('/api/storage/disks'), api('/api/storage/pools')]);
  document.getElementById('diskOsLabel').textContent = `${diskData.os} (${diskData.hostname})`;

  const dBody = document.getElementById('disksTableBody');
  dBody.innerHTML = (diskData.disks || []).map((d) => {
    const barClass = d.percent > 85 ? 'danger' : d.percent > 70 ? 'warn' : '';
    return `
      <tr>
        <td><code>${d.device}</code></td>
        <td>${d.model} <span class="pill">${d.disk_type}</span></td>
        <td><code>${d.fstype}</code></td>
        <td><code>${d.mountpoint || '(Chưa mount)'}</code></td>
        <td>
          <div class="progress-bar"><div class="progress-fill ${barClass}" style="width:${d.percent}%"></div></div>
          ${d.used_human} / ${d.total_human} (${d.percent}%)
        </td>
        <td>${d.mounted ? (d.writable ? '<span class="pill pill-green">Read/Write</span>' : '<span class="pill pill-amber">Read-Only</span>') : '<span class="pill pill-red">Unmounted</span>'}</td>
        <td>
          ${d.mounted ? `<button class="btn btn-sm btn-primary" onclick='openFolderBrowser(${JSON.stringify(d.mountpoint)}, ${JSON.stringify(d)})'>📁 Tạo thư mục lưu</button>` : '<span style="color:var(--text-muted);font-size:11px;">Cần mount trên Linux</span>'}
        </td>
      </tr>`;
  }).join('');

  const pBody = document.getElementById('poolsTableBody');
  pBody.innerHTML = (poolData.pools || []).map((p) => `
    <tr>
      <td><b>${p.name}</b></td>
      <td><code>${p.path}</code></td>
      <td>${p.free_human} trống / ${p.total_human} (${p.percent}%)</td>
      <td>Tối đa ${p.max_usage_percent}% · ${p.overwrite_policy === 'overwrite' ? 'Tự ghi đè' : 'Dừng ghi'}</td>
      <td>${p.is_active && p.exists ? '<span class="pill pill-green">Đang hoạt động</span>' : '<span class="pill pill-red">Offline</span>'}</td>
      <td><button class="btn btn-sm btn-danger" onclick="deletePool(${p.id})">Xóa</button></td>
    </tr>`).join('');
}

async function openFolderBrowser(startPath = '', diskMeta = null) {
  SELECTED_DISK_META = diskMeta || { device: '', mountpoint: startPath, fstype: '' };
  document.getElementById('storageModal').classList.add('open');
  await browseTo(startPath);
}

async function browseTo(path = '') {
  try {
    const q = path ? '?path=' + encodeURIComponent(path) : '';
    const data = await api('/api/storage/browse' + q);
    CURRENT_BROWSE_PATH = data.current_path;
    CURRENT_PARENT_PATH = data.parent_path;
    document.getElementById('browsePathInput').value = data.current_path;
    const list = document.getElementById('dirBrowserList');
    list.innerHTML = data.directories.length ? data.directories.map((dir) => `
      <div class="dir-item" onclick='browseTo(${JSON.stringify(dir.path)})'>
        <span>📁 ${dir.name}</span>
        <span style="font-size:11px;color:${dir.writable ? '#86efac' : '#94a3b8'};">${dir.writable ? 'R/W' : 'RO'}</span>
      </div>`).join('') : '<div style="padding:12px;color:var(--text-muted);">Thư mục trống</div>';
  } catch (e) { showToast(e.message); }
}

function browseParent() {
  if (CURRENT_PARENT_PATH) browseTo(CURRENT_PARENT_PATH);
}

async function createStorageDirAndPool() {
  const folder_name = document.getElementById('newFolderName').value.trim();
  const pool_name = document.getElementById('newPoolName').value.trim();
  const max_usage_percent = parseInt(document.getElementById('newPoolQuota').value, 10) || 90;
  const overwrite_policy = document.getElementById('newPoolPolicy').value;
  if (!folder_name) return showToast('Vui lòng nhập tên thư mục');
  try {
    const res = await api('/api/storage/mkdir', {
      method: 'POST',
      body: {
        base_path: CURRENT_BROWSE_PATH,
        folder_name,
        add_as_pool: true,
        pool_name,
        device: SELECTED_DISK_META.device || '',
        mountpoint: SELECTED_DISK_META.mountpoint || CURRENT_BROWSE_PATH,
        fstype: SELECTED_DISK_META.fstype || '',
        max_usage_percent,
        overwrite_policy,
      },
    });
    closeModal('storageModal');
    await loadStorageData();
    showToast('Đã tạo thư mục lưu trữ: ' + res.directory.path);
  } catch (e) { showToast(e.message); }
}

async function deletePool(id) {
  if (!confirm('Gỡ bỏ kho lưu trữ này khỏi danh sách NVR? (Không xóa dữ liệu trên ổ cứng)')) return;
  await api(`/api/storage/pools/${id}`, { method: 'DELETE' });
  loadStorageData();
}

// ---------- Settings: P2P (WebRTC) ----------
async function loadP2pConfig() {
  const cfg = await api('/api/p2p/status');
  document.getElementById('p2pEnabled').value = cfg.enabled ? 'true' : 'false';
  document.getElementById('p2pSn').value = cfg.sn;
  document.getElementById('p2pAccessCode').value = cfg.access_code;
  document.getElementById('p2pStun').value = cfg.stun_server;
  document.getElementById('p2pTurn').value = cfg.turn_server || '';
  document.getElementById('p2pPeers').value = cfg.active_peers;
  const badge = document.getElementById('p2pStatusBadge');
  badge.textContent = cfg.status;
  badge.className = 'pill ' + (cfg.enabled ? 'pill-green' : 'pill-red');
}

async function saveP2pConfig() {
  await api('/api/p2p/config', {
    method: 'PUT',
    body: {
      enabled: document.getElementById('p2pEnabled').value === 'true',
      access_code: document.getElementById('p2pAccessCode').value.trim(),
      stun_server: document.getElementById('p2pStun').value.trim(),
      turn_server: document.getElementById('p2pTurn').value.trim(),
    },
  });
  await loadP2pConfig();
  showToast('Đã lưu cấu hình P2P');
}

async function testP2pWebRtc() {
  const log = document.getElementById('p2pTestLog');
  log.style.display = 'block';
  const sn = document.getElementById('p2pSn').value;
  const stun = document.getElementById('p2pStun').value.trim() || 'stun:stun.l.google.com:19302';
  const wsProto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  log.innerHTML = `[P2P] Đang kết nối Signaling WebSocket ${wsProto}//${location.host}/ws/p2p/${sn}...<br>`;

  const ws = new WebSocket(`${wsProto}//${location.host}/ws/p2p/${encodeURIComponent(sn)}?role=nvr_test`);
  ws.onmessage = (ev) => {
    log.innerHTML += `[Signaling] Nhận: ${ev.data}<br>`;
  };
  ws.onopen = async () => {
    log.innerHTML += `[Signaling] Kết nối thành công! Đang khởi tạo WebRTC RTCPeerConnection (${stun})...<br>`;
    const pc = new RTCPeerConnection({ iceServers: [{ urls: stun }] });
    pc.createDataChannel('nvr-p2p-control');
    pc.onicecandidate = (e) => {
      if (e.candidate) {
        log.innerHTML += `[ICE] Candidate: ${e.candidate.candidate.slice(0, 72)}...<br>`;
        ws.send(JSON.stringify({ type: 'ice_candidate', candidate: e.candidate }));
      } else {
        log.innerHTML += `<span style="color:#22c55e;">[P2P] Hoàn tất kiểm tra STUN/NAT! Kết nối P2P sẵn sàng.</span><br>`;
        setTimeout(() => { pc.close(); ws.close(); }, 1000);
      }
    };
    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    ws.send(JSON.stringify({ type: 'offer', sdp: offer.sdp }));
  };
  ws.onerror = () => {
    log.innerHTML += `<span style="color:#ef4444;">[P2P] Lỗi kết nối WebSocket Signaling.</span><br>`;
  };
}

// ---------- Settings: Schedule ----------
const DAY_NAMES = ['Chủ nhật', 'Thứ 2', 'Thứ 3', 'Thứ 4', 'Thứ 5', 'Thứ 6', 'Thứ 7'];
async function loadSchedule() {
  const camId = document.getElementById('schedCamera').value;
  if (!camId) return;
  const data = await api(`/api/schedules/${camId}`);
  SCHEDULE_STATE = data.days;
  renderScheduleGrid();
}

function renderScheduleGrid() {
  const c = document.getElementById('schedContainer');
  let html = '<div class="sched-grid"><div></div>';
  for (let h = 0; h < 24; h++) html += `<div style="text-align:center;font-size:10px;color:var(--text-muted);">${h}h</div>`;
  for (let d = 0; d < 7; d++) {
    html += `<div class="sched-label">${DAY_NAMES[d]}</div>`;
    const hours = SCHEDULE_STATE[String(d)] || Array(24).fill('continuous');
    for (let h = 0; h < 24; h++) {
      const mode = hours[h] || 'off';
      html += `<div class="sched-cell ${mode}" title="${DAY_NAMES[d]} ${h}:00 (${mode})" onclick="toggleSchedCell(${d},${h})"></div>`;
    }
  }
  html += '</div>';
  c.innerHTML = html;
}

function toggleSchedCell(d, h) {
  const cycle = { continuous: 'motion', motion: 'off', off: 'continuous' };
  const arr = SCHEDULE_STATE[String(d)];
  arr[h] = cycle[arr[h]] || 'continuous';
  renderScheduleGrid();
}

async function saveSchedule() {
  const camId = document.getElementById('schedCamera').value;
  await api(`/api/schedules/${camId}`, { method: 'PUT', body: { days: SCHEDULE_STATE } });
  showToast('Đã lưu lịch ghi hình');
}

// ---------- Settings: System & Users ----------
async function loadSystemInfo() {
  const info = await api('/api/system/info');
  document.getElementById('deviceTitle').textContent = info.settings.device_name || 'NVR-PRO';
  document.getElementById('sysTelemetry').textContent = `CPU: ${info.cpu_percent}% | RAM: ${info.ram_percent}%`;
  const badge = document.getElementById('alarmBadge');
  badge.textContent = info.unread_events;
  badge.style.display = info.unread_events > 0 ? 'inline-block' : 'none';

  document.getElementById('sysStatsCards').innerHTML = `
    <div class="stat-card"><div style="color:var(--text-muted);">Hệ điều hành</div><div class="stat-val" style="font-size:15px;">${info.os}</div></div>
    <div class="stat-card"><div style="color:var(--text-muted);">CPU / RAM</div><div class="stat-val">${info.cpu_percent}% / ${info.ram_percent}%</div></div>
    <div class="stat-card"><div style="color:var(--text-muted);">Camera / Bản ghi</div><div class="stat-val">${info.camera_count} / ${info.recording_count}</div></div>
    <div class="stat-card"><div style="color:var(--text-muted);">FFmpeg Engine</div><div class="stat-val" style="color:${info.ffmpeg_available ? '#22c55e' : '#f59e0b'};">${info.ffmpeg_available ? 'Sẵn sàng' : 'Chưa cài'}</div></div>
  `;
  document.getElementById('setDeviceName').value = info.settings.device_name || '';
  document.getElementById('setSegDur').value = info.settings.segment_duration_sec || '300';
  document.getElementById('setRetention').value = info.settings.retention_days || '30';
  const lqEl = document.getElementById('setLiveQuality');
  if (lqEl) lqEl.value = info.settings.live_quality || 'hd';
  const ffInput = document.getElementById('setFfmpegPath');
  if (ffInput) ffInput.value = info.ffmpeg_path || '';
  const ffVer = document.getElementById('ffmpegVerInfo');
  if (ffVer) ffVer.textContent = info.ffmpeg_available ? `✓ ${info.ffmpeg_version}` : '⚠ Chưa tìm thấy FFmpeg (Cài ffmpeg hoặc nhập đường dẫn rồi bấm Dò tự động)';

  document.getElementById('netIfacesBody').innerHTML = (info.network_interfaces || []).map((n) => `
    <tr><td>${n.interface}</td><td><code>${n.ip}</code></td><td><code>${n.netmask}</code></td></tr>
  `).join('');
}

async function saveSystemSettings() {
  await api('/api/system/settings', {
    method: 'PUT',
    body: {
      device_name: document.getElementById('setDeviceName').value.trim(),
      segment_duration_sec: document.getElementById('setSegDur').value,
      retention_days: document.getElementById('setRetention').value,
      live_quality: document.getElementById('setLiveQuality')?.value || 'hd',
    },
  });
  loadSystemInfo();
  showToast('Đã lưu cài đặt hệ thống');
}

async function redetectFfmpeg() {
  const customPath = document.getElementById('setFfmpegPath').value.trim();
  try {
    const info = await api('/api/system/ffmpeg/detect', {
      method: 'POST',
      body: { path: customPath },
    });
    await loadSystemInfo();
    showToast(info.available ? 'Đã tìm thấy FFmpeg: ' + info.path : 'Không tìm thấy FFmpeg trên hệ thống');
  } catch (e) { showToast(e.message); }
}

async function loadUsers() {
  if (!hasPerm('system_manage')) return;
  const data = await api('/api/users');
  document.getElementById('usersTableBody').innerHTML = (data.users || []).map((u) => `
    <tr>
      <td><b>${u.username}</b></td><td>${u.full_name}</td><td><span class="pill">${u.role}</span></td>
      <td><span class="pill pill-green">${(u.permissions || []).length}/12 quyền</span></td>
      <td>${u.created_at}</td>
      <td><button class="btn btn-sm btn-danger" onclick="deleteUser(${u.id})">Xóa</button></td>
    </tr>`).join('');
}

async function loadRbacMatrix() {
  if (!hasPerm('system_manage')) return;
  const data = await api('/api/rbac/matrix');
  RBAC_DATA = data;
  const container = document.getElementById('rbacMatrixContainer');
  const users = data.users || [];
  const defs = data.permission_defs || [];

  let html = '<table><thead><tr><th>Nhóm / Quyền hạn</th>';
  users.forEach((u) => {
    html += `<th style="text-align:center;">
      <div><b>${u.username}</b></div>
      <select id="rbacRole_${u.id}" style="width:100px;padding:2px 4px;margin-top:4px;font-size:11px;" ${u.username === 'admin' ? 'disabled' : ''}>
        <option value="admin" ${u.role === 'admin' ? 'selected' : ''}>admin</option>
        <option value="operator" ${u.role === 'operator' ? 'selected' : ''}>operator</option>
        <option value="viewer" ${u.role === 'viewer' ? 'selected' : ''}>viewer</option>
      </select>
    </th>`;
  });
  html += '</tr></thead><tbody>';

  defs.forEach((p) => {
    html += `<tr><td><span class="pill" style="margin-right:6px;">${p.group}</span>${p.label}</td>`;
    users.forEach((u) => {
      const checked = u.role === 'admin' || (u.permissions || []).includes(p.key);
      const disabled = u.username === 'admin' ? 'disabled' : '';
      html += `<td style="text-align:center;">
        <input type="checkbox" class="rbac-chk-${u.id}" value="${p.key}" ${checked ? 'checked' : ''} ${disabled} style="width:16px;height:16px;cursor:pointer;" />
      </td>`;
    });
    html += '</tr>';
  });

  html += '<tr><td><b>Lưu phân quyền từng tài khoản</b></td>';
  users.forEach((u) => {
    html += `<td style="text-align:center;">
      ${u.username === 'admin' ? '<span style="font-size:11px;color:var(--text-muted);">Toàn quyền</span>' : `<button class="btn btn-sm btn-primary" onclick="saveUserMatrixPerms(${u.id})">💾 Lưu</button>`}
    </td>`;
  });
  html += '</tr></tbody></table>';
  container.innerHTML = html;
}

async function saveUserMatrixPerms(userId) {
  const role = document.getElementById('rbacRole_' + userId).value;
  const perms = Array.from(document.querySelectorAll('.rbac-chk-' + userId + ':checked')).map((el) => el.value);
  try {
    await api(`/api/users/${userId}/permissions`, { method: 'PUT', body: { role, permissions: perms } });
    await loadUsers();
    await loadRbacMatrix();
    showToast('Đã lưu ma trận phân quyền');
  } catch (e) { showToast(e.message); }
}

function openUserModal() { document.getElementById('userModal').classList.add('open'); }
async function saveUser() {
  try {
    await api('/api/users', {
      method: 'POST',
      body: {
        username: document.getElementById('fUserName').value.trim(),
        password: document.getElementById('fUserPass').value,
        full_name: document.getElementById('fUserFull').value.trim(),
        role: document.getElementById('fUserRole').value,
      },
    });
    closeModal('userModal');
    loadUsers();
    showToast('Đã tạo tài khoản mới');
  } catch (e) { showToast(e.message); }
}
async function deleteUser(id) {
  if (!confirm('Xóa tài khoản này?')) return;
  try { await api(`/api/users/${id}`, { method: 'DELETE' }); loadUsers(); } catch (e) { showToast(e.message); }
}

// ---------- Bootstrap ----------
async function initApp() {
  await loadCameras();
  if (CAMERAS.length > 0) selectCamera(CAMERAS[0].id);
  await loadSystemInfo();
  setInterval(() => {
    document.getElementById('liveClock').textContent = new Date().toLocaleTimeString('vi-VN');
  }, 1000);
  setInterval(() => { if (TOKEN) loadSystemInfo().catch(() => {}); }, 10000);
}

(async function checkSession() {
  if (TOKEN) {
    try {
      const me = await api('/api/auth/me');
      CURRENT_USER = me.user;
      document.getElementById('currentUser').textContent = `${me.user.username} (${me.user.role})`;
      document.getElementById('loginOverlay').style.display = 'none';
      applyUiPermissions();
      initApp();
    } catch {
      document.getElementById('loginOverlay').style.display = 'flex';
    }
  }
})();
