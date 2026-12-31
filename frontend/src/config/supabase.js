import { createClient } from '@supabase/supabase-js'

const supabaseUrl = (import.meta.env.VITE_SUPABASE_URL || '').trim()
const supabaseAnonKey = (import.meta.env.VITE_SUPABASE_ANON_KEY || '').trim()

export const isSupabaseEnabled = Boolean(supabaseUrl && supabaseAnonKey)

export const supabase = isSupabaseEnabled
  ? createClient(supabaseUrl, supabaseAnonKey)
  : null

function filterReportBySession(report, session) {
  if (!report || !session || session === 'all') return report

  const isExactTime = /^\d{2}:\d{2}$/.test(session)
  const matchesTime = (timeStr) =>
    isExactTime ? timeStr === session : String(timeStr || '').startsWith(session.slice(0, 2))

  const matchingSessions = (report.sessions || []).filter(
    (s) => s.date !== report.targetDate || matchesTime(s.sessionTime),
  )
  const matchingTracks = (report.tracks || []).filter((t) =>
    (t.observations || []).some(
      (obs) => obs.date === report.targetDate && matchesTime(obs.sessionTime),
    ),
  )

  return {
    ...report,
    tracks: matchingTracks,
    sessions: matchingSessions,
  }
}

export async function checkSupabaseHealth() {
  if (!supabase) {
    throw new Error('Supabase belum dikonfigurasi')
  }

  const { count, error } = await supabase
    .from('capture_sessions')
    .select('id', { count: 'exact', head: true })

  if (error) {
    throw new Error(error.message)
  }

  return {
    ok: true,
    totalSessions: count ?? 0,
  }
}

export const VARIETY_PRESETS = {
  umum: { label: 'Umum / Standar', ripeRefIndex: 40, unripeThresholdIndex: 0 },
  bara: { label: 'Bara', ripeRefIndex: 35, unripeThresholdIndex: 0 },
  pelita: { label: 'Pelita', ripeRefIndex: 40, unripeThresholdIndex: 0 },
  juwita: { label: 'Juwita', ripeRefIndex: 32, unripeThresholdIndex: 4 },
}

export const DEFAULT_POT_ZONES = [
  { id: 'Pot C', variety: 'umum', xMin: 0.0, xMax: 0.4, ...VARIETY_PRESETS.umum },
  { id: 'Pot B', variety: 'bara', xMin: 0.4, xMax: 0.78, ...VARIETY_PRESETS.bara },
  { id: 'Pot A', variety: 'pelita', xMin: 0.78, xMax: 1.0, ...VARIETY_PRESETS.pelita },
]

