<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import CctvPlayer from '@/components/CctvPlayer.vue'
import NavIcon from '@/components/NavIcon.vue'
import { buildApiUrl, buildWsUrl } from '@/config/api'
import { getWitaDateString } from '@/config/wita'
import { useSystemStatusStore } from '@/stores/systemStatus'

// Alamat WebSocket dapat diatur lewat VITE_PROXY_TARGET (dev) atau VITE_API_BASE_URL / VITE_CCTV_WS_URL
const { wsUrl } = buildWsUrl()

const player = ref(null)
const systemStatus = useSystemStatusStore()

const captureMode = ref('both')
const captureDuration = ref(30)
const durationInitialized = ref(false)
const CAPTURES_PER_PAGE = 5
const captureDate = ref(getWitaDateString())
const captureState = ref(null)
const currentCapturePage = ref(1)
const loadingCaptures = ref(false)
const isCapturing = ref(false)
const captureFeedback = ref(null)

let capturePollTimer = null

const captureModeOptions = [
  { value: 'both', label: 'Foto + Video (WITA)' },
  { value: 'photo', label: 'Foto saja (.jpg)' },
  { value: 'video', label: 'Video saja (.mp4)' },
]

const capturesList = computed(() => {
  const list = captureState.value?.captures ?? []
  return [...list].sort((a, b) => String(b.stamp).localeCompare(String(a.stamp)))
})
const totalCapturePages = computed(() =>
  Math.max(1, Math.ceil(capturesList.value.length / CAPTURES_PER_PAGE)),
)
const paginatedCaptures = computed(() => {
  const start = (currentCapturePage.value - 1) * CAPTURES_PER_PAGE
  return capturesList.value.slice(start, start + CAPTURES_PER_PAGE)
})
const captureRangeLabel = computed(() => {
  const total = capturesList.value.length
  if (total === 0) return ''
  const start = (currentCapturePage.value - 1) * CAPTURES_PER_PAGE + 1
  const end = Math.min(total, start + CAPTURES_PER_PAGE - 1)
  return `Menampilkan ${start}–${end} dari ${total} hasil`
})
const backendBusy = computed(() => Boolean(captureState.value?.busy))

watch(totalCapturePages, (pages) => {
  if (currentCapturePage.value > pages) {
    currentCapturePage.value = pages
  }
})

function handleCaptureDateChange() {
  currentCapturePage.value = 1
  fetchCaptureStatus()
}

function goToCapturePage(page) {
  const target = Math.min(totalCapturePages.value, Math.max(1, page))
  currentCapturePage.value = target
}

const scheduleLabel = computed(() => {
  const times = captureState.value?.scheduleTimesWita
  const dur = captureState.value?.defaultDurationSec ?? 30
  if (Array.isArray(times) && times.length > 0) {
    return `${times.join(', ')} WITA (durasi ${dur} detik)`
  }
  return '08:00, 13:00, dan 17:00 WITA (durasi 30 detik)'
})

const canManualCapture = computed(() => {
  return systemStatus.status === 'connected' && !isCapturing.value && !backendBusy.value
})

function mediaUrl(relPath) {
  return buildApiUrl(`/captures/${relPath}`)
}

async function fetchCaptureStatus() {
  loadingCaptures.value = true
  try {
    const query = new URLSearchParams({ date: captureDate.value })
    const res = await fetch(buildApiUrl(`/capture/status?${query.toString()}`))
    if (!res.ok) return
    const data = await res.json()
    captureState.value = data
    if (!durationInitialized.value && typeof data.defaultDurationSec === 'number') {
      captureDuration.value = data.defaultDurationSec
      durationInitialized.value = true
    }
  } catch {
    // Biarkan status koneksi utama dari systemStatus yang melaporkan jika backend offline
  } finally {
    loadingCaptures.value = false
  }
}

