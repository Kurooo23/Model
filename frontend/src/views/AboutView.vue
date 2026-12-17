<script setup>
const pipelineSteps = [
  {
    step: 'Tahap 1',
    name: 'Akuisisi Aliran Video RTSP',
    detail:
      'Kamera CCTV mengirimkan aliran RTSP yang diterjemahkan oleh FFmpeg di backend Node.js menjadi MPEG-TS (mpeg1video) melalui WebSocket /stream.',
    status: 'Aktif di backend',
    tone: 'ok',
  },
  {
    step: 'Tahap 2',
    name: 'Pencuplikan Citra Terjadwal (4 MP · 2560×1440)',
    detail:
      'Penjadwalan berjalan 3 kali sehari (08:00, 13:00, dan 17:00 WITA) dengan cuplikan 30 detik/sesi untuk memilih 1 bingkai terbaik (variansi Laplacian tertinggi) pada resolusi asli kamera 4 MP (2560×1440).',
    status: 'Aktif di backend & GitHub Actions',
    tone: 'ok',
  },
  {
    step: 'Tahap 3',
    name: 'Deteksi RT-DETR (1 Kelas) & Segmentasi GrabCut',
    detail:
      'Worker chili-analyzer (ONNX Runtime CPU, 640×640 + masking ROI) melokalisasi seluruh buah cabai rawit, lalu menerapkan auto white balance, segmentasi GrabCut (K=5) + morfologi, dan filter anomali L*.',
    status: 'Kerangka siap, menunggu .onnx',
    tone: 'warn',
  },
  {
    step: 'Tahap 4',
    name: 'Analisis Spasio-Temporal & Color Index CIE L*a*b*',
    detail:
      'Objek cabai dilacak antar-sesi, dihitung Indeks Kematangan Kromatik Im = (1000·a*)/(L*·b*) dengan fase Mentah (<0), Setengah Matang (0–<40), dan Matang (≥40), serta estimasi sisa hari panen (Itarget = 40).',
    status: 'Terintegrasi di backend & frontend',
    tone: 'ok',
  },
]
</script>

<template>
  <div class="about-page">
    <header class="page-head">
      <h1 class="page-head__title">Tentang Sistem dan Arsitektur Penelitian</h1>
      <p class="page-head__subtitle">
        Dokumentasi ringkas ruang lingkup penelitian, alur pemrosesan video, dan konfigurasi
        capture pada perangkat lunak pemantauan cabai.
      </p>
    </header>

    <section class="panel thesis-card" aria-labelledby="thesis-heading">
      <h2 id="thesis-heading" class="panel__title">Judul dan Fokus Penelitian</h2>
      <p class="thesis-card__title">
        Pengembangan Sistem Visi Komputer Cerdas Berbasis RT-DETR untuk Analisis Spasio-Temporal
        dan Estimasi Laju Perubahan Kematangan Cabai Rawit
      </p>
      <p class="thesis-card__body">
        Sistem ini dirancang untuk membantu pemantauan pertumbuhan dan perubahan warna kematangan
        buah cabai secara berkala dari rekaman kamera tetap, sehingga transisi kematangan dapat
        diamati secara spasio-temporal dari waktu ke waktu.
      </p>
    </section>

    <section class="panel" aria-labelledby="pipeline-heading">
      <h2 id="pipeline-heading" class="panel__title">Alur Pemrosesan Sistem</h2>
      <ol class="pipeline-list">
        <li v-for="item in pipelineSteps" :key="item.step" class="pipeline-item">
          <div class="pipeline-item__head">
            <span class="pipeline-item__step mono">{{ item.step }}</span>
            <h3 class="pipeline-item__name">{{ item.name }}</h3>
            <span class="status-tag" :class="`status-tag--${item.tone}`">
              <span class="status-tag__dot" aria-hidden="true"></span>
              <span>{{ item.status }}</span>
            </span>
          </div>
          <p class="pipeline-item__detail">{{ item.detail }}</p>
        </li>
      </ol>
    </section>
  </div>
</template>

<style scoped>
.about-page {
  display: flex;
  flex-direction: column;
  gap: 20px;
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

.panel__title {
  margin: 0 0 14px;
  font-size: 1.125rem;
}

.thesis-card {
  border-left: 4px solid var(--color-accent);
}

.thesis-card__title {
  margin: 0 0 10px;
  font-size: 1.125rem;
  font-weight: 700;
  color: var(--text-primary);
  line-height: 1.4;
  max-width: 68ch;
}

.thesis-card__body {
  margin: 0;
  color: var(--text-secondary);
  max-width: 68ch;
}

.pipeline-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.pipeline-item {
  padding: 16px;
  background: var(--bg-page);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
}

.pipeline-item__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 6px;
}

.pipeline-item__step {
  padding: 3px 8px;
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  color: var(--text-primary);
  font-size: 0.8125rem;
  font-weight: 700;
}

.pipeline-item__name {
  margin: 0;
  font-size: 1rem;
  color: var(--text-primary);
  margin-right: auto;
}

.pipeline-item__detail {
  margin: 0;
  color: var(--text-secondary);
  font-size: 0.9375rem;
}

@media (max-width: 720px) {
  .panel {
    padding: 18px;
  }
}
</style>

