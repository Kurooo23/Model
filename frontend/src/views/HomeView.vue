<script setup>
import { onBeforeUnmount, onMounted } from 'vue'
import { RouterLink } from 'vue-router'
import { useSystemStatusStore } from '@/stores/systemStatus'
import NavIcon from '@/components/NavIcon.vue'

const systemStatus = useSystemStatusStore()

const captureSchedules = [
  {
    time: '08:00 WITA',
    session: 'Sesi Pagi',
    output: '1 foto (.jpg) dan video 30 detik (.mp4)',
  },
  {
    time: '13:00 WITA',
    session: 'Sesi Siang',
    output: '1 foto (.jpg) dan video 30 detik (.mp4)',
  },
  {
    time: '17:00 WITA',
    session: 'Sesi Sore',
    output: '1 foto (.jpg) dan video 30 detik (.mp4)',
  },
]

const modules = [
  {
    to: '/cctv',
    title: 'Pemantauan CCTV Langsung',
    desc: 'Pantau aliran video kamera secara real-time melalui WebSocket JSMpeg dan periksa koneksi FFmpeg.',
    action: 'Buka Pemantauan',
    status: 'Aktif',
    statusTone: 'ok',
  },
  {
    to: '/analisis',
    title: 'Hasil Analisis Spasio-Temporal',
    desc: 'Tinjau panel distribusi fase kematangan cabai, pelacakan spasio-temporal, dan estimasi laju perubahan kematangan.',
    action: 'Buka Hasil Analisis',
    status: 'Menunggu integrasi model',
    statusTone: 'warn',
  },
  {
    to: '/tentang',
    title: 'Arsitektur dan Jadwal Sistem',
    desc: 'Lihat dokumentasi alur RTSP ke RT-DETR serta konfigurasi penjadwalan capture harian di backend.',
    action: 'Lihat Spesifikasi',
    status: 'Tersedia',
    statusTone: 'neutral',
  },
]

onMounted(() => {
  systemStatus.startPolling()
})

onBeforeUnmount(() => {
  systemStatus.stopPolling()
})
</script>

<template>
  <div class="home">
    <section class="hero" aria-labelledby="research-title">
      <p class="hero__context">Dashboard Tugas Akhir dan Pemantauan Lapangan</p>
      <h1 id="research-title" class="hero__title">
        Pengembangan Sistem Visi Komputer Cerdas Berbasis RT-DETR untuk Analisis Spasio-Temporal
        dan Estimasi Laju Perubahan Kematangan Cabai Rawit
      </h1>
      <p class="hero__desc">
        Pusat kendali untuk memantau siaran CCTV tanaman cabai secara langsung, memeriksa kesiapan
        server perekaman terjadwal, serta meninjau keluaran analisis spasio-temporal dan laju
        perubahan kematangan buah cabai.
      </p>
      <div class="hero__actions">
        <RouterLink to="/cctv" class="btn btn--primary">
          <NavIcon name="cctv" :size="18" />
          <span>Buka Pemantauan CCTV</span>
        </RouterLink>
        <RouterLink to="/analisis" class="btn btn--secondary">
          <NavIcon name="analysis" :size="18" />
          <span>Lihat Hasil Analisis</span>
        </RouterLink>
      </div>
    </section>

    <div class="home-split">
      <section class="panel" aria-labelledby="status-heading">
        <div class="panel__header">
          <h2 id="status-heading" class="panel__title">Status Operasional Sistem</h2>
          <button
            type="button"
            class="btn btn--secondary btn--compact"
            @click="systemStatus.checkHealth({ showLoading: true })"
          >
            <NavIcon name="refresh" :size="16" />
            <span>Periksa ulang</span>
          </button>
        </div>

        <div class="status-banner" role="status" aria-live="polite">
          <span
            class="status-tag"
            :class="{
              'status-tag--ok': systemStatus.status === 'connected',
              'status-tag--error': systemStatus.status === 'error',
              'status-tag--neutral': systemStatus.status === 'loading',
            }"
          >
            <span class="status-tag__dot" aria-hidden="true"></span>
            <span>{{ systemStatus.statusLabel }}</span>
          </span>
          <p class="status-banner__detail">{{ systemStatus.statusDetail }}</p>
          <p v-if="systemStatus.lastCheckedAt" class="status-banner__time tabular">
            Terakhir diperiksa pukul <span class="mono">{{ systemStatus.lastCheckedAt }}</span>
          </p>
        </div>

        <dl class="subsystem-list">
          <div class="subsystem-item">
            <dt>Aliran Video CCTV (WS /stream)</dt>
            <dd>
              <span
                class="status-tag"
                :class="
                  systemStatus.status === 'connected'
                    ? 'status-tag--ok'
                    : systemStatus.status === 'error'
                      ? 'status-tag--error'
                      : 'status-tag--neutral'
                "
              >
                <span class="status-tag__dot" aria-hidden="true"></span>
                <span>
                  {{
                    systemStatus.status === 'connected'
                      ? 'Siap diputar'
                      : systemStatus.status === 'error'
                        ? 'Server offline'
                        : 'Memeriksa'
                  }}
                </span>
              </span>
            </dd>
          </div>
          <div class="subsystem-item">
            <dt>Penjadwal Capture Otomatis</dt>
            <dd>
              <span class="status-tag status-tag--neutral">
                <span class="status-tag__dot" aria-hidden="true"></span>
                <span>3 sesi harian (08:00, 13:00, 17:00 WITA)</span>
              </span>
            </dd>
          </div>
          <div class="subsystem-item">
            <dt>Pipeline Inferensi RT-DETR</dt>
            <dd>
              <span class="status-tag status-tag--warn">
                <span class="status-tag__dot" aria-hidden="true"></span>
                <span>Menunggu integrasi endpoint analisis</span>
              </span>
            </dd>
          </div>
        </dl>
      </section>

      <section class="panel panel--subtle" aria-labelledby="schedule-heading">
        <div class="panel__header">
          <h2 id="schedule-heading" class="panel__title">Jadwal Capture Otomatis (WITA)</h2>
        </div>
        <p class="panel__intro">
          Backend mengambil satu foto dan rekaman video berdurasi 30 detik pada tiga titik waktu
          harian untuk analisis perubahan kematangan.
        </p>
        <ul class="schedule-list">
          <li v-for="item in captureSchedules" :key="item.time" class="schedule-item">
            <span class="schedule-item__time mono tabular">{{ item.time }}</span>
            <div class="schedule-item__body">
              <strong class="schedule-item__session">{{ item.session }}</strong>
              <span class="schedule-item__output">{{ item.output }}</span>
            </div>
          </li>
        </ul>
      </section>
    </div>

    <section class="panel" aria-labelledby="modules-heading">
      <div class="panel__header">
        <h2 id="modules-heading" class="panel__title">Akses Cepat Modul Dashboard</h2>
      </div>
      <div class="module-directory">
        <article v-for="mod in modules" :key="mod.to" class="module-row">
          <div class="module-row__info">
            <div class="module-row__head">
              <h3 class="module-row__title">{{ mod.title }}</h3>
              <span class="status-tag" :class="`status-tag--${mod.statusTone}`">
                <span class="status-tag__dot" aria-hidden="true"></span>
                <span>{{ mod.status }}</span>
              </span>
            </div>
            <p class="module-row__desc">{{ mod.desc }}</p>
          </div>
          <RouterLink :to="mod.to" class="btn btn--secondary module-row__cta">
            {{ mod.action }}
          </RouterLink>
        </article>
      </div>
    </section>
  </div>
