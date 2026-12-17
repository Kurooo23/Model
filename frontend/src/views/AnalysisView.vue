<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { buildApiUrl } from '@/config/api'
import {
  fetchSupabaseAnalysis,
  isSupabaseEnabled,
  subscribeSupabaseAnalysis,
} from '@/config/supabase'
import { getWitaDateString } from '@/config/wita'
import { useSystemStatusStore } from '@/stores/systemStatus'
import NavIcon from '@/components/NavIcon.vue'

const systemStatus = useSystemStatusStore()

const todayIso = getWitaDateString()
const selectedDate = ref(todayIso)
const selectedSession = ref('all')
const activeTab = ref('maturity')

// 'loading' | 'ready' | 'pending_run' | 'model_missing' | 'analyzer_not_built' | 'empty' | 'error'
const analysisState = ref('loading')
const stateMessage = ref('Memeriksa ketersediaan data analisis RT-DETR dari backend...')
const isRunningAnalyzer = ref(false)
const analysisPayload = ref(null)

const scheduledSessionOptions = [
  { value: '08:00', label: 'Sesi Pagi (08:00 WITA)' },
  { value: '13:00', label: 'Sesi Siang (13:00 WITA)' },
  { value: '17:00', label: 'Sesi Sore (17:00 WITA)' },
]

const tabs = [
  { id: 'maturity', label: 'Distribusi Kematangan' },
  { id: 'spatiotemporal', label: 'Analisis Spasio-Temporal' },
  { id: 'rate', label: 'Estimasi Laju Perubahan' },
]

const report = computed(() => analysisPayload.value?.report ?? null)
const capturedSessions = computed(() => analysisPayload.value?.capturedSessions ?? [])

// Mode tampilan gambar: 'segmented' (overlay kontur GrabCut) atau 'original' (foto asli)
const imageViewMode = ref('segmented')
const hoveredTrack = ref(null)

const activeVisualSession = computed(() => {
  const sessions = report.value?.sessions ?? []
  if (!sessions.length) return null
  const matchingDate = sessions.filter((s) => s.date === selectedDate.value)
  const pool = matchingDate.length ? matchingDate : sessions
  return pool[pool.length - 1]
})

