import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { buildApiUrl, getBackendLabel } from '@/config/api'
import { checkSupabaseHealth, isSupabaseEnabled } from '@/config/supabase'
import { formatWitaTime } from '@/config/wita'

export const useSystemStatusStore = defineStore('systemStatus', () => {
  const status = ref('loading') // 'loading' | 'connected' | 'error'
  const viewers = ref(null)
  const totalSessions = ref(null)
  const lastCheckedAt = ref('')
  const errorMessage = ref('')

  let pollTimer = null
  let activeConsumers = 0

  const statusLabel = computed(() => {
    if (isSupabaseEnabled) {
      if (status.value === 'connected') return 'Supabase terhubung'
      if (status.value === 'error') return 'Supabase tidak terhubung'
      return 'Memeriksa Supabase...'
    }
    if (status.value === 'connected') return 'Backend terhubung'
    if (status.value === 'error') return 'Backend tidak terhubung'
    return 'Memeriksa backend...'
  })

  const statusDetail = computed(() => {
    if (isSupabaseEnabled) {
      if (status.value === 'connected') {
        const count = totalSessions.value ?? 0
        return `Cloud aktif (Supabase + GitHub Actions Runner), ${count} sesi capture tersimpan`
      }
      if (status.value === 'error') {
        return errorMessage.value || 'Gagal terhubung ke Supabase. Periksa VITE_SUPABASE_URL dan VITE_SUPABASE_ANON_KEY.'
      }
      return 'Menghubungi basis data Supabase...'
    }
    if (status.value === 'connected') {
      const count = viewers.value ?? 0
      return `Backend aktif (${getBackendLabel()}), ${count} penonton terhubung`
    }
    if (status.value === 'error') {
      return errorMessage.value || 'Pastikan server backend aktif dan dapat dijangkau.'
    }
    return `Menghubungi endpoint ${buildApiUrl('/health')}...`
  })

  function formatCurrentTime() {
    return formatWitaTime()
  }

  async function checkHealth({ showLoading = false } = {}) {
    if (showLoading) {
      status.value = 'loading'
    }

    if (isSupabaseEnabled) {
      try {
        const data = await checkSupabaseHealth()
        status.value = 'connected'
        totalSessions.value = data.totalSessions
        viewers.value = 0
        errorMessage.value = ''
        lastCheckedAt.value = formatCurrentTime()
      } catch (err) {
        status.value = 'error'
        totalSessions.value = null
        errorMessage.value =
          err instanceof Error
            ? `Gagal mengakses Supabase: ${err.message}`
            : 'Tidak dapat menghubungi Supabase.'
        lastCheckedAt.value = formatCurrentTime()
      }
      return
    }

    try {
      const response = await fetch(buildApiUrl('/health'))
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`)
      }
      const data = await response.json()
      status.value = 'connected'
      viewers.value = typeof data.viewers === 'number' ? data.viewers : 0
      errorMessage.value = ''
      lastCheckedAt.value = formatCurrentTime()
    } catch (err) {
      status.value = 'error'
      viewers.value = null
      errorMessage.value =
        err instanceof Error && err.message.startsWith('HTTP')
          ? `Server merespons ${err.message}. Periksa log backend atau target proxy.`
          : 'Tidak dapat menghubungi backend. Pastikan server aktif dan dapat dijangkau.'
      lastCheckedAt.value = formatCurrentTime()
    }
  }

  function startPolling(intervalMs = 5000) {
    activeConsumers += 1
    if (activeConsumers === 1) {
      checkHealth({ showLoading: status.value !== 'connected' })
      pollTimer = window.setInterval(() => {
        checkHealth()
      }, intervalMs)
    }
  }

  function stopPolling() {
    activeConsumers = Math.max(0, activeConsumers - 1)
    if (activeConsumers === 0 && pollTimer !== null) {
      window.clearInterval(pollTimer)
      pollTimer = null
    }
  }

  return {
    status,
    viewers,
    lastCheckedAt,
    errorMessage,
    statusLabel,
    statusDetail,
    checkHealth,
    startPolling,
    stopPolling,
  }
})