</template>

<style scoped>
.home {
  display: flex;
  flex-direction: column;
  gap: 24px;
}

.hero {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-left: 4px solid var(--color-core);
  border-radius: var(--radius-md);
  padding: 28px;
}

.hero__context {
  margin: 0 0 8px;
  font-size: 0.875rem;
  font-weight: 600;
  color: var(--color-core);
}

.hero__title {
  margin: 0 0 12px;
  font-size: clamp(1.1875rem, 2.2vw, 1.8rem);
  line-height: 1.3;
  letter-spacing: -0.015em;
  color: var(--text-primary);
  max-width: 72ch;
}

.hero__desc {
  margin: 0 0 22px;
  color: var(--text-secondary);
  max-width: 68ch;
}

.hero__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}

.home-split {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr);
  gap: 20px;
  align-items: start;
}

.panel {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 22px 24px;
}

.panel--subtle {
  background: var(--bg-sidebar);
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
  margin: 0;
  font-size: 1.125rem;
  font-weight: 700;
  color: var(--text-primary);
}

.panel__intro {
  margin: 0 0 16px;
  font-size: 0.9375rem;
  color: var(--text-secondary);
}

.btn--compact {
  min-height: 44px;
  padding: 8px 14px;
  font-size: 0.875rem;
}

.status-banner {
  padding: 16px;
  border-radius: var(--radius-sm);
  background: var(--bg-page);
  border: 1px solid var(--border-subtle);
  margin-bottom: 16px;
}

.status-banner__detail {
  margin: 10px 0 4px;
  font-size: 0.9375rem;
  color: var(--text-primary);
}

.status-banner__time {
  margin: 0;
  font-size: 0.8125rem;
  color: var(--text-secondary);
}

.subsystem-list {
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.subsystem-item {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-top: 10px;
  border-top: 1px solid var(--border-subtle);
}

.subsystem-item dt {
  font-size: 0.9375rem;
  font-weight: 600;
  color: var(--text-primary);
}

.subsystem-item dd {
  margin: 0;
}

.schedule-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.schedule-item {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding: 12px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
}

.schedule-item__time {
  flex-shrink: 0;
  padding: 4px 9px;
  background: var(--color-core-tint);
  color: var(--color-core);
  border-radius: var(--radius-sm);
  font-size: 0.8125rem;
  font-weight: 700;
}

.schedule-item__body {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.schedule-item__session {
  font-size: 0.9375rem;
  color: var(--text-primary);
}

.schedule-item__output {
  font-size: 0.875rem;
  color: var(--text-secondary);
}

.module-directory {
  display: flex;
  flex-direction: column;
}

.module-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 0;
  border-top: 1px solid var(--border-subtle);
}

.module-row:first-child {
  border-top: none;
  padding-top: 4px;
}

.module-row:last-child {
  padding-bottom: 0;
}

.module-row__info {
  flex: 1 1 260px;
  min-width: 0;
}

.module-row__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 4px;
}

.module-row__title {
  margin: 0;
  font-size: 1rem;
  font-weight: 700;
  color: var(--text-primary);
}

.module-row__desc {
  margin: 0;
  font-size: 0.9375rem;
  color: var(--text-secondary);
}

.module-row__cta {
  flex-shrink: 0;
}

@media (max-width: 1024px) {
  .home-split {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 640px) {
  .hero {
    padding: 18px;
  }

  .panel {
    padding: 16px;
  }

  .schedule-item {
    flex-direction: column;
    gap: 8px;
  }

  .hero__actions .btn,
  .module-row__cta {
    width: 100%;
  }
}
</style>

