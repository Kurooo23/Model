// analysisService.js
// Menghubungkan server Node.js dengan worker Python (chili_analyzer) serta folder captures/ dan results/.

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { spawn, spawnSync } = require('child_process');

const ROOT_DIR = path.resolve(__dirname, '..');
const ANALYZER_DIR = path.join(ROOT_DIR, 'analyzer');
const CAPTURES_DIR = path.join(__dirname, 'captures');
const RESULTS_DIR = path.join(__dirname, 'results');
const MANUAL_BOXES_FILE = path.join(RESULTS_DIR, 'manual_boxes.json');
const SESSION_POT_ZONES_FILE = path.join(RESULTS_DIR, 'session_pot_zones.json');
const DETECTION_OVERRIDES_FILE = path.join(RESULTS_DIR, 'detection_overrides.json');
const VALID_OVERRIDE_ACTIONS = new Set(['delete', 'not_anomaly', 'mark_anomaly']);

const VARIETY_PRESETS = {
  umum: { ripeRefIndex: 40.0, unripeThresholdIndex: 0.0 },
  bara: { ripeRefIndex: 33.0, unripeThresholdIndex: 0.0 },
  pelita: { ripeRefIndex: 40.0, unripeThresholdIndex: 0.0 },
  juwita: { ripeRefIndex: 32.0, unripeThresholdIndex: 4.0 },
};

const DEFAULT_POT_ZONES = [
  { id: 'Pot C', variety: 'umum', xMin: 0.0, xMax: 0.4, ...VARIETY_PRESETS.umum },
  { id: 'Pot B', variety: 'bara', xMin: 0.4, xMax: 0.77, ...VARIETY_PRESETS.bara },
  { id: 'Pot A', variety: 'pelita', xMin: 0.77, xMax: 1.0, ...VARIETY_PRESETS.pelita },
];

let cachedVerifiedPython = null;

function findPythonExecutable() {
  const envPython = (process.env.ANALYZER_PYTHON || '').trim();
  const candidates = [
    envPython,
    path.join(ANALYZER_DIR, '.venv', 'Scripts', 'python.exe'),
    path.join(ANALYZER_DIR, '.venv', 'bin', 'python'),
    process.platform === 'win32' ? 'python' : 'python3',
    process.platform === 'win32' ? 'py' : null,
  ].filter(Boolean);

  for (const cmd of candidates) {
    if (path.isAbsolute(cmd) && !fs.existsSync(cmd)) continue;
    const probe = spawnSync(cmd, ['--version'], { stdio: 'ignore' });
    if (probe.status === 0) return cmd;
  }
  return null;
}

function findPythonWorker() {
  const scriptPath = path.join(ANALYZER_DIR, 'main.py');
  if (!fs.existsSync(scriptPath)) {
    return { ready: false, reason: 'missing_script', scriptPath, pythonExe: null };
  }

  const pythonExe = findPythonExecutable();
  if (!pythonExe) {
    return { ready: false, reason: 'missing_python', scriptPath, pythonExe: null };
  }

  if (cachedVerifiedPython === pythonExe) {
    return { ready: true, reason: null, scriptPath, pythonExe };
  }

  const depsCheck = spawnSync(pythonExe, ['-c', 'import onnxruntime, numpy, PIL'], {
    cwd: ANALYZER_DIR,
    stdio: 'ignore',
  });
  if (depsCheck.status !== 0) {
    return { ready: false, reason: 'missing_deps', scriptPath, pythonExe };
  }

  cachedVerifiedPython = pythonExe;
  return { ready: true, reason: null, scriptPath, pythonExe };
}

function getConfigPath() {
  const custom = path.join(ANALYZER_DIR, 'config.json');
  if (fs.existsSync(custom)) return custom;
  const example = path.join(ANALYZER_DIR, 'config.example.json');
  return fs.existsSync(example) ? example : null;
}

function resolveModelInfo(configPath) {
  let rawModelPath = 'models/rtdetr_chili.onnx';
  if (configPath && fs.existsSync(configPath)) {
    try {
      const parsed = JSON.parse(fs.readFileSync(configPath, 'utf8'));
      if (typeof parsed.modelPath === 'string' && parsed.modelPath.trim()) {
        rawModelPath = parsed.modelPath.trim();
      }
    } catch {
      // Gunakan default jika config belum valid
    }
  }

  const resolved = path.isAbsolute(rawModelPath)
    ? rawModelPath
    : path.resolve(ANALYZER_DIR, rawModelPath);
  return {
    modelPath: resolved,
    modelExists: fs.existsSync(resolved),
  };
}