async function triggerManualCapture() {
  if (!canManualCapture.value) return
  isCapturing.value = true
  captureFeedback.value = {
    tone: 'neutral',
    message:
      captureMode.value === 'photo'
        ? 'Mengambil foto dari kamera RTSP (WITA)...'
        : `Merekam media selama ${captureDuration.value} detik (WITA)...`,
    capture: null,
  }

  try {
    const payload = {
      mode: captureMode.value,
      durationSec: captureMode.value === 'photo' ? 0 : Number(captureDuration.value),
    }
    const res = await fetch(buildApiUrl('/capture'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
    const data = await res.json().catch(() => ({}))

    if (!res.ok || !data.ok) {
      captureFeedback.value = {
        tone: res.status === 409 ? 'warn' : 'error',
        message: data.message || 'Gagal mengambil foto/video manual dari kamera.',
        capture: null,
      }
      return
    }

    captureFeedback.value = {
      tone: 'ok',
      message: data.message || 'Capture manual berhasil disimpan.',
      capture: data.capture || null,
    }
    captureDate.value = data.capture?.date || getWitaDateString()
    currentCapturePage.value = 1
    await fetchCaptureStatus()
  } catch {
    captureFeedback.value = {
      tone: 'error',
      message: 'Tidak dapat terhubung ke endpoint /capture di backend.',
      capture: null,
    }
  } finally {
    isCapturing.value = false
  }
}

async function reloadStream() {
  await systemStatus.checkHealth({ showLoading: systemStatus.status !== 'connected' })
  if (systemStatus.status === 'connected') {
    player.value?.restart()
    fetchCaptureStatus()
  }
}

onMounted(() => {
  systemStatus.startPolling()
  fetchCaptureStatus()
  capturePollTimer = window.setInterval(fetchCaptureStatus, 10000)
})

onBeforeUnmount(() => {
  systemStatus.stopPolling()
  if (capturePollTimer !== null) {
    window.clearInterval(capturePollTimer)
    capturePollTimer = null
  }
})
</script>

<template>
  <div class="cctv-page">
    <header class="page-head">
      <div>
        <h1 class="page-head__title">Pemantauan CCTV Langsung</h1>
        <p class="page-head__subtitle">
          Aliran video langsung dari kamera pengamatan cabai yang diteruskan oleh backend FFmpeg,
          lengkap dengan capture manual dan terjadwal (WITA).
        </p>
      </div>
      <div class="page-head__actions">
        <button type="button" class="btn btn--primary" @click="reloadStream">
          <NavIcon name="refresh" :size="17" />
          <span>
            {{ systemStatus.status === 'connected' ? 'Muat ulang stream' : 'Periksa koneksi' }}
          </span>
        </button>
      </div>
    </header>

    <div class="cctv-layout">
      <div class="cctv-main">
        <section class="stream-stage" aria-labelledby="stream-section-title">
          <div class="stream-stage__bar">
            <h2 id="stream-section-title" class="stream-stage__title">Aliran Video Kamera</h2>
            <span v-if="systemStatus.status === 'connected'" class="stream-stage__viewers tabular">
              Penonton aktif: <strong>{{ systemStatus.viewers ?? 0 }}</strong>
            </span>
          </div>

          <CctvPlayer v-if="systemStatus.status === 'connected'" ref="player" :ws-url="wsUrl" />

          <div
            v-else
            class="stream-placeholder"
            :class="{ 'stream-placeholder--error': systemStatus.status === 'error' }"
            role="status"
            aria-live="polite"
          >
            <div class="stream-placeholder__content">
              <span
                class="status-tag"
                :class="
                  systemStatus.status === 'error' ? 'status-tag--error' : 'status-tag--neutral'
                "
              >
                <span class="status-tag__dot" aria-hidden="true"></span>
                <span>{{ systemStatus.statusLabel }}</span>
              </span>
              <p class="stream-placeholder__title">
                {{
                  systemStatus.status === 'error'
                    ? 'Aliran video belum dapat diputar'
                    : 'Memeriksa kesiapan server stream...'
                }}
              </p>
              <p class="stream-placeholder__desc">
                {{
                  systemStatus.status === 'error'
                    ? `${systemStatus.statusDetail} Pastikan server backend aktif dan alamatnya sesuai di konfigurasi .env.`
                    : 'Menghubungi endpoint kesehatan backend sebelum membuka koneksi WebSocket kamera.'
                }}
              </p>
              <button
                type="button"
                class="btn btn--secondary"
                @click="systemStatus.checkHealth({ showLoading: true })"
              >
                <NavIcon name="refresh" :size="16" />
                <span>Coba hubungkan lagi</span>
              </button>
            </div>
          </div>
        </section>

        <section class="captures-panel" aria-labelledby="captures-history-title">
          <div class="captures-panel__head">
            <div>
              <h2 id="captures-history-title" class="captures-panel__title">
                Hasil Capture (WITA)
              </h2>
              <p class="captures-panel__sub">
                Mencakup capture terjadwal maupun manual; seluruh foto masuk ke analisis Python dalam
                waktu WITA (UTC+8).
              </p>
            </div>
            <div class="captures-panel__controls">
              <label for="capture-date-filter" class="sr-only">Tanggal capture WITA</label>
              <input
                id="capture-date-filter"
                v-model="captureDate"
                type="date"
                class="field-input tabular"
                @change="handleCaptureDateChange"
              />
              <button
                type="button"
                class="btn btn--secondary btn--compact"
                :disabled="loadingCaptures"
                @click="fetchCaptureStatus"
              >
                <NavIcon name="refresh" :size="16" />
                <span>Muat ulang</span>
              </button>
            </div>
          </div>

          <div v-if="capturesList.length === 0" class="captures-empty">
            Belum ada file foto atau video yang tersimpan pada tanggal
            <strong class="mono tabular">{{ captureDate }}</strong> (WITA).
          </div>

          <ul v-else class="captures-list">
            <li v-for="item in paginatedCaptures" :key="item.stamp" class="capture-card">
              <div class="capture-card__top">
                <span class="capture-card__time mono tabular">{{ item.captureTimeWita }} WITA</span>
                <span
                  class="status-tag"
                  :class="item.isScheduledSlot ? 'status-tag--ok' : 'status-tag--neutral'"
                >
                  <span class="status-tag__dot" aria-hidden="true"></span>
                  <span>{{ item.isScheduledSlot ? 'Jadwal WITA' : 'Manual' }}</span>
                </span>
              </div>

              <div class="capture-card__media">
                <div v-if="item.photoFile" class="capture-media-block">
                  <a
                    :href="mediaUrl(item.photoFile)"
                    target="_blank"
                    rel="noopener"
                    class="capture-thumb-link"
                  >
                    <img
                      :src="mediaUrl(item.photoFile)"
                      :alt="`Foto cabai ${captureDate} ${item.captureTimeWita} WITA`"
                      class="capture-thumb"
                      loading="lazy"
                    />
                  </a>
                  <a
                    :href="mediaUrl(item.photoFile)"
                    target="_blank"
                    rel="noopener"
                    class="capture-link mono"
                  >
                    Buka foto (.jpg)
                  </a>
                </div>

                <div v-if="item.videoFile" class="capture-media-block">
                  <video
                    controls
                    preload="metadata"
                    class="capture-video"
                    :src="mediaUrl(item.videoFile)"
                  ></video>
                  <a
                    :href="mediaUrl(item.videoFile)"
                    :download="`${captureDate}_${item.stamp}_video.mp4`"
                    class="capture-link mono"
                  >
                    Unduh video (.mp4)
                  </a>
                </div>
              </div>
            </li>
          </ul>

          <nav
            v-if="capturesList.length > 0"
            class="captures-pagination"
            aria-label="Navigasi halaman hasil capture"
          >
            <span class="captures-pagination__info tabular">
              {{ captureRangeLabel }}
            </span>
            <div v-if="totalCapturePages > 1" class="captures-pagination__controls">
              <button
                type="button"
                class="btn btn--secondary btn--compact"
                :disabled="currentCapturePage <= 1"
                @click="goToCapturePage(currentCapturePage - 1)"
              >
                Sebelumnya
              </button>
              <div class="captures-pagination__pages">
                <button
                  v-for="page in totalCapturePages"
                  :key="page"
                  type="button"
                  class="page-btn tabular"
                  :class="{ 'page-btn--active': page === currentCapturePage }"
                  :aria-current="page === currentCapturePage ? 'page' : undefined"
                  @click="goToCapturePage(page)"
                >
                  {{ page }}
                </button>
              </div>
              <button
                type="button"
                class="btn btn--secondary btn--compact"
                :disabled="currentCapturePage >= totalCapturePages"
                @click="goToCapturePage(currentCapturePage + 1)"
              >
                Selanjutnya
              </button>
            </div>
          </nav>
        </section>
      </div>

      <div class="cctv-side">
        <section class="manual-panel" aria-labelledby="manual-capture-title">
          <div class="manual-panel__head">
            <h2 id="manual-capture-title" class="manual-panel__title">Capture Manual (WITA)</h2>
            <span
              class="status-tag"
              :class="
                isCapturing || backendBusy
                  ? 'status-tag--warn'
                  : systemStatus.status === 'connected'
                    ? 'status-tag--ok'
                    : 'status-tag--error'
              "
            >
              <span class="status-tag__dot" aria-hidden="true"></span>
              <span>
                {{
                  isCapturing || backendBusy
                    ? 'Sedang merekam'
                    : systemStatus.status === 'connected'
                      ? 'Siap'
                      : 'Offline'
                }}
              </span>
            </span>
          </div>

          <p class="manual-panel__desc">
            Ambil foto dan/atau video langsung di luar jadwal otomatis. Penamaan file memakai jam
            <strong>WITA (UTC+8)</strong> agar perhitungannya menyatu dengan jadwal harian.
          </p>

          <form class="manual-form" @submit.prevent="triggerManualCapture">
            <div class="manual-field">
              <label for="capture-mode" class="manual-field__label">Jenis Media</label>
              <select
                id="capture-mode"
                v-model="captureMode"
                class="field-input"
                :disabled="isCapturing || backendBusy"
              >
                <option v-for="opt in captureModeOptions" :key="opt.value" :value="opt.value">
                  {{ opt.label }}
                </option>
              </select>
            </div>

            <div class="manual-field">
              <label for="capture-duration" class="manual-field__label">
                Durasi Video (detik)
              </label>
              <input
                id="capture-duration"
                v-model.number="captureDuration"
                type="number"
                min="3"
                max="300"
                step="1"
                class="field-input tabular"
                :disabled="captureMode === 'photo' || isCapturing || backendBusy"
              />
            </div>

            <button type="submit" class="btn btn--primary manual-submit" :disabled="!canManualCapture">
              {{
                isCapturing || backendBusy
                  ? 'Sedang mengambil capture...'
                  : 'Ambil Foto / Video Sekarang'
              }}
            </button>
          </form>

          <div
            v-if="captureFeedback"
            class="capture-feedback"
            :class="`capture-feedback--${captureFeedback.tone}`"
            role="status"
            aria-live="polite"
          >
            <p class="capture-feedback__msg">{{ captureFeedback.message }}</p>
            <div v-if="captureFeedback.capture" class="capture-feedback__links">
              <a
                v-if="captureFeedback.capture.photoFile"
                :href="mediaUrl(captureFeedback.capture.photoFile)"
                target="_blank"
                rel="noopener"
                class="capture-link mono"
              >
                Lihat foto
              </a>
              <a
                v-if="captureFeedback.capture.videoFile"
                :href="mediaUrl(captureFeedback.capture.videoFile)"
                target="_blank"
                rel="noopener"
                class="capture-link mono"
              >
                Putar video
              </a>
            </div>
          </div>
        </section>

        <aside class="diag-panel" aria-labelledby="diag-title">
          <h2 id="diag-title" class="diag-panel__title">Diagnostik Koneksi dan Jadwal</h2>
          <dl class="diag-list">
            <div class="diag-item">
              <dt>Status Backend</dt>
              <dd>{{ systemStatus.statusDetail }}</dd>
            </div>
            <div class="diag-item">
              <dt>Jam Server (WITA)</dt>
              <dd class="mono tabular">
                {{
                  captureState?.witaNow
                    ? `${captureState.witaNow.date} ${captureState.witaNow.timeWithSec} WITA`
                    : '-'
                }}
              </dd>
            </div>
            <div class="diag-item">
              <dt>Format Transmisi</dt>
              <dd>RTSP ke MPEG-TS (mpeg1video, 25 fps) via JSMpeg</dd>
            </div>
            <div class="diag-item">
              <dt>Jadwal Capture Harian</dt>
              <dd class="tabular">{{ scheduleLabel }}</dd>
            </div>
          </dl>
        </aside>
      </div>
    </div>
  </div>
</template>

<style scoped>
.cctv-page {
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
}

.page-head__actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.cctv-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.75fr) minmax(290px, 1fr);
  gap: 20px;
  align-items: start;
}

