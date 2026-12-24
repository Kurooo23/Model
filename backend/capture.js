// capture.js
// Mengambil foto + rekaman video secara terjadwal maupun manual (dalam zona waktu WITA / UTC+8).
// Satu proses ffmpeg = satu koneksi ke kamera, menghasilkan foto dan/atau video sekaligus.

const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const WITA_OFFSET_MS = 8 * 60 * 60 * 1000; // WITA = UTC+8, tanpa daylight saving
const VALID_MODES = new Set(['both', 'photo', 'video']);
const DEFAULT_CAPTURE_WIDTH = 0;
const DEFAULT_CAPTURE_HEIGHT = 0;
const DEFAULT_AUTO_CAPTURE_WIDTH = 1920;
const DEFAULT_AUTO_CAPTURE_HEIGHT = 1080;

function resolveTargetDimensions(width = DEFAULT_CAPTURE_WIDTH, height = DEFAULT_CAPTURE_HEIGHT) {
  const w = Number(width);
  const h = Number(height);
  if (!Number.isFinite(w) || !Number.isFinite(h)) {
    return { width: DEFAULT_CAPTURE_WIDTH, height: DEFAULT_CAPTURE_HEIGHT };
  }
  const wi = Math.round(w);
  const hi = Math.round(h);
  if (wi <= 0 || hi <= 0) return null;
  return { width: wi, height: hi };
}

// Waktu sekarang dalam WITA, apa pun zona waktu komputernya
function nowWita(ms = Date.now()) {
  const d = new Date(ms + WITA_OFFSET_MS);
  const pad = (n) => String(n).padStart(2, '0');
  const year = String(d.getUTCFullYear());
  const month = pad(d.getUTCMonth() + 1);
  const day = pad(d.getUTCDate());
  const date = `${year}-${month}-${day}`;
  const ddmmyyyy = `${day}${month}${year}`;
  const hhmm = `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`;
  const hhmmss = `${pad(d.getUTCHours())}${pad(d.getUTCMinutes())}${pad(d.getUTCSeconds())}`;
  const timeWithSec = `${hhmm}:${pad(d.getUTCSeconds())}`;
  return {
    date,
    ddmmyyyy,
    hhmm,
    hhmmss,
    timeWithSec,
    isoWita: `${date}T${timeWithSec}+08:00`,
  };
}

function normalizeScheduleTimes(rawTimes) {
  const list = Array.isArray(rawTimes) ? rawTimes : String(rawTimes || '').split(',');
  const normalized = [];
  for (const item of list) {
    const match = /^(\d{1,2}):(\d{2})$/.exec(String(item).trim());
    if (!match) continue;
    const hour = Number(match[1]);
    const minute = Number(match[2]);
    if (hour > 23 || minute > 59) continue;
    const formatted = `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`;
    if (!normalized.includes(formatted)) normalized.push(formatted);
  }
  return normalized;
}

function runFfmpeg(args, { sanitize, timeoutMs }) {
  return new Promise((resolve) => {
    const proc = spawn('ffmpeg', ['-hide_banner', '-nostdin', '-loglevel', 'error', '-y', ...args]);
    let stderr = '';
    proc.stderr.on('data', (d) => (stderr += d));

    // Pengaman: kalau kamera macet, jangan biarkan ffmpeg menggantung selamanya
    const timer = setTimeout(() => proc.kill('SIGKILL'), timeoutMs);

    proc.on('close', (code) => {
      clearTimeout(timer);
      const errText = sanitize(stderr.trim());
      if (code !== 0) console.error('[capture] ffmpeg error:', errText || `kode ${code}`);
      resolve({ ok: code === 0, error: errText || (code === 0 ? '' : `ffmpeg keluar dengan kode ${code}`) });
    });
    proc.on('error', (err) => {
      clearTimeout(timer);
      console.error('[capture] Gagal menjalankan ffmpeg:', err.message);
      resolve({ ok: false, error: err.message });
    });
  });
}

let busy = false; // cegah dua capture berjalan bersamaan (mis. startup + jadwal + manual)
let activeCapture = null;
let lastCapture = null;

function getCaptureStatus() {
  return {
    busy,
    activeCapture,
    lastCapture,
    witaNow: nowWita(),
  };
}

async function triggerCapture(opts) {
  if (busy) {
    opts.log('[capture] Capture lain sedang berjalan, dilewati');
    return {
      ok: false,
      busy: true,
      message: 'Capture lain sedang berjalan. Tunggu hingga proses saat ini selesai.',
      capture: activeCapture,
    };
  }

  const mode = VALID_MODES.has(opts.mode) ? opts.mode : 'both';
  const rawDuration = Number(opts.durationSec);
  const durationSec =
    mode === 'photo' ? 0 : Math.min(300, Math.max(3, Number.isFinite(rawDuration) ? Math.round(rawDuration) : 30));
  const source = opts.source || 'manual';
  const startedWita = nowWita();

  busy = true;
  activeCapture = {
    mode,
    source,
    durationSec,
    startedAtWita: `${startedWita.date} ${startedWita.timeWithSec} WITA`,
  };

  try {
    const result = await doCapture({ ...opts, mode, durationSec, source });
    if (result.ok) {
      lastCapture = result.capture;
    }
    return result;
  } finally {
    busy = false;
    activeCapture = null;
  }
}