function scanCapturedSessions(date) {
  if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return [];
  const dayDir = path.join(CAPTURES_DIR, date);
  if (!fs.existsSync(dayDir)) return [];

  const entries = fs.readdirSync(dayDir, { withFileTypes: true });
  const byStamp = new Map();

  for (const entry of entries) {
    if (!entry.isFile()) continue;
    const name = entry.name;
    const match = /^(auto_)?(?:(\d{8})_)?(\d{6})_(foto\.jpg|video\.mp4)$/.exec(name);
    if (!match) continue;

    const isAuto = Boolean(match[1]);
    const stamp = match[3];
    const kind = match[4];
    const sessionTime = `${stamp.slice(0, 2)}:${stamp.slice(2, 4)}`;
    const captureTimeWita = `${stamp.slice(0, 2)}:${stamp.slice(2, 4)}:${stamp.slice(4, 6)}`;
    if (!byStamp.has(stamp)) {
      byStamp.set(stamp, {
        stamp,
        isAuto,
        sessionTime,
        captureTimeWita,
        photoFile: null,
        videoFile: null,
      });
    }
    const item = byStamp.get(stamp);
    if (isAuto) item.isAuto = true;
    if (kind === 'foto.jpg') item.photoFile = `${date}/${name}`;
    if (kind === 'video.mp4') item.videoFile = `${date}/${name}`;
  }

  return Array.from(byStamp.values()).sort((a, b) => a.stamp.localeCompare(b.stamp));
}

function matchesSessionFilter(timeStr, sessionFilter) {
  if (!sessionFilter || sessionFilter === 'all') return true;
  const rawTime = String(timeStr || '').trim();
  const rawFilter = String(sessionFilter).trim();
  if (!rawTime) return false;
  if (rawTime === rawFilter) return true;

  const hour = Number.parseInt(rawTime.slice(0, 2), 10);
  if (!Number.isFinite(hour)) return false;

  if (rawFilter === '08:00') return hour >= 7 && hour <= 10;
  if (rawFilter === '13:00') return hour >= 11 && hour <= 14;
  if (rawFilter === '17:00') return hour >= 15 && hour <= 18;
  return false;
}

function filterReportBySession(report, session) {
  if (!report || !session || session === 'all') return report;

  const matchesTime = (timeStr) => matchesSessionFilter(timeStr, session);

  const matchingSessions = (report.sessions || []).filter(
    (s) => s.date !== report.targetDate || matchesTime(s.sessionTime)
  );
  const matchingTracks = (report.tracks || []).filter((t) =>
    (t.observations || []).some(
      (obs) => obs.date === report.targetDate && matchesTime(obs.sessionTime)
    )
  );

  const stageStats = new Map();
  let totalDetectionsOnTargetDate = 0;
  for (const track of matchingTracks) {
    const matchedObs = (track.observations || []).filter(
      (obs) => obs.date === report.targetDate && matchesTime(obs.sessionTime)
    );
    if (!matchedObs.length) continue;
    const latest = matchedObs[matchedObs.length - 1];
    const stageName = latest.stage || track.currentStage || 'Mentah';
    const entry = stageStats.get(stageName) || { count: 0, confSum: 0 };
    entry.count += 1;
    entry.confSum += Number(latest.confidence ?? 0);
    stageStats.set(stageName, entry);
    totalDetectionsOnTargetDate += 1;
  }

  const classSummary = Array.isArray(report.classSummary)
    ? report.classSummary.map((row) => {
        const entry = stageStats.get(row.stageClass);
        return {
          ...row,
          objectCount: entry ? entry.count : 0,
          avgConfidence: entry && entry.count > 0 ? entry.confSum / entry.count : 0,
        };
      })
    : report.classSummary;

  return {
    ...report,
    tracks: matchingTracks,
    sessions: matchingSessions,
    classSummary,
    totalDetectionsOnTargetDate,
    totalTracks: matchingTracks.length,
  };
}