function resolveImageSrc(rawPath) {
  if (!rawPath) return ''
  if (/^https?:\/\//i.test(rawPath)) return rawPath
  return buildApiUrl(`/captures/${String(rawPath).replace(/^\/+/, '')}`)
}

const activeVisualUrl = computed(() => {
  const sess = activeVisualSession.value
  if (!sess) return ''
  if (imageViewMode.value === 'segmented' && sess.segmentedImageUrl) {
    return resolveImageSrc(sess.segmentedImageUrl)
  }
  return resolveImageSrc(sess.imagePath)
})

const hasSegmentedOverlay = computed(() => Boolean(activeVisualSession.value?.segmentedImageUrl))

const overlayBoxes = computed(() => {
  const sess = activeVisualSession.value
  const tracks = report.value?.tracks ?? []
  if (!sess || !tracks.length) return []

  const items = []
  for (const track of tracks) {
    const obs = (track.observations || []).find(
      (o) => o.date === sess.date && o.sessionTime === sess.sessionTime,
    )
    if (!obs?.bbox) continue
    items.push({
      trackId: track.trackId,
      stage: obs.stage || track.currentStage,
      maturityIndex: obs.maturityIndex ?? track.currentMaturityIndex,
      isAnomaly: Boolean(obs.isAnomaly || track.isAnomaly),
      ratePerDay: track.ratePerDay,
      estimatedDaysToRipe: track.estimatedDaysToRipe,
      bbox: obs.bbox,
    })
  }
  return items
})

function stageStrokeColor(stage, isAnomaly) {
  if (isAnomaly || stage === 'Anomali') return '#c026d3'
  if (stage === 'Matang') return '#dc2626'
  if (stage === 'Setengah Matang') return '#d97706'
  return '#16a34a'
}

const sessionOptions = computed(() => {
  const scheduledTimes = new Set(scheduledSessionOptions.map((o) => o.value))
  const manualTimes = []
  for (const item of capturedSessions.value) {
    if (item.sessionTime && !scheduledTimes.has(item.sessionTime) && !manualTimes.includes(item.sessionTime)) {
      manualTimes.push(item.sessionTime)
    }
  }

  return [
    { value: 'all', label: 'Semua sesi (terjadwal & manual WITA)' },
    ...scheduledSessionOptions,
    ...manualTimes.map((time) => ({
      value: time,
      label: `Sesi Manual (${time} WITA)`,
    })),
  ]
})

const selectedSessionLabel = computed(() => {
  return sessionOptions.value.find((s) => s.value === selectedSession.value)?.label ?? ''
})

const statusTagLabel = computed(() => {
  switch (analysisState.value) {
    case 'loading':
      return 'Memeriksa data'
    case 'ready':
      return 'Hasil tersedia'
    case 'pending_run':
      return 'Siap dianalisis'
    case 'model_missing':
      return 'Menunggu model .onnx'
    case 'analyzer_not_ready':
    case 'analyzer_not_built':
      return 'Worker Python belum siap'
    case 'error':
      return 'Gagal terhubung'
    default:
      return 'Belum ada data'
  }
})

const statusTagTone = computed(() => {
  if (analysisState.value === 'ready') return 'ok'
  if (analysisState.value === 'error') return 'error'
  if (analysisState.value === 'loading') return 'neutral'
  return 'warn'
})

const canTriggerRun = computed(() => {
  if (isSupabaseEnabled) return false
  const workerReady =
    analysisPayload.value?.analyzerReady ?? analysisPayload.value?.analyzerBinaryReady
  return Boolean(
    workerReady && analysisPayload.value?.modelExists && capturedSessions.value.length > 0,
  )
})

const schemaColumns = computed(() => {
  if (activeTab.value === 'spatiotemporal') {
    return [
      { key: 'trackId', label: 'ID Objek Cabai (Tracking)' },
      { key: 'gridZone', label: 'Posisi Spasial' },
      { key: 'lastSeen', label: 'Pengamatan Terakhir (WITA)' },
      { key: 'currentStage', label: 'Fase Terkini' },
    ]
  }
  if (activeTab.value === 'rate') {
    return [
      { key: 'trackId', label: 'ID Objek Cabai' },
      { key: 'initialStage', label: 'Fase Awal' },
      { key: 'currentStage', label: 'Fase Terbaru' },
      { key: 'ratePerDay', label: 'Laju Perubahan (indeks/hari)' },
      { key: 'estimatedDaysToRipe', label: 'Estimasi Panen (hari)' },
    ]
  }
  return [
    { key: 'stageClass', label: 'Fase Kematangan (Color Index)' },
    { key: 'objectCount', label: 'Jumlah Objek Terdeteksi' },
    { key: 'avgConfidence', label: 'Rata-rata Skor Kepercayaan' },
  ]
})

const summaryCards = computed(() => {
  if (report.value) {
    const r = report.value
    if (activeTab.value === 'spatiotemporal') {
      return [
        {
          name: 'Total Objek Terlacak',
          value: String(r.totalTracks ?? 0),
          note: `Sesi diproses: ${r.totalSessionsProcessed ?? 0} sesi pengamatan.`,
        },
        {
          name: 'Tanggal Target Analisis',
          value: r.targetDate || selectedDate.value,
          note: `Filter sesi aktif: ${selectedSessionLabel.value}.`,
        },
      ]
    }
    if (activeTab.value === 'rate') {
      return [
        {
          name: 'Rata-rata Laju Perubahan Kematangan',
          value:
            typeof r.averageRatePerDay === 'number'
              ? `${r.averageRatePerDay.toFixed(2)} indeks / hari`
              : 'Belum cukup pengamatan (>= 2 sesi)',
          note: 'Dihitung dari laju perubahan Indeks Kematangan Kromatik Im (Color Index CIE L*a*b*, Mao dkk., 2025) menuju ambang panen optimum Im ≥ 40.',
        },
        {
          name: 'Total Track Dievaluasi',
          value: String(r.totalTracks ?? 0),
          note: 'Setiap track mencocokkan buah cabai antar sesi berdasarkan IoU & jarak centroid (buah anomali dikecualikan dari prediksi).',
        },
      ]
    }
    return [
      {
        name: 'Total Cabai Terdeteksi (RT-DETR)',
        value: String(r.totalDetectionsOnTargetDate ?? 0),
        note: `Tanggal ${r.targetDate || selectedDate.value}, ${selectedSessionLabel.value}.`,
      },
      {
        name: 'Sesi Capture Tersedia',
        value: `${capturedSessions.value.length} sesi`,
        note: isSupabaseEnabled
          ? 'Tersimpan di Supabase (tabel capture_sessions & Storage bucket captures).'
          : 'Foto & rekaman dari folder backend/captures/.',
      },
    ]
  }

  return [
    {
      name: 'Capture Ditemukan pada Tanggal Ini',
      value: `${capturedSessions.value.length} sesi`,
      note:
        capturedSessions.value.length > 0
          ? `Sesi tercatat: ${capturedSessions.value.map((s) => `${s.sessionTime} WITA`).join(', ')}.`
          : isSupabaseEnabled
            ? `Belum ada sesi capture tersimpan di Supabase untuk tanggal ${selectedDate.value}.`
            : `Belum ada file *_foto.jpg di backend/captures/${selectedDate.value}.`,
    },
    {
      name: 'Kesiapan Worker Python & Model RT-DETR',
      value: isSupabaseEnabled
        ? 'GitHub Actions Runner · Supabase Realtime'
        : analysisPayload.value
          ? `${
              (analysisPayload.value.analyzerReady ?? analysisPayload.value.analyzerBinaryReady)
                ? 'Worker Python siap'
                : 'Worker belum siap'
            } · ${analysisPayload.value.modelExists ? 'Model .onnx tersedia' : 'Menunggu .onnx'}`
          : '[MENUNGGU RESPON BACKEND]',
      note: isSupabaseEnabled
        ? 'Inferensi terjadwal oleh GitHub Actions Runner (08:00, 13:00, 17:00 WITA) ke Supabase.'
        : 'Inferensi dijalankan oleh worker Python (ONNX Runtime + Pillow + NumPy).',
    },
  ]
})

async function fetchAnalysisData() {
  analysisState.value = 'loading'
  stateMessage.value = isSupabaseEnabled
    ? 'Memuat data analisis RT-DETR dari Supabase...'
    : 'Memeriksa ketersediaan data analisis RT-DETR dari backend...'

  if (isSupabaseEnabled) {
    try {
      await systemStatus.checkHealth()
      const payload = await fetchSupabaseAnalysis({
        date: selectedDate.value,
        session: selectedSession.value,
      })
      analysisPayload.value = payload
      analysisState.value = payload.status || 'empty'
      stateMessage.value = payload.message || 'Data Supabase berhasil dimuat.'
    } catch (err) {
      analysisPayload.value = null
      analysisState.value = 'error'
      stateMessage.value =
        err instanceof Error
          ? `Gagal memuat data dari Supabase: ${err.message}`
          : 'Terjadi gangguan saat memuat data dari Supabase.'
    }
    return
  }

  await systemStatus.checkHealth()

  if (systemStatus.status === 'error') {
    analysisPayload.value = null
    analysisState.value = 'error'
    stateMessage.value =
      'Backend tidak dapat dihubungi. Pastikan server backend aktif dan target alamatnya sudah benar sebelum memuat data analisis.'
    return
  }

  try {
    const query = new URLSearchParams({
      date: selectedDate.value,
      session: selectedSession.value,
    })
    const response = await fetch(buildApiUrl(`/analysis?${query.toString()}`))
    const contentType = response.headers.get('content-type') || ''

    if (!response.ok || !contentType.includes('application/json')) {
      analysisPayload.value = null
      analysisState.value = 'empty'
      stateMessage.value = 'Endpoint /analysis belum merespons JSON dari backend.'
      return
    }

    const payload = await response.json()
    analysisPayload.value = payload
    analysisState.value = payload.status || 'empty'
    stateMessage.value = payload.message || 'Status analisis diperbarui.'
  } catch {
    analysisPayload.value = null
    analysisState.value = 'error'
    stateMessage.value =
      'Terjadi gangguan saat memeriksa endpoint analisis. Periksa koneksi jaringan ke server.'
  }
}

async function handleDateChange() {
  selectedSession.value = 'all'
  await fetchAnalysisData()
}

async function triggerPythonAnalysis() {
  if (!canTriggerRun.value || isRunningAnalyzer.value) return
  isRunningAnalyzer.value = true
  stateMessage.value = 'Menjalankan worker Python (ONNX Runtime) pada seluruh sesi...'

  try {
    const query = new URLSearchParams({ date: selectedDate.value })
    const response = await fetch(buildApiUrl(`/analysis/run?${query.toString()}`), {
      method: 'POST',
    })
    const payload = await response.json()
    if (!response.ok || !payload.ok) {
      analysisState.value = payload.status || 'error'
      stateMessage.value = payload.message || 'Gagal menjalankan analisis Python.'
      return
    }
    await fetchAnalysisData()
  } catch {
    analysisState.value = 'error'
    stateMessage.value = 'Gagal memanggil endpoint /analysis/run pada backend.'
  } finally {
    isRunningAnalyzer.value = false
  }
}

function handleTabKeydown(event, index) {
  let nextIndex = null
  if (event.key === 'ArrowRight') nextIndex = (index + 1) % tabs.length
  if (event.key === 'ArrowLeft') nextIndex = (index - 1 + tabs.length) % tabs.length
  if (event.key === 'Home') nextIndex = 0
  if (event.key === 'End') nextIndex = tabs.length - 1

  if (nextIndex !== null) {
    event.preventDefault()
    activeTab.value = tabs[nextIndex].id
    const tabButton = document.getElementById(`tab-${tabs[nextIndex].id}`)
    tabButton?.focus()
  }
}

let unsubscribeRealtime = null

onMounted(() => {
  systemStatus.startPolling()
  fetchAnalysisData()
  if (isSupabaseEnabled) {
    unsubscribeRealtime = subscribeSupabaseAnalysis(() => {
      fetchAnalysisData()
    })
  }
})

onBeforeUnmount(() => {
  systemStatus.stopPolling()
  if (unsubscribeRealtime) {
    unsubscribeRealtime()
    unsubscribeRealtime = null
  }
})
</script>

<template>
  <div class="analysis-page">
    <header class="page-head">
      <div>
        <h1 class="page-head__title">
          Hasil Analisis Spasio-Temporal dan Laju Perubahan Kematangan
        </h1>
        <p class="page-head__subtitle">
          Keluaran deteksi RT-DETR, pelacakan spasio-temporal antar sesi, dan estimasi laju
          perubahan kematangan buah cabai dari worker Python.
        </p>
      </div>
      <button type="button" class="btn btn--secondary" @click="fetchAnalysisData">
        <NavIcon name="refresh" :size="17" />
        <span>Muat ulang data</span>
      </button>
    </header>

    <section class="panel filter-panel" aria-labelledby="filter-heading">
      <h2 id="filter-heading" class="panel__title">Filter Sesi dan Modul Analisis</h2>
      <form class="filter-form" @submit.prevent="fetchAnalysisData">
        <div class="field">
          <label for="analysis-date" class="field__label">Tanggal Pengamatan</label>
          <input
            id="analysis-date"
            v-model="selectedDate"
            type="date"
            class="field__control tabular"
            @change="handleDateChange"
          />
        </div>

        <div class="field">
          <label for="analysis-session" class="field__label">Sesi Capture (WITA)</label>
          <select
            id="analysis-session"
            v-model="selectedSession"
            class="field__control"
            @change="fetchAnalysisData"
          >
            <option v-for="opt in sessionOptions" :key="opt.value" :value="opt.value">
              {{ opt.label }}
            </option>
          </select>
        </div>

        <div class="field field--action">
          <button type="submit" class="btn btn--primary">Terapkan filter</button>
        </div>
      </form>

      <div class="tablist" role="tablist" aria-label="Kategori hasil analisis">
        <button
          v-for="(tab, idx) in tabs"
          :id="`tab-${tab.id}`"
          :key="tab.id"
          type="button"
          role="tab"
          class="tab-btn"
          :class="{ 'tab-btn--active': activeTab === tab.id }"
          :aria-selected="activeTab === tab.id"
          :aria-controls="`panel-${tab.id}`"
          :tabindex="activeTab === tab.id ? 0 : -1"
          @click="activeTab = tab.id"
          @keydown="handleTabKeydown($event, idx)"
        >
          {{ tab.label }}
        </button>
      </div>
    </section>

    <section
      :id="`panel-${activeTab}`"
      class="panel"
      role="tabpanel"
      :aria-labelledby="`tab-${activeTab}`"
    >
      <div class="panel__header">
        <h2 class="panel__title">Ringkasan Hasil Analisis</h2>
        <span class="status-tag" :class="`status-tag--${statusTagTone}`">
          <span class="status-tag__dot" aria-hidden="true"></span>
          <span>{{ statusTagLabel }}</span>
        </span>
      </div>

      <div
        class="state-box"
        :class="`state-box--${analysisState}`"
        role="status"
        aria-live="polite"
      >
        <p class="state-box__title">{{ statusTagLabel }}</p>
        <p class="state-box__message">{{ stateMessage }}</p>
        <div class="state-box__actions">
          <button
            v-if="canTriggerRun"
            type="button"
            class="btn btn--primary"
            :disabled="isRunningAnalyzer"
            @click="triggerPythonAnalysis"
          >
            {{
              isRunningAnalyzer ? 'Sedang menganalisis...' : 'Jalankan Analisis RT-DETR (Python)'
            }}
          </button>
          <button type="button" class="btn btn--secondary" @click="fetchAnalysisData">
            Periksa ulang endpoint
          </button>
          <RouterLink to="/cctv" class="btn btn--secondary">
            Lihat aliran CCTV saat ini
          </RouterLink>
        </div>
      </div>

      <div v-if="activeVisualUrl" class="visual-section">
        <div class="visual-section__head">
          <div>
            <h3 class="schema-section__title">
              Visualisasi Segmentasi GrabCut &amp; Overlay Interaktif
            </h3>
            <p class="visual-section__caption">
              Sesi {{ activeVisualSession?.date }} pukul {{ activeVisualSession?.sessionTime }} WITA
              · Arahkan kursor ke kotak buah cabai untuk melihat ID, indeks kematangan (Iₘ), dan
              estimasi panen.
            </p>
          </div>
          <div class="visual-toggle" role="group" aria-label="Mode tampilan citra">
            <button
              type="button"
              class="toggle-pill"
              :class="{ 'toggle-pill--active': imageViewMode === 'segmented' && hasSegmentedOverlay }"
              :disabled="!hasSegmentedOverlay"
              @click="imageViewMode = 'segmented'"
            >
              Kontur GrabCut
            </button>
            <button
              type="button"
              class="toggle-pill"
              :class="{ 'toggle-pill--active': imageViewMode === 'original' || !hasSegmentedOverlay }"
              @click="imageViewMode = 'original'"
            >
              Foto Asli
            </button>
          </div>
        </div>

        <div class="visual-stage" @mouseleave="hoveredTrack = null">
          <img
            :src="activeVisualUrl"
            :alt="`Visualisasi deteksi dan segmentasi GrabCut sesi ${activeVisualSession?.date} ${activeVisualSession?.sessionTime}`"
            class="visual-stage__img"
          />
          <svg
            v-if="overlayBoxes.length"
            class="visual-stage__svg"
            viewBox="0 0 1000 1000"
            preserveAspectRatio="none"
            aria-label="Lapisan kotak deteksi buah cabai interaktif"
          >
            <rect
              v-for="item in overlayBoxes"
              :key="item.trackId"
              :x="item.bbox.x1 * 1000"
              :y="item.bbox.y1 * 1000"
              :width="Math.max(4, (item.bbox.x2 - item.bbox.x1) * 1000)"
              :height="Math.max(4, (item.bbox.y2 - item.bbox.y1) * 1000)"
              :stroke="stageStrokeColor(item.stage, item.isAnomaly)"
              stroke-width="3"
              fill="transparent"
              class="visual-stage__box"
              tabindex="0"
              @mouseenter="hoveredTrack = item"
              @focus="hoveredTrack = item"
            />
          </svg>

          <div v-if="hoveredTrack" class="visual-tooltip" role="status">
            <p class="visual-tooltip__id mono">{{ hoveredTrack.trackId }}</p>
            <p class="visual-tooltip__row">
              <span>Fase:</span> <strong>{{ hoveredTrack.stage }}</strong>
            </p>
            <p class="visual-tooltip__row tabular">
              <span>Indeks Kematangan (Iₘ):</span>
              <strong>{{ Number(hoveredTrack.maturityIndex ?? 0).toFixed(2) }}</strong>
            </p>
            <p v-if="!hoveredTrack.isAnomaly" class="visual-tooltip__row tabular">
              <span>Estimasi Panen (Iₘ ≥ 40):</span>
              <strong>
                {{
                  typeof hoveredTrack.estimatedDaysToRipe === 'number'
                    ? hoveredTrack.estimatedDaysToRipe === 0
                      ? 'Siap Panen'
                      : `${hoveredTrack.estimatedDaysToRipe.toFixed(1)} hari`
                    : 'Butuh ≥ 2 sesi'
                }}
              </strong>
            </p>
            <p v-else class="visual-tooltip__row">
              <span>Status:</span> <strong>Anomali (dikecualikan dari estimasi)</strong>
            </p>
          </div>
        </div>
      </div>

      <div class="schema-section">
        <h3 class="schema-section__title">
          {{ report ? 'Ringkasan Parameter Terukur' : 'Status Kesiapan Data & Parameter' }}
        </h3>
        <div class="schema-cards">
          <div v-for="item in summaryCards" :key="item.name" class="schema-card">
            <p class="schema-card__label">{{ item.name }}</p>
            <p class="schema-card__value mono tabular">{{ item.value }}</p>
            <p class="schema-card__note">{{ item.note }}</p>
          </div>
        </div>

        <div class="table-wrap">
          <table class="data-table">
            <caption class="sr-only">
              Data hasil analisis untuk modul yang dipilih
            </caption>
            <thead>
              <tr>
                <th v-for="col in schemaColumns" :key="col.key" scope="col">
                  {{ col.label }}
                </th>
              </tr>
            </thead>
            <tbody v-if="report && activeTab === 'maturity' && report.classSummary?.length">
              <tr v-for="row in report.classSummary" :key="row.classId">
                <td data-label="Kelas Kematangan">{{ row.stageClass }}</td>
                <td data-label="Jumlah Objek" class="tabular">{{ row.objectCount }}</td>
                <td data-label="Rata-rata Skor" class="tabular">
                  {{ row.objectCount > 0 ? row.avgConfidence.toFixed(3) : '-' }}
                </td>
              </tr>
            </tbody>
            <tbody v-else-if="report && activeTab === 'spatiotemporal' && report.tracks?.length">
              <tr v-for="track in report.tracks" :key="track.trackId">
                <td data-label="ID Objek" class="mono">{{ track.trackId }}</td>
                <td data-label="Posisi Spasial">{{ track.gridZone }}</td>
                <td data-label="Pengamatan Terakhir" class="tabular">{{ track.lastSeen }}</td>
                <td data-label="Fase Terkini">{{ track.currentStage }}</td>
              </tr>
            </tbody>
            <tbody v-else-if="report && activeTab === 'rate' && report.tracks?.length">
              <tr v-for="track in report.tracks" :key="track.trackId">
                <td data-label="ID Objek" class="mono">{{ track.trackId }}</td>
                <td data-label="Fase Awal">{{ track.initialStage }}</td>
                <td data-label="Fase Terbaru">{{ track.currentStage }}</td>
                <td data-label="Laju Perubahan" class="tabular">
                  {{
                    track.isAnomaly
                      ? 'Anomali (dikecualikan)'
                      : typeof track.ratePerDay === 'number'
                        ? `${track.ratePerDay.toFixed(2)} indeks / hari`
                        : 'Butuh >= 2 sesi'
                  }}
                </td>
                <td data-label="Estimasi Panen" class="tabular">
                  {{
                    typeof track.estimatedDaysToRipe === 'number'
                      ? `${track.estimatedDaysToRipe.toFixed(2)} hari`
                      : '-'
                  }}
                </td>
              </tr>
            </tbody>
            <tbody v-else>
              <tr>
                <td :colspan="schemaColumns.length" class="data-table__empty">
                  Belum ada baris hasil inferensi untuk tanggal {{ selectedDate }} ({{
                    selectedSessionLabel
                  }}).
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.analysis-page {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.page-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.page-head__title {
  margin: 0 0 6px;
  font-size: clamp(1.3rem, 2vw, 1.65rem);
  line-height: 1.25;
}

.page-head__subtitle {
  margin: 0;
  color: var(--text-secondary);
  max-width: 68ch;
}

.panel {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 22px 24px;
}

.panel__header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
}

.panel__title {
  margin: 0 0 14px;
  font-size: 1.125rem;
}

.panel__header .panel__title {
  margin-bottom: 0;
}

.filter-form {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(210px, 100%), 1fr));
  gap: 14px;
  align-items: end;
  margin-bottom: 18px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.field__label {
  font-size: 0.875rem;
  font-weight: 600;
  color: var(--text-primary);
}

