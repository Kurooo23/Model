// server.js
// Alur kerja:
//   Kamera (RTSP) --> ffmpeg (diubah ke MPEG1) --> WebSocket --> Browser (JSMpeg)
// Browser tidak bisa memutar RTSP, jadi ffmpeg bertugas sebagai penerjemah.

require('dotenv').config(); // membaca file .env ke process.env
const http = require('http');
const express = require('express');
const cors = require('cors');
const { WebSocketServer } = require('ws');
const { spawn } = require('child_process');
const {
  startCaptureScheduler,
  triggerCapture,
  getCaptureStatus,
  nowWita,
  normalizeScheduleTimes,
} = require('./capture');
const {
  getAnalysis,
  runAnalysis,
  getManualBoxes,
  addManualBox,
  deleteManualBox,
  getPotZones,
  getSessionPotZones,
  savePotZones,
  deleteSessionPotZones,
  getDetectionOverrides,
  addDetectionOverride,
  deleteDetectionOverride,
  syncSupabaseAnalysis,
  scanCapturedSessions,
  CAPTURES_DIR,
  RESULTS_DIR,
} = require('./analysisService');

// ---------- 1. Ambil konfigurasi dari .env ----------
const {
  CAM_USER,
  CAM_PASS,
  CAM_IP,
  CAM_RTSP_URL,
  CAM_PORT = '554',
  CAM_CHANNEL,
  PORT,
  STREAM_TOKEN,
  CORS_ORIGIN = '*',
  CAPTURE_TIMES = '08:00,13:00,17:00',
  CAPTURE_DURATION = '30',
  CAPTURE_WIDTH = '0',
  CAPTURE_HEIGHT = '0',
  AUTO_CAPTURE_WIDTH = '1920',
  AUTO_CAPTURE_HEIGHT = '1080',
  STREAM_BITRATE = '6000k',
  CAPTURE_ON_START,
  CAPTURE_ON_START_GAP_MIN = '10',
} = process.env;

if (!CAM_RTSP_URL && (!CAM_USER || !CAM_PASS || !CAM_IP)) {
  console.error('CAM_USER, CAM_PASS, dan CAM_IP wajib diisi di file .env');
  process.exit(1);
}

// encodeURIComponent penting: password berisi karakter seperti @ # : akan
// merusak URL kalau tidak di-encode (@ menjadi %40).
const rtspUrl =
  CAM_RTSP_URL ||
  `rtsp://${encodeURIComponent(CAM_USER)}:${encodeURIComponent(CAM_PASS)}` +
  `@${CAM_IP}:${CAM_PORT}/Streaming/Channels/${CAM_CHANNEL}`;

const SCHEDULE_TIMES_WITA = normalizeScheduleTimes(CAPTURE_TIMES);
const DEFAULT_CAPTURE_DURATION = Number(CAPTURE_DURATION) || 30;
const CAPTURE_TARGET_WIDTH = Number(CAPTURE_WIDTH);
const CAPTURE_TARGET_HEIGHT = Number(CAPTURE_HEIGHT);
const AUTO_CAPTURE_TARGET_WIDTH = Number(AUTO_CAPTURE_WIDTH);
const AUTO_CAPTURE_TARGET_HEIGHT = Number(AUTO_CAPTURE_HEIGHT);

function resolveWitaDate(rawDate) {
  return typeof rawDate === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(rawDate) ? rawDate : nowWita().date;
}

// ---------- 2. Siapkan HTTP server + WebSocket ----------
const app = express();
const allowedOrigins =
  CORS_ORIGIN === '*'
    ? '*'
    : CORS_ORIGIN.split(',')
      .map((origin) => origin.trim())
      .filter(Boolean);
app.use(cors({ origin: allowedOrigins }));
app.use(express.json());
app.use('/captures', express.static(CAPTURES_DIR));
app.use('/results', express.static(RESULTS_DIR));
const server = http.createServer(app);

// WebSocket berjalan di path /stream pada port yang sama dengan Express
const wss = new WebSocketServer({ noServer: true });