function workerNotReadyMessage(reason) {
  if (reason === 'missing_script') {
    return 'Script worker Python (analyzer/main.py) belum ditemukan.';
  }
  if (reason === 'missing_python') {
    return 'Runtime Python belum ditemukan. Pasang Python lalu buat virtual environment di folder analyzer.';
  }
  return 'Dependensi Python (onnxruntime, numpy, pillow) belum terpasang. Jalankan `pip install -r requirements.txt` di folder analyzer.';
}

function getAnalysis({ date, session = 'all' }) {
  const worker = findPythonWorker();
  const configPath = getConfigPath();
  const { modelPath, modelExists } = resolveModelInfo(configPath);
  const capturedSessions = scanCapturedSessions(date);

  const resultFile = path.join(RESULTS_DIR, `${date}.json`);
  let report = null;
  if (fs.existsSync(resultFile)) {
    try {
      const parsed = JSON.parse(fs.readFileSync(resultFile, 'utf8'));
      report = filterReportBySession(parsed, session);
    } catch {
      report = null;
    }
  }

  let status = 'empty';
  let message = `Belum ada capture untuk tanggal ${date}.`;

  if (report) {
    status = 'ready';
    message = `Menampilkan hasil analisis Python RT-DETR untuk tanggal ${date}.`;
  } else if (!worker.ready) {
    status = 'analyzer_not_ready';
    message = workerNotReadyMessage(worker.reason);
  } else if (!modelExists) {
    status = 'model_missing';
    message = `Model RT-DETR ONNX belum ditemukan di ${modelPath}. Ekspor model RT-DETR ke .onnx terlebih dahulu.`;
  } else if (capturedSessions.length > 0) {
    status = 'pending_run';
    message = `Ditemukan ${capturedSessions.length} sesi capture pada ${date}, siap dijalankan oleh worker Python.`;
  }

  const manualBoxes = getManualBoxes(date);
  const potZones = getPotZones();
  const sessionPotZones = getSessionPotZones(date);
  const detectionOverrides = getDetectionOverrides(date);

  return {
    status,
    date,
    sessionFilter: session,
    analyzerRuntime: 'python',
    analyzerReady: worker.ready,
    analyzerBinaryReady: worker.ready,
    modelExists,
    modelPath,
    capturedSessions,
    manualBoxes,
    potZones,
    sessionPotZones,
    detectionOverrides,
    report,
    message,
  };
}

function normalizePotZones(rawZones) {
  if (!Array.isArray(rawZones) || rawZones.length === 0) return null;
  const normalized = [];
  for (let i = 0; i < rawZones.length; i += 1) {
    const z = rawZones[i];
    if (!z || typeof z !== 'object') return null;
    const id = String(z.id || `Pot ${String.fromCharCode(65 + i)}`).trim();
    const rawVar = String(z.variety || 'umum').trim().toLowerCase();
    const variety = VARIETY_PRESETS[rawVar] ? rawVar : 'umum';
    const preset = VARIETY_PRESETS[variety];
    const xMin = Number(z.xMin);
    const xMax = Number(z.xMax);
    if (!Number.isFinite(xMin) || !Number.isFinite(xMax) || xMax <= xMin) return null;
    const ripeRefIndex =
      z.ripeRefIndex !== undefined && Number.isFinite(Number(z.ripeRefIndex))
        ? Number(z.ripeRefIndex)
        : preset.ripeRefIndex;
    const unripeThresholdIndex =
      z.unripeThresholdIndex !== undefined && Number.isFinite(Number(z.unripeThresholdIndex))
        ? Number(z.unripeThresholdIndex)
        : preset.unripeThresholdIndex;
    normalized.push({
      id,
      variety,
      xMin: Number(Math.max(0, Math.min(1, xMin)).toFixed(4)),
      xMax: Number(Math.max(0, Math.min(1, xMax)).toFixed(4)),
      ripeRefIndex,
      unripeThresholdIndex,
    });
  }
  return normalized.sort((a, b) => a.xMin - b.xMin);
}

function getPotZones() {
  const cfgPath = getConfigPath();
  if (cfgPath && fs.existsSync(cfgPath)) {
    try {
      const parsed = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));
      const zones = normalizePotZones(parsed.potZones);
      if (zones) return zones;
    } catch {
      // fallback default
    }
  }
  return DEFAULT_POT_ZONES.map((z) => ({ ...z }));
}

function readAllSessionPotZones() {
  if (!fs.existsSync(SESSION_POT_ZONES_FILE)) return {};
  try {
    const parsed = JSON.parse(fs.readFileSync(SESSION_POT_ZONES_FILE, 'utf8'));
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
  } catch {
    return {};
  }
}