.cctv-main,
.cctv-side {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.stream-stage,
.captures-panel,
.manual-panel,
.diag-panel {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 20px;
}

.stream-stage {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.stream-stage__bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.stream-stage__title,
.captures-panel__title,
.manual-panel__title,
.diag-panel__title {
  margin: 0;
  font-size: 1.0625rem;
}

.stream-stage__viewers {
  font-size: 0.9375rem;
  color: var(--text-secondary);
}

.stream-placeholder {
  width: 100%;
  aspect-ratio: 16 / 9;
  min-height: 200px;
  padding: 24px;
  border-radius: var(--radius-md);
  border: 1px dashed var(--border-control);
  background: var(--bg-page);
  display: flex;
  align-items: center;
  justify-content: center;
}

.stream-placeholder--error {
  background: var(--color-accent-tint);
  border-color: #e5b3b6;
}

.stream-placeholder__content {
  max-width: 48ch;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 10px;
}

.stream-placeholder__title {
  margin: 2px 0 0;
  font-size: 1.0625rem;
  font-weight: 700;
  color: var(--text-primary);
}

.stream-placeholder__desc {
  margin: 0 0 4px;
  font-size: 0.9375rem;
  color: var(--text-secondary);
}

.manual-panel__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
}

.manual-panel__desc {
  margin: 0 0 14px;
  font-size: 0.9375rem;
  color: var(--text-secondary);
}

.manual-form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.manual-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.manual-field__label {
  font-size: 0.875rem;
  font-weight: 600;
  color: var(--text-primary);
}

.field-input {
  min-height: 44px;
  padding: 8px 12px;
  border: 1px solid var(--border-control);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--text-primary);
}