async function captureNow(opts) {
  const result = await triggerCapture(opts);
  return result.ok;
}

// Waktu (ms) capture terakhir di outDir, atau 0 kalau belum ada
function lastCaptureTime(outDir) {
  let latest = 0;
  if (!fs.existsSync(outDir)) return 0;
  for (const day of fs.readdirSync(outDir)) {
    const dir = path.join(outDir, day);
    if (!fs.statSync(dir).isDirectory()) continue;
    for (const f of fs.readdirSync(dir)) {
      latest = Math.max(latest, fs.statSync(path.join(dir, f)).mtimeMs);
    }
  }
  return latest;
}

async function doCapture({
  rtspUrl,
  outDir,
  durationSec,
  mode = 'both',
  source = 'manual',
  width = DEFAULT_CAPTURE_WIDTH,
  height = DEFAULT_CAPTURE_HEIGHT,
  sanitize,
  log,
}) {
  const { date, ddmmyyyy, hhmm, hhmmss, timeWithSec } = nowWita();
  const dir = path.join(outDir, date);
  fs.mkdirSync(dir, { recursive: true });

  const needPhoto = mode === 'both' || mode === 'photo';
  const needVideo = mode === 'both' || mode === 'video';
  const dims = resolveTargetDimensions(width, height);
  const scaleFilter = dims ? `scale=${dims.width}:${dims.height}:flags=lanczos` : null;
  const resLabel = dims ? `${dims.width}x${dims.height}` : 'resolusi asli';
  const isAuto = source === 'scheduled' || source === 'startup';
  const autoPrefix = isAuto ? 'auto_' : '';
  const photoFileName = `${autoPrefix}${ddmmyyyy}_${hhmmss}_foto.jpg`;
  const videoFileName = `${autoPrefix}${hhmmss}_video.mp4`;
  const foto = path.join(dir, photoFileName);
  const video = path.join(dir, videoFileName);
  const input = ['-rtsp_transport', 'tcp', '-timeout', '5000000', '-i', rtspUrl];
  const timeoutMs = (needVideo ? durationSec + 60 : 30) * 1000;
  const label =
    mode === 'photo'
      ? 'foto'
      : mode === 'video'
        ? `video ${durationSec} dtk`
        : `foto + video ${durationSec} dtk`;

  log(`[capture:${source}] Mulai ambil ${label} (${resLabel}, ${date} ${timeWithSec} WITA)...`);

  let lastError = 'Gagal mengambil media dari kamera RTSP.';
  for (let attempt = 1; attempt <= 3; attempt++) {
    // Jika target resolusi diatur (mis. 1920x1080), video di-scale dan di-encode H.264.
    // Jika tidak (width/height = 0), coba salin stream apa adanya dulu.
    const videoCodec =
      scaleFilter || attempt > 1
        ? ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p']
        : ['-c:v', 'copy'];
    const outputArgs = [];
    if (needPhoto) {
      outputArgs.push('-map', '0:v');
      if (scaleFilter) outputArgs.push('-vf', scaleFilter);
      outputArgs.push('-frames:v', '1', '-q:v', '2', foto);
    }
    if (needVideo) {
      outputArgs.push('-map', '0:v');
      if (scaleFilter) outputArgs.push('-vf', scaleFilter);
      outputArgs.push('-t', String(durationSec), ...videoCodec, '-an', video);
    }

    const res = await runFfmpeg([...input, ...outputArgs], { sanitize, timeoutMs });
    if (res.ok) {
      if (needPhoto) log(`[capture:${source}] Tersimpan: ${foto}`);
      if (needVideo) log(`[capture:${source}] Tersimpan: ${video}`);
      return {
        ok: true,
        busy: false,
        message: `Capture ${label} (${resLabel}) berhasil disimpan (${timeWithSec} WITA).`,
        capture: {
          date,
          stamp: hhmmss,
          sessionTime: hhmm,
          captureTimeWita: `${timeWithSec} WITA`,
          mode,
          source,
          durationSec,
          resolution: dims ? `${dims.width}x${dims.height}` : 'original',
          photoFile: needPhoto ? `${date}/${photoFileName}` : null,
          videoFile: needVideo ? `${date}/${videoFileName}` : null,
        },
      };
    }

    lastError = res.error || lastError;
    log(`[capture:${source}] Percobaan ${attempt}/3 gagal`);
    if (attempt < 3) {
      await new Promise((r) => setTimeout(r, 3000));
    }
  }

  return {
    ok: false,
    busy: false,
    message: `Capture ${label} gagal setelah 3 percobaan: ${lastError}`,
    capture: null,
  };
}