function writeAllSessionPotZones(map) {
  fs.mkdirSync(RESULTS_DIR, { recursive: true });
  fs.writeFileSync(SESSION_POT_ZONES_FILE, JSON.stringify(map, null, 2) + '\n', 'utf8');
}

function getSessionPotZones(date) {
  const all = readAllSessionPotZones();
  if (!date) return all;
  const out = {};
  const prefix = `${date}|`;
  for (const [key, rawZones] of Object.entries(all)) {
    if (!key.startsWith(prefix)) continue;
    const sessionTime = key.slice(prefix.length);
    const normalized = normalizePotZones(rawZones);
    if (sessionTime && normalized) {
      out[sessionTime] = normalized;
    }
  }
  return out;
}

async function savePotZones({ potZones, date, sessionTime, scope = 'global' }) {
  const normalized = normalizePotZones(potZones);
  if (!normalized) {
    return {
      ok: false,
      status: 'invalid_input',
      message: 'Konfigurasi potZones tidak valid (pastikan xMin < xMax dan varietas bara/pelita/juwita).',
    };
  }

  const normalizedScope = scope === 'session' ? 'session' : 'global';
  if (normalizedScope === 'session') {
    if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) {
      return {
        ok: false,
        status: 'invalid_input',
        message: 'Tanggal (YYYY-MM-DD) wajib diisi untuk menyimpan pot per sesi.',
      };
    }
    const cleanTime = typeof sessionTime === 'string' ? sessionTime.trim() : '';
    if (!cleanTime) {
      return {
        ok: false,
        status: 'invalid_input',
        message: 'Jam sesi (sessionTime) wajib diisi untuk menyimpan pot per sesi.',
      };
    }
    const all = readAllSessionPotZones();
    all[`${date}|${cleanTime}`] = normalized;
    writeAllSessionPotZones(all);

    const recomputed = await recomputeLocalAnalysis(date);
    return {
      ...recomputed,
      scope: 'session',
      sessionTime: cleanTime,
      potZones: getPotZones(),
      sessionPotZones: getSessionPotZones(date),
    };
  }

  const targetCfgPath = path.join(ANALYZER_DIR, 'config.json');
  const sourceCfgPath = getConfigPath();
  let configData = {};
  if (sourceCfgPath && fs.existsSync(sourceCfgPath)) {
    try {
      configData = JSON.parse(fs.readFileSync(sourceCfgPath, 'utf8'));
    } catch {
      configData = {};
    }
  }

  configData.potZones = normalized;
  fs.writeFileSync(targetCfgPath, JSON.stringify(configData, null, 2) + '\n', 'utf8');

  if (typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date)) {
    const recomputed = await recomputeLocalAnalysis(date);
    return {
      ...recomputed,
      scope: 'global',
      potZones: normalized,
      sessionPotZones: getSessionPotZones(date),
    };
  }

  return {
    ok: true,
    recomputed: false,
    scope: 'global',
    potZones: normalized,
  };
}

async function deleteSessionPotZones({ date, sessionTime }) {
  if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) {
    return { ok: false, status: 'invalid_input', message: 'Tanggal (YYYY-MM-DD) tidak valid.' };
  }
  const cleanTime = typeof sessionTime === 'string' ? sessionTime.trim() : '';
  if (!cleanTime) {
    return { ok: false, status: 'invalid_input', message: 'Jam sesi (sessionTime) wajib diisi.' };
  }
  const all = readAllSessionPotZones();
  const key = `${date}|${cleanTime}`;
  if (Object.prototype.hasOwnProperty.call(all, key)) {
    delete all[key];
    writeAllSessionPotZones(all);
  }
  const recomputed = await recomputeLocalAnalysis(date);
  return {
    ...recomputed,
    resetSessionTime: cleanTime,
    potZones: getPotZones(),
    sessionPotZones: getSessionPotZones(date),
  };
}