export async function fetchSupabaseAnalysis({ date, session = 'all' }) {
  if (!supabase) {
    throw new Error('Supabase belum dikonfigurasi')
  }

  const [sessionsRes, reportRes, manualRes, potZonesRes, sessionPotZonesRes, overridesRes] =
    await Promise.all([
      supabase
        .from('capture_sessions')
        .select('id, capture_date, session_time, captured_at, image_url, total_detections, inference_ms, fps, source')
        .eq('capture_date', date)
        .order('session_time', { ascending: true }),
      supabase
        .from('daily_reports')
        .select('target_date, total_sessions, total_tracks, average_rate_per_day, report_json, updated_at')
        .eq('target_date', date)
        .maybeSingle(),
      supabase
        .from('manual_boxes')
        .select('id, capture_date, session_time, bbox_x1, bbox_y1, bbox_x2, bbox_y2, note, created_at')
        .eq('capture_date', date)
        .order('created_at', { ascending: true }),
      supabase
        .from('pot_zones')
        .select('id, variety, x_min, x_max, ripe_ref_index, unripe_threshold_index')
        .order('x_min', { ascending: true }),
      supabase
        .from('session_pot_zones')
        .select('capture_date, session_time, pot_id, variety, x_min, x_max, ripe_ref_index, unripe_threshold_index')
        .eq('capture_date', date)
        .order('x_min', { ascending: true }),
      supabase
        .from('detection_overrides')
        .select('id, capture_date, session_time, bbox_x1, bbox_y1, bbox_x2, bbox_y2, action, note, created_at')
        .eq('capture_date', date)
        .order('created_at', { ascending: true }),
    ])

  if (sessionsRes.error) {
    throw new Error(sessionsRes.error.message)
  }
  if (reportRes.error) {
    throw new Error(reportRes.error.message)
  }

  // Aman jika tabel manual_boxes / pot_zones belum dibuat di Supabase
  const manualBoxesTableReady = !manualRes.error
  const manualBoxes = manualBoxesTableReady
    ? (manualRes.data || []).map((row) => ({
        id: row.id,
        date: row.capture_date,
        sessionTime: row.session_time,
        bbox: {
          x1: Number(row.bbox_x1),
          y1: Number(row.bbox_y1),
          x2: Number(row.bbox_x2),
          y2: Number(row.bbox_y2),
        },
        note: row.note || '',
        createdAt: row.created_at,
      }))
    : []

  const potZonesTableReady = !potZonesRes.error
  const potZones =
    potZonesTableReady && Array.isArray(potZonesRes.data) && potZonesRes.data.length > 0
      ? potZonesRes.data.map((row) => {
          const v = String(row.variety || 'umum').toLowerCase()
          const preset = VARIETY_PRESETS[v] || VARIETY_PRESETS.umum
          return {
            id: row.id,
            variety: v,
            xMin: Number(row.x_min),
            xMax: Number(row.x_max),
            ripeRefIndex:
              row.ripe_ref_index != null ? Number(row.ripe_ref_index) : preset.ripeRefIndex,
            unripeThresholdIndex:
              row.unripe_threshold_index != null
                ? Number(row.unripe_threshold_index)
                : preset.unripeThresholdIndex,
          }
        })
      : DEFAULT_POT_ZONES.map((z) => ({ ...z }))

  const sessionPotZonesTableReady = !sessionPotZonesRes.error
  const sessionPotZones = {}
  if (sessionPotZonesTableReady && Array.isArray(sessionPotZonesRes.data)) {
    for (const row of sessionPotZonesRes.data) {
      const sTime = String(row.session_time || '').trim()
      if (!sTime) continue
      const v = String(row.variety || 'umum').toLowerCase()
      const preset = VARIETY_PRESETS[v] || VARIETY_PRESETS.umum
      if (!sessionPotZones[sTime]) sessionPotZones[sTime] = []
      sessionPotZones[sTime].push({
        id: row.pot_id,
        variety: v,
        xMin: Number(row.x_min),
        xMax: Number(row.x_max),
        ripeRefIndex:
          row.ripe_ref_index != null ? Number(row.ripe_ref_index) : preset.ripeRefIndex,
        unripeThresholdIndex:
          row.unripe_threshold_index != null
            ? Number(row.unripe_threshold_index)
            : preset.unripeThresholdIndex,
      })
    }
    for (const list of Object.values(sessionPotZones)) {
      list.sort((a, b) => a.xMin - b.xMin)
    }
  }

  const detectionOverridesTableReady = !overridesRes.error
  const detectionOverrides = detectionOverridesTableReady
    ? (overridesRes.data || []).map((row) => ({
        id: row.id,
        date: row.capture_date,
        sessionTime: row.session_time,
        bbox: {
          x1: Number(row.bbox_x1),
          y1: Number(row.bbox_y1),
          x2: Number(row.bbox_x2),
          y2: Number(row.bbox_y2),
        },
        action: String(row.action || ''),
        note: row.note || '',
        createdAt: row.created_at,
      }))
    : []

  const capturedSessions = (sessionsRes.data || []).map((row) => ({
    id: row.id,
    sessionTime: row.session_time,
    captureTimeWita: row.session_time,
    photoFile: row.image_url,
    imageUrl: row.image_url,
    totalDetections: row.total_detections,
    inferenceMs: row.inference_ms,
    fps: row.fps,
    isScheduledSlot: ['08:00', '13:00', '17:00'].includes(row.session_time),
  }))

  const rawReport = reportRes.data?.report_json ?? null
  const report = rawReport ? filterReportBySession(rawReport, session) : null

  if (report) {
    return {
      status: 'ready',
      date,
      sessionFilter: session,
      analyzerRuntime: 'github-actions-supabase',
      analyzerReady: true,
      modelExists: true,
      manualBoxesTableReady,
      potZonesTableReady,
      sessionPotZonesTableReady,
      detectionOverridesTableReady,
      capturedSessions,
      manualBoxes,
      potZones,
      sessionPotZones,
      detectionOverrides,
      report,
      message: `Menampilkan hasil analisis RT-DETR dari Supabase untuk tanggal ${date}.`,
    }
  }

  return {
    status: 'empty',
    date,
    sessionFilter: session,
    analyzerRuntime: 'github-actions-supabase',
    analyzerReady: true,
    modelExists: true,
    manualBoxesTableReady,
    potZonesTableReady,
    sessionPotZonesTableReady,
    detectionOverridesTableReady,
    capturedSessions,
    manualBoxes,
    potZones,
    sessionPotZones,
    detectionOverrides,
    report: null,
    message: `Belum ada data analisis RT-DETR di Supabase untuk tanggal ${date}. Data akan otomatis masuk saat GitHub Actions Runner selesai berjalan.`,
  }
}