function startCaptureScheduler({
  rtspUrl,
  sanitize,
  log,
  times,
  durationSec,
  width = DEFAULT_AUTO_CAPTURE_WIDTH,
  height = DEFAULT_AUTO_CAPTURE_HEIGHT,
  outDir,
  onStart,
  onStartGapMin,
}) {
  const scheduleTimes = normalizeScheduleTimes(times);
  const dims = resolveTargetDimensions(width, height);
  const resLabel = dims ? `${dims.width}x${dims.height}` : 'original';
  const baseOpts = { rtspUrl, outDir, durationSec, width, height, mode: 'both', sanitize, log };
  const done = new Set(); // "tanggal jam" yang sudah diambil, supaya tidak dobel
  let scheduledInFlight = false;

  // Cek tiap 5 detik, bukan satu setTimeout panjang, supaya tetap tepat
  // walaupun laptop sempat sleep atau jam sistem berubah.
  // Jika pada tick tersebut ada capture manual yang sedang berjalan (busy),
  // jangan tandai jadwal sebagai selesai agar tetap dicoba lagi di menit yang sama.
  setInterval(async () => {
    const { date, hhmm } = nowWita();
    const key = `${date} ${hhmm}`;
    if (!scheduleTimes.includes(hhmm) || done.has(key) || scheduledInFlight || busy) return;

    scheduledInFlight = true;
    try {
      const result = await triggerCapture({ ...baseOpts, source: 'scheduled' });
      if (!result.busy) {
        done.add(key);
      }
    } finally {
      scheduledInFlight = false;
    }
  }, 5000);

  log(
    `[capture] Jadwal capture otomatis: ${scheduleTimes.join(', ') || '(kosong)'} WITA (${durationSec} dtk, ${resLabel}) -> ${outDir}`
  );

  // Capture sekali saat server dinyalakan, untuk berjaga-jaga kalau jadwal
  // terlewat. Dilewati kalau baru saja capture, supaya restart nodemon
  // (tiap kali file disimpan) tidak menghasilkan rekaman bertumpuk.
  if (onStart) {
    const gapMs = Date.now() - lastCaptureTime(outDir);
    if (gapMs < onStartGapMin * 60000) {
      log(`[capture] Capture saat start dilewati (capture terakhir ${Math.round(gapMs / 60000)} menit lalu)`);
    } else {
      triggerCapture({ ...baseOpts, source: 'startup' });
    }
  }
}

// URL RTSP dari .env, sama seperti yang dipakai server.js
function rtspUrlFromEnv(env) {
  const { CAM_USER, CAM_PASS, CAM_IP, CAM_RTSP_URL, CAM_PORT = '554', CAM_CHANNEL } = env;
  if (CAM_RTSP_URL) return CAM_RTSP_URL;
  if (!CAM_USER || !CAM_PASS || !CAM_IP) return null;
  return (
    `rtsp://${encodeURIComponent(CAM_USER)}:${encodeURIComponent(CAM_PASS)}` +
    `@${CAM_IP}:${CAM_PORT}/Streaming/Channels/${CAM_CHANNEL}`
  );
}

module.exports = {
  startCaptureScheduler,
  captureNow,
  triggerCapture,
  getCaptureStatus,
  nowWita,
  normalizeScheduleTimes,
  DEFAULT_AUTO_CAPTURE_WIDTH,
  DEFAULT_AUTO_CAPTURE_HEIGHT,
};

// ---------- Dijalankan langsung: `npm run capture` / `node capture.js` ----------
// Ambil foto + video sekali sekarang juga, tanpa menyalakan server.
if (require.main === module) {
  require('dotenv').config({ path: path.join(__dirname, '.env') });
  const rtspUrl = rtspUrlFromEnv(process.env);
  if (!rtspUrl) {
    console.error('CAM_USER, CAM_PASS, dan CAM_IP (atau CAM_RTSP_URL) wajib diisi di file .env');
    process.exit(1);
  }
  const pass = process.env.CAM_PASS;
  const sanitize = (t) => (pass ? t.split(pass).join('****').split(encodeURIComponent(pass)).join('****') : t);
  const log = (...a) =>
    console.log(`[${new Date().toLocaleTimeString('id-ID', { timeZone: 'Asia/Makassar', hour12: false })} WITA]`, ...a);

  captureNow({
    rtspUrl,
    sanitize,
    log,
    mode: 'both',
    source: 'cli',
    durationSec: Number(process.env.CAPTURE_DURATION || 30),
    width: process.env.CAPTURE_WIDTH !== undefined ? Number(process.env.CAPTURE_WIDTH) : DEFAULT_CAPTURE_WIDTH,
    height: process.env.CAPTURE_HEIGHT !== undefined ? Number(process.env.CAPTURE_HEIGHT) : DEFAULT_CAPTURE_HEIGHT,
    outDir: path.join(__dirname, 'captures'),
  }).then((ok) => process.exit(ok ? 0 : 1));
}