.field__control {
  min-height: 44px;
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-control);
  background: var(--bg-surface);
  color: var(--text-primary);
}

.field--action {
  align-items: flex-start;
}

.tablist {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding-top: 14px;
  border-top: 1px solid var(--border-subtle);
}

.tab-btn {
  min-height: 44px;
  padding: 8px 16px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-page);
  color: var(--text-primary);
  font-weight: 600;
  font-size: 0.9375rem;
  transition:
    background-color 0.15s ease,
    border-color 0.15s ease,
    color 0.15s ease;
}

.tab-btn:hover {
  background: var(--bg-subtle);
}

.tab-btn--active {
  background: var(--color-core);
  color: #ffffff;
  border-color: var(--color-core);
}

.tab-btn--active:hover {
  background: var(--color-core-hover);
}

.state-box {
  padding: 18px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-page);
  margin-bottom: 22px;
}

.state-box--ready {
  background: var(--color-core-tint);
  border-color: #b7d7bf;
}

.state-box--empty,
.state-box--pending_run,
.state-box--model_missing,
.state-box--analyzer_not_ready,
.state-box--analyzer_not_built {
  background: var(--color-warn-tint);
  border-color: var(--color-warn-border);
}

.state-box--error {
  background: var(--color-accent-tint);
  border-color: #e5b3b6;
}

