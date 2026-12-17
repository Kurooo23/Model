<script setup>
import { computed, ref, onMounted, onBeforeUnmount } from 'vue'
import JSMpeg from '@cycjimmy/jsmpeg-player'

const STANDARD_MP_LABELS = {
  '3840x2160': '8 MP',
  '2560x1440': '4 MP',
  '1920x1080': '2 MP',
  '1280x720': '1 MP',
}

// Alamat WebSocket (lengkap dengan token) dikirim dari halaman induk
const props = defineProps({
  wsUrl: { type: String, required: true },
})

const box = ref(null) // elemen <div> tempat JSMpeg membuat <canvas>
const status = ref('Menghubungkan ke stream kamera...')
const statusType = ref('loading') // 'loading' | 'playing' | 'warning' | 'error'
const resolution = ref(null) // { width, height }
let player = null
let connectionTimer

const resolutionLabel = computed(() => {
  if (!resolution.value) return ''
  const { width, height } = resolution.value
  const key = `${width}x${height}`
  const mp = STANDARD_MP_LABELS[key] || `${((width * height) / 1_000_000).toFixed(1)} MP`
  return `${width}×${height} · ${mp}`
})

function syncResolution(decoder) {
  const video = decoder || player?.player?.video
  const dest = video?.destination
  const width = dest?.width || video?.width || 0
  const height = dest?.height || video?.height || 0
  if (width > 0 && height > 0) {
    if (!resolution.value || resolution.value.width !== width || resolution.value.height !== height) {
      resolution.value = { width, height }
    }
  }
}

function markPlaying(decoder) {
  window.clearTimeout(connectionTimer)
  status.value = ''
  statusType.value = 'playing'
  syncResolution(decoder)
}

function start() {
  try {
    statusType.value = 'loading'
    player = new JSMpeg.VideoElement(
      box.value,
      props.wsUrl,
      {
        autoplay: true,
        loop: false,
        control: false,
        hooks: {
          play: markPlaying,
        },
      },
      {
        audio: false,
        videoBufferSize: 4 * 1024 * 1024,
        onPlay: () => markPlaying(),
        onVideoDecode: (decoder) => markPlaying(decoder),
        onStalled: () => {
          status.value = 'Stream tersendat. Memeriksa koneksi kamera...'
          statusType.value = 'warning'
        },
      },
    )

    connectionTimer = window.setTimeout(() => {
      if (status.value === 'Menghubungkan ke stream kamera...') {
        status.value = 'Belum menerima video. Periksa koneksi RTSP dan FFmpeg di backend.'
        statusType.value = 'error'
      }
    }, 15000)
  } catch (error) {
    status.value = `Pemutar CCTV gagal dimulai: ${error.message}`
    statusType.value = 'error'
    console.error('Gagal memulai pemutar CCTV:', error)
  }
}

function stop() {
  window.clearTimeout(connectionTimer)
  resolution.value = null
  if (player) {
    player.destroy()
    player = null
  }
}

// Dipakai tombol "Muat ulang stream" kalau stream macet
function restart() {
  stop()
  status.value = 'Menghubungkan ke stream kamera...'
  start()
}

onMounted(start)

// Wajib: tutup WebSocket saat komponen dihapus (misalnya pindah halaman),
// kalau tidak ffmpeg di backend tetap jalan.
onBeforeUnmount(stop)

defineExpose({ restart, status, statusType, resolution })
</script>

<template>
  <div class="cctv">
    <div
      ref="box"
      class="cctv__video"
      role="img"
      aria-label="Tampilan video langsung kamera CCTV tanaman cabai"
    ></div>
    <span
      v-if="resolutionLabel"
      class="cctv__res mono tabular"
      aria-label="Resolusi aliran video kamera"
    >
      {{ resolutionLabel }}
    </span>
    <p
      v-if="status"
      class="cctv__status"
      :class="`cctv__status--${statusType}`"
      role="status"
      aria-live="polite"
    >
      {{ status }}
    </p>
  </div>
</template>

<style scoped>
.cctv {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  min-height: 160px;
  background: #000000;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  overflow: hidden;
}

.cctv__video {
  position: absolute;
  inset: 0;
  z-index: 1;
  isolation: isolate;
  width: 100%;
  height: 100%;
}

.cctv__video :deep(canvas) {
  display: block;
  width: 100%;
  height: 100%;
}

.cctv__res {
  position: absolute;
  top: 10px;
  right: 10px;
  z-index: 15;
  padding: 3px 8px;
  font-size: 0.75rem;
  font-weight: 600;
  line-height: 1.3;
  letter-spacing: 0.01em;
  color: #ffffff;
  background: rgba(15, 20, 17, 0.72);
  border: 1px solid rgba(255, 255, 255, 0.22);
  border-radius: 4px;
  pointer-events: none;
  user-select: none;
}

.cctv__status {
  position: absolute;
  top: 12px;
  left: 12px;
  right: 12px;
  z-index: 20;
  max-width: max-content;
  margin: 0;
  padding: 8px 12px;
  font-size: 0.875rem;
  font-weight: 500;
  color: #ffffff;
  background: rgba(24, 32, 25, 0.92);
  border: 1px solid rgba(255, 255, 255, 0.25);
  border-radius: var(--radius-sm);
}

.cctv__status--error {
  background: rgba(158, 31, 37, 0.92);
  border-color: rgba(255, 255, 255, 0.35);
}

.cctv__status--warning {
  background: rgba(125, 72, 0, 0.92);
  border-color: rgba(255, 255, 255, 0.35);
}

@media (max-width: 640px) {
  .cctv__res {
    top: 8px;
    right: 8px;
    padding: 2px 6px;
    font-size: 0.6875rem;
  }

  .cctv__status {
    top: 8px;
    left: 8px;
    right: 8px;
    padding: 6px 10px;
    font-size: 0.8125rem;
  }
}
</style>