function readAllDetectionOverrides() {
  if (!fs.existsSync(DETECTION_OVERRIDES_FILE)) return [];
  try {
    const parsed = JSON.parse(fs.readFileSync(DETECTION_OVERRIDES_FILE, 'utf8'));
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function writeAllDetectionOverrides(items) {
  fs.mkdirSync(RESULTS_DIR, { recursive: true });
  fs.writeFileSync(DETECTION_OVERRIDES_FILE, JSON.stringify(items, null, 2) + '\n', 'utf8');
}

function getDetectionOverrides(date) {
  const all = readAllDetectionOverrides();
  if (!date) return all;
  return all.filter((item) => item.date === date);
}

async function addDetectionOverride({ date, sessionTime, bbox, action, note = '' }) {
  if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) {
    return { ok: false, status: 'invalid_input', message: 'Tanggal (YYYY-MM-DD) tidak valid.' };
  }
  const cleanAction = String(action || '').trim().toLowerCase();
  if (!VALID_OVERRIDE_ACTIONS.has(cleanAction)) {
    return {
      ok: false,
      status: 'invalid_input',
      message: 'Aksi koreksi harus salah satu dari: delete, not_anomaly, mark_anomaly.',
    };
  }
  const normalizedBbox = normalizeManualBbox(bbox);
  if (!normalizedBbox) {
    return { ok: false, status: 'invalid_input', message: 'Koordinat bbox tidak valid.' };
  }

  const entry = {
    id: crypto.randomUUID(),
    date,
    sessionTime: typeof sessionTime === 'string' ? sessionTime.trim() : '',
    bbox: normalizedBbox,
    action: cleanAction,
    note: typeof note === 'string' ? note.trim() : '',
    createdAt: new Date().toISOString(),
  };

  const all = readAllDetectionOverrides();
  all.push(entry);
  writeAllDetectionOverrides(all);

  const recomputed = await recomputeLocalAnalysis(date);
  return {
    ...recomputed,
    detectionOverride: entry,
  };
}

async function deleteDetectionOverride({ id, date }) {
  if (typeof id !== 'string' || !id.trim()) {
    return { ok: false, status: 'invalid_input', message: 'ID koreksi wajib diisi.' };
  }
  const all = readAllDetectionOverrides();
  const target = all.find((item) => item.id === id);
  if (!target) {
    return { ok: false, status: 'not_found', message: 'Koreksi deteksi tidak ditemukan.' };
  }
  writeAllDetectionOverrides(all.filter((item) => item.id !== id));
  const resolvedDate =
    typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date) ? date : target.date;
  const recomputed = await recomputeLocalAnalysis(resolvedDate);
  return {
    ...recomputed,
    deletedId: id,
  };
}