.field-input:disabled {
  background: var(--bg-subtle);
  color: var(--text-secondary);
}

.manual-submit {
  width: 100%;
  margin-top: 2px;
}

.capture-feedback {
  margin-top: 14px;
  padding: 12px 14px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-page);
}

.capture-feedback--ok {
  background: var(--color-core-tint);
  border-color: #b7d7bf;
}

.capture-feedback--warn {
  background: var(--color-warn-tint);
  border-color: var(--color-warn-border);
}

.capture-feedback--error {
  background: var(--color-accent-tint);
  border-color: #e5b3b6;
}

.capture-feedback__msg {
  margin: 0;
  font-size: 0.9rem;
  color: var(--text-primary);
}

.capture-feedback__links {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 8px;
}

.captures-panel__head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
}

.captures-panel__sub {
  margin: 4px 0 0;
  font-size: 0.9rem;
  color: var(--text-secondary);
}

.captures-panel__controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.captures-empty {
  padding: 18px;
  border-radius: var(--radius-sm);
  border: 1px dashed var(--border-subtle);
  background: var(--bg-page);
  color: var(--text-secondary);
  font-size: 0.9375rem;
}

.captures-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.capture-card {
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-page);
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.capture-card__top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.capture-card__time {
  font-weight: 700;
  font-size: 0.95rem;
  color: var(--text-primary);
}