.state-box__title {
  margin: 0 0 6px;
  font-weight: 700;
  color: var(--text-primary);
}

.state-box__message {
  margin: 0 0 14px;
  color: var(--text-primary);
  max-width: 72ch;
}

.state-box__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.visual-section {
  margin-bottom: 22px;
}

.visual-section__head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}

.visual-section__caption {
  margin: 2px 0 0;
  font-size: 0.875rem;
  color: var(--text-secondary);
}

.visual-toggle {
  display: inline-flex;
  gap: 6px;
}

.toggle-pill {
  min-height: 36px;
  padding: 6px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-page);
  color: var(--text-primary);
  font-size: 0.875rem;
  font-weight: 600;
}

.toggle-pill--active {
  background: var(--color-core);
  border-color: var(--color-core);
  color: #ffffff;
}

.toggle-pill:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.visual-stage {
  position: relative;
  width: 100%;
  border-radius: var(--radius-sm);
  overflow: hidden;
  border: 1px solid var(--border-subtle);
  background: #111827;
}

.visual-stage__img {
  display: block;
  width: 100%;
  height: auto;
}

.visual-stage__svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}

.visual-stage__box {
  pointer-events: all;
  cursor: pointer;
}

.visual-stage__box:hover,
.visual-stage__box:focus {
  fill: rgba(255, 255, 255, 0.16);
  outline: none;
}