server.on('upgrade', (req, socket, head) => {
  const url = new URL(req.url, 'http://localhost');

  // Hanya terima koneksi ke /stream dengan token yang benar
  const pathOk = url.pathname === '/stream';
  const tokenOk = !STREAM_TOKEN || url.searchParams.get('token') === STREAM_TOKEN;

  if (!pathOk || !tokenOk) {
    socket.write('HTTP/1.1 401 Unauthorized\r\n\r\n');
    socket.destroy();
    return;
  }

  wss.handleUpgrade(req, socket, head, (ws) => wss.emit('connection', ws, req));
});

// Endpoint kecil untuk cek server hidup
app.get('/health', (req, res) =>
  res.json({
    ok: true,
    viewers: wss.clients.size,
    witaNow: nowWita(),
    scheduleTimesWita: SCHEDULE_TIMES_WITA,
    captureBusy: getCaptureStatus().busy,
  })
);

// Endpoint status capture, daftar file capture per tanggal WITA, dan pemicu capture manual
app.get('/capture/status', (req, res) => {
  const date = resolveWitaDate(req.query.date);
  const captures = scanCapturedSessions(date).map((item) => ({
    ...item,
    isScheduledSlot: SCHEDULE_TIMES_WITA.includes(item.sessionTime),
  }));
  res.json({
    ok: true,
    ...getCaptureStatus(),
    scheduleTimesWita: SCHEDULE_TIMES_WITA,
    defaultDurationSec: DEFAULT_CAPTURE_DURATION,
    date,
    captures,
  });
});

app.post('/capture', async (req, res) => {
  const body = req.body && typeof req.body === 'object' ? req.body : {};
  const mode = typeof body.mode === 'string' ? body.mode : 'both';
  const durationSec = body.durationSec !== undefined ? Number(body.durationSec) : DEFAULT_CAPTURE_DURATION;

  const result = await triggerCapture({
    rtspUrl,
    outDir: CAPTURES_DIR,
    durationSec,
    width: CAPTURE_TARGET_WIDTH,
    height: CAPTURE_TARGET_HEIGHT,
    mode,
    source: 'manual',
    sanitize,
    log,
  });

  if (result.busy) {
    return res.status(409).json(result);
  }
  return res.status(result.ok ? 200 : 500).json(result);
});

// Endpoint hasil analisis spasio-temporal & estimasi laju kematangan (output worker Python)
app.get('/analysis', (req, res) => {
  const date = resolveWitaDate(req.query.date);
  const session = typeof req.query.session === 'string' ? req.query.session : 'all';
  res.json(getAnalysis({ date, session }));
});

app.post('/analysis/run', async (req, res) => {
  const date = resolveWitaDate(req.query.date);
  const result = await runAnalysis(date);
  res.status(result.ok ? 200 : 409).json(result);
});

app.get('/analysis/manual-boxes', (req, res) => {
  const date = req.query.date ? resolveWitaDate(req.query.date) : null;
  res.json({ ok: true, date, manualBoxes: getManualBoxes(date) });
});

app.post('/analysis/manual-boxes', async (req, res) => {
  const body = req.body && typeof req.body === 'object' ? req.body : {};
  const date = resolveWitaDate(body.date);
  const result = await addManualBox({
    date,
    sessionTime: body.sessionTime,
    imagePath: body.imagePath,
    bbox: body.bbox,
    note: body.note,
  });
  const statusCode = result.ok ? 200 : result.status === 'invalid_input' ? 400 : 500;
  res.status(statusCode).json(result);
});

app.delete('/analysis/manual-boxes/:id', async (req, res) => {
  const date = req.query.date ? resolveWitaDate(req.query.date) : null;
  const result = await deleteManualBox({ id: req.params.id, date });
  const statusCode = result.ok
    ? 200
    : result.status === 'not_found'
      ? 404
      : result.status === 'invalid_input'
        ? 400
        : 500;
  res.status(statusCode).json(result);
});

app.get('/analysis/pot-zones', (req, res) => {
  const date = req.query.date ? resolveWitaDate(req.query.date) : null;
  res.json({
    ok: true,
    date,
    potZones: getPotZones(),
    sessionPotZones: getSessionPotZones(date),
  });
});