export async function saveSupabasePotZones(potZones) {
  if (!supabase) {
    throw new Error('Supabase belum dikonfigurasi')
  }

  const rows = potZones.map((z) => {
    const v = String(z.variety || 'umum').toLowerCase()
    const preset = VARIETY_PRESETS[v] || VARIETY_PRESETS.umum
    return {
      id: z.id,
      variety: v,
      x_min: Number(z.xMin),
      x_max: Number(z.xMax),
      ripe_ref_index: preset.ripeRefIndex,
      unripe_threshold_index: preset.unripeThresholdIndex,
      updated_at: new Date().toISOString(),
    }
  })

  const { error } = await supabase.from('pot_zones').upsert(rows, { onConflict: 'id' })
  if (error) {
    throw new Error(error.message)
  }
  return { ok: true, potZones }
}

export async function saveSupabaseSessionPotZones({ date, sessionTime, potZones }) {
  if (!supabase) {
    throw new Error('Supabase belum dikonfigurasi')
  }

  const rows = potZones.map((z) => {
    const v = String(z.variety || 'umum').toLowerCase()
    const preset = VARIETY_PRESETS[v] || VARIETY_PRESETS.umum
    return {
      capture_date: date,
      session_time: sessionTime,
      pot_id: z.id,
      variety: v,
      x_min: Number(z.xMin),
      x_max: Number(z.xMax),
      ripe_ref_index: preset.ripeRefIndex,
      unripe_threshold_index: preset.unripeThresholdIndex,
      updated_at: new Date().toISOString(),
    }
  })

  const { error } = await supabase
    .from('session_pot_zones')
    .upsert(rows, { onConflict: 'capture_date,session_time,pot_id' })
  if (error) {
    throw new Error(error.message)
  }
  return { ok: true, date, sessionTime, potZones }
}

export async function deleteSupabaseSessionPotZones({ date, sessionTime }) {
  if (!supabase) {
    throw new Error('Supabase belum dikonfigurasi')
  }

  const { error } = await supabase
    .from('session_pot_zones')
    .delete()
    .eq('capture_date', date)
    .eq('session_time', sessionTime)
  if (error) {
    throw new Error(error.message)
  }
  return { ok: true, date, sessionTime }
}

