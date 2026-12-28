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

function filterReportBySession(report, session) {
  if (!report || !session || session === 'all') return report;

  const isExactTime = /^\d{2}:\d{2}$/.test(session);
  const matchesTime = (timeStr) =>
    isExactTime ? timeStr === session : timeStr.startsWith(session.slice(0, 2));

  const matchingSessions = (report.sessions || []).filter(
    (s) => s.date !== report.targetDate || matchesTime(s.sessionTime)
  );
  const matchingTracks = (report.tracks || []).filter((t) =>
    (t.observations || []).some(
      (obs) => obs.date === report.targetDate && matchesTime(obs.sessionTime)
    )
  );

  return {
    ...report,
    tracks: matchingTracks,
    sessions: matchingSessions,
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
    report,
    message,
  };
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
      MANUAL_BOXES_FILE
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
      MANUAL_BOXES_FILE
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
  scanCapturedSessions,
  CAPTURES_DIR,
  RESULTS_DIR,
};

