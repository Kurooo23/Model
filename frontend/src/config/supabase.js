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

export async function fetchSupabaseAnalysis({ date, session = 'all' }) {
  if (!supabase) {
    throw new Error('Supabase belum dikonfigurasi')
  }

  const [sessionsRes, reportRes, manualRes] = await Promise.all([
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
  ])

  if (sessionsRes.error) {
    throw new Error(sessionsRes.error.message)
  }
  if (reportRes.error) {
    throw new Error(reportRes.error.message)
  }

  // Aman jika tabel manual_boxes belum dibuat di Supabase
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
      capturedSessions,
      manualBoxes,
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
    capturedSessions,
    manualBoxes,
    report: null,
    message: `Belum ada data analisis RT-DETR di Supabase untuk tanggal ${date}. Data akan otomatis masuk saat GitHub Actions Runner selesai berjalan.`,
  }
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
    .subscribe()

  return () => {
    supabase.removeChannel(channel)
  }
}