export async function addSupabaseManualBox({ date, sessionTime, bbox, note = '' }) {
  if (!supabase) {
    throw new Error('Supabase belum dikonfigurasi')
  }

  const { data, error } = await supabase
    .from('manual_boxes')
    .insert({
      capture_date: date,
      session_time: sessionTime,
      bbox_x1: bbox.x1,
      bbox_y1: bbox.y1,
      bbox_x2: bbox.x2,
      bbox_y2: bbox.y2,
      note: note || null,
    })
    .select('id, capture_date, session_time, bbox_x1, bbox_y1, bbox_x2, bbox_y2, note, created_at')
    .single()

  if (error) {
    throw new Error(error.message)
  }

  return {
    id: data.id,
    date: data.capture_date,
    sessionTime: data.session_time,
    bbox: {
      x1: Number(data.bbox_x1),
      y1: Number(data.bbox_y1),
      x2: Number(data.bbox_x2),
      y2: Number(data.bbox_y2),
    },
    note: data.note || '',
    createdAt: data.created_at,
  }
}

export async function deleteSupabaseManualBox(id) {
  if (!supabase) {
    throw new Error('Supabase belum dikonfigurasi')
  }

  const { error } = await supabase.from('manual_boxes').delete().eq('id', id)
  if (error) {
    throw new Error(error.message)
  }
  return { ok: true, deletedId: id }
}

export async function addSupabaseDetectionOverride({ date, sessionTime, bbox, action, note = '' }) {
  if (!supabase) {
    throw new Error('Supabase belum dikonfigurasi')
  }

  const { data, error } = await supabase
    .from('detection_overrides')
    .insert({
      capture_date: date,
      session_time: sessionTime,
      bbox_x1: bbox.x1,
      bbox_y1: bbox.y1,
      bbox_x2: bbox.x2,
      bbox_y2: bbox.y2,
      action,
      note: note || null,
    })
    .select('id, capture_date, session_time, bbox_x1, bbox_y1, bbox_x2, bbox_y2, action, note, created_at')
    .single()

  if (error) {
    throw new Error(error.message)
  }

  return {
    id: data.id,
    date: data.capture_date,
    sessionTime: data.session_time,
    bbox: {
      x1: Number(data.bbox_x1),
      y1: Number(data.bbox_y1),
      x2: Number(data.bbox_x2),
      y2: Number(data.bbox_y2),
    },
    action: data.action,
    note: data.note || '',
    createdAt: data.created_at,
  }
}

export async function deleteSupabaseDetectionOverride(id) {
  if (!supabase) {
    throw new Error('Supabase belum dikonfigurasi')
  }

  const { error } = await supabase.from('detection_overrides').delete().eq('id', id)
  if (error) {
    throw new Error(error.message)
  }
  return { ok: true, deletedId: id }
}

export function subscribeSupabaseAnalysis(onChange) {
  if (!supabase) return () => {}

  const channel = supabase
    .channel('chili-realtime-updates')
    .on(
      'postgres_changes',
      { event: '*', schema: 'public', table: 'daily_reports' },
      () => onChange(),
    )
    .on(
      'postgres_changes',
      { event: '*', schema: 'public', table: 'capture_sessions' },
      () => onChange(),
    )
    .on(
      'postgres_changes',
      { event: '*', schema: 'public', table: 'manual_boxes' },
      () => onChange(),
    )
    .on(
      'postgres_changes',
      { event: '*', schema: 'public', table: 'pot_zones' },
      () => onChange(),
    )
    .on(
      'postgres_changes',
      { event: '*', schema: 'public', table: 'session_pot_zones' },
      () => onChange(),
    )
    .on(
      'postgres_changes',
      { event: '*', schema: 'public', table: 'detection_overrides' },
      () => onChange(),
    )
    .subscribe()

  return () => {
    supabase.removeChannel(channel)
  }
}
