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

  const [sessionsRes, reportRes] = await Promise.all([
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
  ])

  if (sessionsRes.error) {
    throw new Error(sessionsRes.error.message)
  }
  if (reportRes.error) {
    throw new Error(reportRes.error.message)
  }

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
      capturedSessions,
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
    capturedSessions,
    report: null,
    message: `Belum ada data analisis RT-DETR di Supabase untuk tanggal ${date}. Data akan otomatis masuk saat GitHub Actions Runner selesai berjalan.`,
  }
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
    .subscribe()

  return () => {
    supabase.removeChannel(channel)
  }
}