app.put('/analysis/pot-zones', async (req, res) => {
  const body = req.body && typeof req.body === 'object' ? req.body : {};
  const date = body.date ? resolveWitaDate(body.date) : null;
  const result = await savePotZones({
    potZones: body.potZones,
    date,
    sessionTime: body.sessionTime,
    scope: body.scope === 'session' ? 'session' : 'global',
  });
  const statusCode = result.ok ? 200 : result.status === 'invalid_input' ? 400 : 500;
  res.status(statusCode).json(result);
});

app.delete('/analysis/pot-zones', async (req, res) => {
  const date = req.query.date ? resolveWitaDate(req.query.date) : null;
  const sessionTime = typeof req.query.sessionTime === 'string' ? req.query.sessionTime : '';
  const result = await deleteSessionPotZones({ date, sessionTime });
  const statusCode = result.ok ? 200 : result.status === 'invalid_input' ? 400 : 500;
  res.status(statusCode).json(result);
});

app.get('/analysis/detection-overrides', (req, res) => {
  const date = req.query.date ? resolveWitaDate(req.query.date) : null;
  res.json({ ok: true, date, detectionOverrides: getDetectionOverrides(date) });
});

app.post('/analysis/detection-overrides', async (req, res) => {
  const body = req.body && typeof req.body === 'object' ? req.body : {};
  const date = resolveWitaDate(body.date);
  const result = await addDetectionOverride({
    date,
    sessionTime: body.sessionTime,
    bbox: body.bbox,
    action: body.action,
    note: body.note,
  });
  const statusCode = result.ok ? 200 : result.status === 'invalid_input' ? 400 : 500;
  res.status(statusCode).json(result);
});

app.delete('/analysis/detection-overrides/:id', async (req, res) => {
  const date = req.query.date ? resolveWitaDate(req.query.date) : null;
  const result = await deleteDetectionOverride({ id: req.params.id, date });
  const statusCode = result.ok
    ? 200
    : result.status === 'not_found'
      ? 404
      : result.status === 'invalid_input'
        ? 400
        : 500;
  res.status(statusCode).json(result);
});

app.post('/analysis/sync-supabase', async (req, res) => {
  const body = req.body && typeof req.body === 'object' ? req.body : {};
  const date = body.date ? resolveWitaDate(body.date) : null;
  const allDates = Boolean(body.allDates);
  const result = await syncSupabaseAnalysis({ date, allDates });
  const statusCode = result.ok
    ? 200
    : result.status === 'missing_credentials' || result.status === 'analyzer_not_ready'
      ? 409
      : 500;
  res.status(statusCode).json(result);
});

// ---------- 3. Mengelola proses ffmpeg ----------
let ffmpeg = null; // proses ffmpeg yang sedang berjalan (atau null)
let restartTimer = null;
let stopTimer = null;

// Log dengan jam WITA, supaya konsisten dengan jadwal capture dan analisis
function log(...args) {
  const witaClock = new Date().toLocaleTimeString('id-ID', {
    timeZone: 'Asia/Makassar',
    hour12: false,
  });
  console.log(`[${witaClock} WITA]`, ...args);
}

// Mengganti password di teks log supaya tidak bocor ke terminal
function sanitize(text) {
  if (!CAM_PASS) return text;

  return text
    .split(CAM_PASS).join('****')
    .split(encodeURIComponent(CAM_PASS)).join('****');
}