.visual-tooltip {
  position: absolute;
  left: 14px;
  bottom: 14px;
  background: rgba(17, 24, 39, 0.92);
  color: #f9fafb;
  padding: 10px 14px;
  border-radius: var(--radius-sm);
  font-size: 0.875rem;
  min-width: 220px;
  box-shadow: 0 6px 18px rgba(0, 0, 0, 0.28);
}

.visual-tooltip__id {
  margin: 0 0 4px;
  font-weight: 700;
  color: #86efac;
}

.visual-tooltip__row {
  margin: 2px 0;
  display: flex;
  justify-content: space-between;
  gap: 12px;
}

.schema-section__title {
  margin: 0 0 12px;
  font-size: 1rem;
  color: var(--text-primary);
}

.schema-cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr));
  gap: 14px;
  margin-bottom: 18px;
}

.schema-card {
  padding: 16px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-sidebar);
}

.schema-card__label {
  margin: 0 0 6px;
  font-size: 0.875rem;
  font-weight: 700;
  color: var(--text-primary);
}

.schema-card__value {
  margin: 0 0 6px;
  font-size: 0.9375rem;
  font-weight: 700;
  color: var(--color-core);
}

.schema-card__note {
  margin: 0;
  font-size: 0.875rem;
  color: var(--text-secondary);
}