.capture-card__media {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 12px;
}

.capture-media-block {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.capture-thumb-link {
  display: block;
  border-radius: var(--radius-sm);
  overflow: hidden;
  border: 1px solid var(--border-subtle);
  background: #000000;
}

.capture-thumb,
.capture-video {
  display: block;
  width: 100%;
  aspect-ratio: 16 / 9;
  object-fit: cover;
  border-radius: var(--radius-sm);
  background: #000000;
}

.capture-link {
  font-size: 0.85rem;
  font-weight: 600;
  color: var(--color-core);
  text-decoration: underline;
  text-underline-offset: 2px;
}

.captures-pagination {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--border-subtle);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.captures-pagination__info {
  font-size: 0.875rem;
  color: var(--text-secondary);
}

.captures-pagination__controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.captures-pagination__pages {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
}

.page-btn {
  min-width: 36px;
  height: 36px;
  padding: 0 10px;
  border: 1px solid var(--border-control);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--text-primary);
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
}

.page-btn:hover {
  background: var(--bg-subtle);
}

.page-btn--active {
  background: var(--color-core);
  border-color: var(--color-core);
  color: #ffffff;
}

.page-btn--active:hover {
  background: var(--color-core);
}

.diag-panel__title {
  margin-bottom: 14px;
}

.diag-list {
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.diag-item {
  padding-top: 12px;
  border-top: 1px solid var(--border-subtle);
}

.diag-item:first-child {
  padding-top: 0;
  border-top: none;
}

.diag-item dt {
  font-size: 0.8125rem;
  font-weight: 700;
  color: var(--text-secondary);
  margin-bottom: 3px;
}

.diag-item dd {
  margin: 0;
  font-size: 0.9375rem;
  color: var(--text-primary);
  overflow-wrap: anywhere;
}

@media (max-width: 1140px) {
  .cctv-layout {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 640px) {
  .stream-stage,
  .captures-panel,
  .manual-panel,
  .diag-panel {
    padding: 16px;
  }

  .stream-placeholder {
    aspect-ratio: auto;
    padding: 18px;
  }

  .page-head__actions,
  .captures-panel__controls {
    width: 100%;
  }

  .page-head__actions .btn,
  .stream-placeholder__content .btn {
    width: 100%;
  }
}
</style>