function readEnvKeyFromFile(envPath, keyName) {
  if (!fs.existsSync(envPath)) return '';
  try {
    const lines = fs.readFileSync(envPath, 'utf8').split(/\r?\n/);
    const regex = new RegExp(`^\\s*${keyName}\\s*=\\s*(.+)\\s*$`);
    for (const line of lines) {
      const m = regex.exec(line);
      if (m) return m[1].trim().replace(/^['"]|['"]$/g, '');
    }
  } catch {
    return '';
  }
  return '';
}

function syncSupabaseAnalysis({ date, allDates = false }) {
  return new Promise((resolve) => {
    const worker = findPythonWorker();
    if (!worker.ready) {
      return resolve({
        ok: false,
        status: 'analyzer_not_ready',
        message: workerNotReadyMessage(worker.reason),
      });
    }

    const backendEnv = path.join(__dirname, '.env');
    const frontendEnv = path.join(ROOT_DIR, 'frontend', '.env');
    const supabaseUrl = (
      process.env.SUPABASE_URL ||
      readEnvKeyFromFile(backendEnv, 'SUPABASE_URL') ||
      readEnvKeyFromFile(frontendEnv, 'VITE_SUPABASE_URL') ||
      ''
    ).trim();
    const supabaseKey = (
      process.env.SUPABASE_SERVICE_ROLE_KEY ||
      process.env.SUPABASE_ROLE_KEY ||
      process.env.SUPABASE_KEY ||
      readEnvKeyFromFile(backendEnv, 'SUPABASE_SERVICE_ROLE_KEY') ||
      readEnvKeyFromFile(backendEnv, 'SUPABASE_ROLE_KEY') ||
      readEnvKeyFromFile(backendEnv, 'SUPABASE_KEY') ||
      ''
    ).trim();

    if (!supabaseUrl || !supabaseKey) {
      return resolve({
        ok: false,
        status: 'missing_credentials',
        message:
          'SUPABASE_URL dan SUPABASE_SERVICE_ROLE_KEY belum diisi di backend/.env. Tambahkan keduanya di backend/.env agar tombol Sync di web bisa langsung menghitung ulang Supabase dalam hitungan detik.',
      });
    }

    const configPath = getConfigPath();
    const args = [worker.scriptPath, 'sync-manual'];
    if (configPath) args.push('--config', configPath);
    if (typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date)) {
      args.push('--date', date);
    }
    if (allDates) {
      args.push('--all-dates');
    }

    const proc = spawn(worker.pythonExe, args, {
      cwd: ANALYZER_DIR,
      env: {
        ...process.env,
        SUPABASE_URL: supabaseUrl,
        SUPABASE_SERVICE_ROLE_KEY: supabaseKey,
      },
    });

    let stdout = '';
    let stderr = '';
    proc.stdout.on('data', (chunk) => (stdout += chunk));
    proc.stderr.on('data', (chunk) => (stderr += chunk));

    proc.on('close', (code) => {
      if (code !== 0) {
        return resolve({
          ok: false,
          status: 'error',
          message: stderr.trim() || stdout.trim() || `Sync Supabase gagal (kode ${code}).`,
        });
      }
      try {
        const parsed = JSON.parse(stdout.trim());
        return resolve({ ok: true, ...parsed });
      } catch {
        return resolve({ ok: true, status: 'ok', message: 'Sync Supabase selesai.' });
      }
    });

    proc.on('error', (err) => {
      resolve({
        ok: false,
        status: 'error',
        message: `Gagal menjalankan worker Python sync-manual: ${err.message}`,
      });
    });
  });
}

function readAllManualBoxes() {
  if (!fs.existsSync(MANUAL_BOXES_FILE)) return [];
  try {
    const parsed = JSON.parse(fs.readFileSync(MANUAL_BOXES_FILE, 'utf8'));
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function writeAllManualBoxes(items) {
  fs.mkdirSync(RESULTS_DIR, { recursive: true });
  fs.writeFileSync(MANUAL_BOXES_FILE, JSON.stringify(items, null, 2), 'utf8');
}

function getManualBoxes(date) {
  const all = readAllManualBoxes();
  if (!date) return all;
  return all.filter((item) => item.date === date);
}

function normalizeManualBbox(rawBbox) {
  if (!rawBbox || typeof rawBbox !== 'object') return null;
  const x1 = Number(rawBbox.x1);
  const y1 = Number(rawBbox.y1);
  const x2 = Number(rawBbox.x2);
  const y2 = Number(rawBbox.y2);
  if (![x1, y1, x2, y2].every(Number.isFinite)) return null;
  const clampedX1 = Math.max(0, Math.min(1, Math.min(x1, x2)));
  const clampedY1 = Math.max(0, Math.min(1, Math.min(y1, y2)));
  const clampedX2 = Math.max(0, Math.min(1, Math.max(x1, x2)));
  const clampedY2 = Math.max(0, Math.min(1, Math.max(y1, y2)));
  if (clampedX2 - clampedX1 < 0.005 || clampedY2 - clampedY1 < 0.005) return null;
  return {
    x1: Number(clampedX1.toFixed(6)),
    y1: Number(clampedY1.toFixed(6)),
    x2: Number(clampedX2.toFixed(6)),
    y2: Number(clampedY2.toFixed(6)),
  };
}

function recomputeLocalAnalysis(date) {
  return new Promise((resolve) => {
    const worker = findPythonWorker();
    if (!worker.ready) {
      return resolve({
        ok: true,
        recomputed: false,
        warning: workerNotReadyMessage(worker.reason),
        ...getAnalysis({ date, session: 'all' }),
      });
    }

    const configPath = getConfigPath();
    const args = [worker.scriptPath, 'recompute-local'];
    if (configPath) args.push('--config', configPath);
    args.push(
      '--captures-dir',
      CAPTURES_DIR,
      '--output-dir',
      RESULTS_DIR,
      '--date',
      date,
      '--manual-boxes',
      MANUAL_BOXES_FILE,
      '--session-pot-zones',
      SESSION_POT_ZONES_FILE
    );

    const proc = spawn(worker.pythonExe, args, { cwd: ANALYZER_DIR });
    let stdout = '';
    let stderr = '';
    proc.stdout.on('data', (chunk) => (stdout += chunk));
    proc.stderr.on('data', (chunk) => (stderr += chunk));

    proc.on('close', (code) => {
      if (code !== 0) {
        return resolve({
          ok: false,
          status: 'error',
          message: stderr.trim() || stdout.trim() || `Worker Python berhenti dengan kode ${code}`,
        });
      }
      return resolve({
        ok: true,
        recomputed: true,
        ...getAnalysis({ date, session: 'all' }),
      });
    });

    proc.on('error', (err) => {
      resolve({
        ok: false,
        status: 'error',
        message: `Gagal menjalankan worker Python: ${err.message}`,
      });
    });
  });
}

async function addManualBox({ date, sessionTime, imagePath, bbox, note = '' }) {
  if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) {
    return { ok: false, status: 'invalid_input', message: 'Tanggal (YYYY-MM-DD) tidak valid.' };
  }
  const normalizedBbox = normalizeManualBbox(bbox);
  if (!normalizedBbox) {
    return {
      ok: false,
      status: 'invalid_input',
      message: 'Koordinat kotak manual terlalu kecil atau tidak valid.',
    };
  }

  const entry = {
    id: crypto.randomUUID(),
    date,
    sessionTime: typeof sessionTime === 'string' && sessionTime.trim() ? sessionTime.trim() : '',
    imagePath: typeof imagePath === 'string' ? imagePath.trim().replace(/^\/+/, '') : '',
    bbox: normalizedBbox,
    note: typeof note === 'string' ? note.trim() : '',
    createdAt: new Date().toISOString(),
  };

  const all = readAllManualBoxes();
  all.push(entry);
  writeAllManualBoxes(all);

  const recomputed = await recomputeLocalAnalysis(date);
  return {
    ...recomputed,
    manualBox: entry,
  };
}

async function deleteManualBox({ id, date }) {
  if (typeof id !== 'string' || !id.trim()) {
    return { ok: false, status: 'invalid_input', message: 'ID kotak manual wajib diisi.' };
  }
  const all = readAllManualBoxes();
  const target = all.find((item) => item.id === id);
  if (!target) {
    return { ok: false, status: 'not_found', message: 'Kotak manual tidak ditemukan.' };
  }
  const remaining = all.filter((item) => item.id !== id);
  writeAllManualBoxes(remaining);

  const resolvedDate =
    typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date) ? date : target.date;
  const recomputed = await recomputeLocalAnalysis(resolvedDate);
  return {
    ...recomputed,
    deletedId: id,
  };
}

function runAnalysis(date) {
  return new Promise((resolve) => {
    const worker = findPythonWorker();
    if (!worker.ready) {
      return resolve({
        ok: false,
        status: 'analyzer_not_ready',
        message: workerNotReadyMessage(worker.reason),
      });
    }

    const configPath = getConfigPath();
    const { modelPath, modelExists } = resolveModelInfo(configPath);
    if (!modelExists) {
      return resolve({
        ok: false,
        status: 'model_missing',
        message: `Model RT-DETR ONNX belum ditemukan di ${modelPath}.`,
      });
    }

    const args = [worker.scriptPath, 'analyze'];
    if (configPath) args.push('--config', configPath);
    args.push(
      '--captures-dir',
      CAPTURES_DIR,
      '--output-dir',
      RESULTS_DIR,
      '--date',
      date,
      '--manual-boxes',
      MANUAL_BOXES_FILE,
      '--session-pot-zones',
      SESSION_POT_ZONES_FILE
    );

    const proc = spawn(worker.pythonExe, args, { cwd: ANALYZER_DIR });
    let stdout = '';
    let stderr = '';

    proc.stdout.on('data', (chunk) => {
      stdout += chunk;
    });
    proc.stderr.on('data', (chunk) => {
      stderr += chunk;
    });

    proc.on('close', (code) => {
      if (code !== 0) {
        return resolve({
          ok: false,
          status: 'error',
          message: stderr.trim() || stdout.trim() || `Worker Python berhenti dengan kode ${code}`,
        });
      }
      return resolve({
        ok: true,
        ...getAnalysis({ date, session: 'all' }),
      });
    });

    proc.on('error', (err) => {
      resolve({
        ok: false,
        status: 'error',
        message: `Gagal menjalankan worker Python: ${err.message}`,
      });
    });
  });
}

module.exports = {
  getAnalysis,
  runAnalysis,
  recomputeLocalAnalysis,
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
};