function startFfmpeg() {
  if (ffmpeg) return; // sudah jalan
  clearTimeout(restartTimer);

  log('Menjalankan ffmpeg...');
  const startedAt = Date.now();
  const detik = () => ((Date.now() - startedAt) / 1000).toFixed(1);
  let gotData = false;

  const proc = spawn('ffmpeg', [
    '-hide_banner',
    '-nostdin',                    // ffmpeg tidak membaca keyboard/stdin
    '-nostats',                    // tanpa baris progres "frame=..." yang membanjiri log
    '-loglevel', 'info',
    '-rtsp_transport', 'tcp',      // pakai TCP, lebih stabil daripada UDP
    '-timeout', '5000000',         // 5 detik (mikrodetik): kamera tidak menjawab -> error, bukan diam
    '-fflags', 'nobuffer',         // kurangi buffering supaya delay kecil
    '-flags', 'low_delay',
    '-i', rtspUrl,                 // sumber: kamera
    '-f', 'mpegts',                // format keluaran yang dipahami JSMpeg
    '-codec:v', 'mpeg1video',      // codec video yang dipahami JSMpeg
    '-b:v', STREAM_BITRATE,        // bitrate video live preview browser
    '-qmin', '2',
    '-r', '25',                    // MPEG-1 hanya mendukung 24/25/30/50/60 fps, jangan diganti 20
    '-bf', '0',                    // tanpa B-frame, wajib untuk JSMpeg
    '-an',                         // buang audio
    '-',                           // tulis hasil ke stdout (kita baca di Node)
  ]);
  ffmpeg = proc;

  // Setiap potongan data video dari ffmpeg dikirim ke semua penonton
  proc.stdout.on('data', (chunk) => {
    if (!gotData) {
      gotData = true;
      log(`Video mulai mengalir ke browser (${detik()} dtk setelah ffmpeg jalan)`);
    }
    for (const client of wss.clients) {
      if (client.readyState === 1 && client.bufferedAmount < 4 * 1024 * 1024) {
        client.send(chunk); // 1 = OPEN
      }
    }
  });

  // Tampilkan semua log ffmpeg (password sudah disensor)
  proc.stderr.on('data', (data) => {
    const text = sanitize(data.toString()).trim();
    if (text) console.error('[ffmpeg]', text);
  });

  proc.on('close', (code, signal) => {
    log(`ffmpeg berhenti (kode ${code}, sinyal ${signal}) setelah ${detik()} dtk`);

    // Kalau ini proses lama yang sudah kita matikan, jangan ganggu proses baru
    if (ffmpeg !== proc) return;
    ffmpeg = null;

    // Kalau masih ada penonton, coba sambung lagi setelah 3 detik
    if (wss.clients.size > 0) {
      restartTimer = setTimeout(() => {
        if (wss.clients.size > 0) startFfmpeg();
      }, 3000);
    }
  });

  proc.on('error', (err) => {
    console.error('Gagal menjalankan ffmpeg. Apakah ffmpeg sudah terpasang?', err.message);
    if (ffmpeg === proc) ffmpeg = null;
  });
}

function stopFfmpeg() {
  clearTimeout(restartTimer);
  clearTimeout(stopTimer);
  if (ffmpeg) {
    const proc = ffmpeg;
    ffmpeg = null;
    log('Menghentikan ffmpeg (tidak ada penonton)');
    proc.kill('SIGKILL');
  }
}

// ---------- 4. Hidupkan ffmpeg hanya saat ada penonton ----------
// Ini menghemat CPU dan bandwidth, juga membatasi jumlah koneksi ke kamera.
wss.on('connection', (ws) => {
  clearTimeout(stopTimer);
  log(`Penonton masuk (total ${wss.clients.size})`);
  startFfmpeg();

  ws.on('close', () => {
    log(`Penonton keluar (total ${wss.clients.size})`);

    // Tunggu 15 detik dulu sebelum mematikan ffmpeg. Kalau cuma refresh /
    // HMR Vite / tombol "Muat ulang", ffmpeg tidak perlu konek ulang dari nol.
    if (wss.clients.size === 0) {
      clearTimeout(stopTimer);
      stopTimer = setTimeout(stopFfmpeg, 15000);
    }
  });
});

// Matikan ffmpeg dengan rapi saat server dihentikan (Ctrl+C / nodemon restart)
for (const sig of ['SIGINT', 'SIGTERM']) {
  process.on(sig, () => {
    stopFfmpeg();
    process.exit(0);
  });
}

server.listen(PORT, () => {
  log(`Server jalan di http://localhost:${PORT}`);
  log(`WebSocket stream: ws://localhost:${PORT}/stream`);

  // ---------- 5. Capture foto + video otomatis sesuai jadwal (WITA) ----------
  startCaptureScheduler({
    rtspUrl,
    sanitize,
    log,
    times: SCHEDULE_TIMES_WITA,
    durationSec: DEFAULT_CAPTURE_DURATION,
    width: AUTO_CAPTURE_TARGET_WIDTH,
    height: AUTO_CAPTURE_TARGET_HEIGHT,
    outDir: CAPTURES_DIR,
    onStart: CAPTURE_ON_START === 'true',
    onStartGapMin: Number(CAPTURE_ON_START_GAP_MIN),
  });
});