.table-wrap {
  width: 100%;
  overflow-x: auto;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
}

.data-table {
  width: 100%;
  border-collapse: collapse;
  min-width: 560px;
  text-align: left;
}

.data-table th,
.data-table td {
  padding: 12px 14px;
  border-bottom: 1px solid var(--border-subtle);
  font-size: 0.9375rem;
}

.data-table th {
  background: var(--bg-subtle);
  color: var(--text-primary);
  font-weight: 700;
}

.data-table__empty {
  color: var(--text-secondary);
  background: var(--bg-surface);
  border-bottom: none;
}

@media (max-width: 640px) {
  .panel {
    padding: 16px;
  }

  .data-table {
    min-width: 0;
  }

  .data-table thead {
    display: none;
  }

  .data-table tr {
    display: block;
    border-bottom: 1px solid var(--border-subtle);
    padding: 8px 0;
  }

  .data-table td {
    display: flex;
    justify-content: space-between;
    gap: 12px;
    border-bottom: none;
    padding: 6px 12px;
  }

  .data-table td::before {
    content: attr(data-label);
    font-weight: 700;
    color: var(--text-secondary);
  }

  .data-table__empty {
    display: block;
    width: 100%;
  }

  .data-table__empty::before {
    content: none;
  }

  .field--action .btn,
  .state-box__actions .btn,
  .tab-btn {
    width: 100%;
    text-align: center;
  }
}
</style>
