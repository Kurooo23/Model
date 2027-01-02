<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { buildApiUrl } from '@/config/api'
import {
  DEFAULT_POT_ZONES,
  VARIETY_PRESETS,
  addSupabaseDetectionOverride,
  addSupabaseManualBox,
  deleteSupabaseDetectionOverride,
  deleteSupabaseManualBox,
  deleteSupabaseSessionPotZones,
  fetchSupabaseAnalysis,
  isSupabaseEnabled,
  matchesSessionFilter,
  saveSupabasePotZones,
  saveSupabaseSessionPotZones,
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
const harvestTargetIndex = computed(() =>
  typeof report.value?.harvestTargetIndex === 'number' ? report.value.harvestTargetIndex : 40,
)
const capturedSessions = computed(() => analysisPayload.value?.capturedSessions ?? [])
const manualBoxes = computed(() => analysisPayload.value?.manualBoxes ?? [])
const detectionOverrides = computed(() => analysisPayload.value?.detectionOverrides ?? [])
const selectedBox = ref(null)
const highlightedTrackId = ref(null)
let highlightTimer = null
const isEditingBox = ref(false)
const editingRect = ref(null) // { x1, y1, x2, y2 } saat pengguna mengaktifkan mode Edit Posisi / Ukuran
const hasBoxEdit = ref(false)
const isSavingBoxEdit = ref(false)
let activeBoxDrag = null // { mode: 'move'|'nw'|'ne'|'sw'|'se', startPt, startRect }
const isSavingOverride = ref(false)
const isSyncingSupabase = ref(false)

const activeVisualSession = computed(() => {
  const sessions = report.value?.sessions ?? []
  if (sessions.length) {
    const matchingDate = sessions.filter((s) => s.date === selectedDate.value)
    if (selectedSession.value !== 'all') {
      const matched = matchingDate.filter((s) =>
        matchesSessionFilter(s.sessionTime, selectedSession.value),
      )
      return matched.length ? matched[matched.length - 1] : null
    }
    if (matchingDate.length) {
      return matchingDate[matchingDate.length - 1]
    }
    return null
  }

  // Fallback ke foto capture mentah agar pengguna tetap bisa menambah kotak manual
  // meskipun model RT-DETR (.onnx) belum dijalankan
  const withPhoto = capturedSessions.value.filter((c) => Boolean(c.photoFile || c.imageUrl))
  if (!withPhoto.length) return null
  let chosen = withPhoto[withPhoto.length - 1]
  if (selectedSession.value !== 'all') {
    const matched = withPhoto.filter((c) =>
      matchesSessionFilter(c.sessionTime, selectedSession.value),
    )
    if (!matched.length) return null
    chosen = matched[matched.length - 1]
  }
  return {
    date: selectedDate.value,
    sessionTime: chosen.sessionTime,
    imagePath: chosen.imageUrl || chosen.photoFile,
    segmentedImageUrl: null,
  }
})

// Penanda varietas tiap pot (Umum / Bara / Pelita / Juwita) yang bisa diatur langsung dari web
const varietyOptions = [
  { value: 'umum', label: 'Umum / Standar (ref 40 → 40)' },
  { value: 'bara', label: 'Bara (ref 33 → 40)' },
  { value: 'pelita', label: 'Pelita (ref 40 → 40)' },
  { value: 'juwita', label: 'Juwita (ref 32 → 40)' },
]
const editablePotZones = ref(DEFAULT_POT_ZONES.map((z) => ({ ...z })))
const showPotZonesOverlay = ref(true)
const isSavingPotZones = ref(false)
const potZonesDirty = ref(false)

const sessionPotZonesMap = computed(() => analysisPayload.value?.sessionPotZones ?? {})
const activeSessionKey = computed(() => {
  const sess = activeVisualSession.value
  if (!sess?.date || !sess?.sessionTime) return ''
  return `${sess.date}|${sess.sessionTime}`
})
const activeSessionHasCustomPots = computed(() => {
  const sTime = activeVisualSession.value?.sessionTime
  if (!sTime) return false
  const list = sessionPotZonesMap.value[sTime]
  return Array.isArray(list) && list.length > 0
})

function syncEditablePotZonesFromPayload(force = false) {
  if (potZonesDirty.value && !force) return
  const sTime = activeVisualSession.value?.sessionTime
  const sessionOverride = sTime ? sessionPotZonesMap.value[sTime] : null
  const source =
    Array.isArray(sessionOverride) && sessionOverride.length > 0
      ? sessionOverride
      : Array.isArray(analysisPayload.value?.potZones) && analysisPayload.value.potZones.length > 0
        ? analysisPayload.value.potZones
        : DEFAULT_POT_ZONES
  editablePotZones.value = source.map((z) => ({ ...z }))
  if (force) potZonesDirty.value = false
}

watch(
  [() => analysisPayload.value?.potZones, sessionPotZonesMap],
  () => syncEditablePotZonesFromPayload(false),
  { immediate: true },
)

watch(activeSessionKey, () => {
  syncEditablePotZonesFromPayload(true)
})

function handlePotVarietyChange(index, newVariety) {
  const preset = VARIETY_PRESETS[newVariety] || VARIETY_PRESETS.umum
  editablePotZones.value = editablePotZones.value.map((z, idx) =>
    idx === index
      ? {
          ...z,
          variety: newVariety,
          ripeRefIndex: preset.ripeRefIndex,
          unripeThresholdIndex: preset.unripeThresholdIndex,
        }
      : z,
  )
  potZonesDirty.value = true
}

function handleDividerChange(dividerIndex, rawPercent) {
  // dividerIndex 0 = batas Pot A|B (antara zone[0] dan zone[1]), 1 = batas Pot B|C (antara zone[1] dan zone[2])
  const zones = editablePotZones.value.map((z) => ({ ...z }))
  if (dividerIndex < 0 || dividerIndex >= zones.length - 1) return
  const left = zones[dividerIndex]
  const right = zones[dividerIndex + 1]
  const minWidth = 0.1
  const minVal = left.xMin + minWidth
  const maxVal = right.xMax - minWidth
  const parsed = Math.max(minVal, Math.min(maxVal, Number(rawPercent) / 100))
  const rounded = Number(parsed.toFixed(2))
  left.xMax = rounded
  right.xMin = rounded
  editablePotZones.value = zones
  potZonesDirty.value = true
}

function formatVarietyName(variety) {
  const v = String(variety || '').toLowerCase()
  return VARIETY_PRESETS[v]?.label || (v ? v.charAt(0).toUpperCase() + v.slice(1) : '-')
}

async function savePotZonesConfig(scope = 'session') {
  if (isSavingPotZones.value) return
  const sess = activeVisualSession.value
  const effectiveScope = scope === 'session' && sess?.sessionTime ? 'session' : 'global'

  isSavingPotZones.value = true
  manualBoxFeedback.value = {
    tone: 'info',
    message:
      effectiveScope === 'session'
        ? isSupabaseEnabled
          ? `Menyimpan edit zona pot khusus sesi ${sess.date} (${sess.sessionTime} WITA) ke Supabase...`
          : `Menyimpan zona pot sesi ${sess.sessionTime} WITA & menghitung ulang kematangan...`
        : isSupabaseEnabled
          ? 'Menyimpan zona pot default ke Supabase...'
          : 'Menyimpan zona pot default & menghitung ulang kematangan...',
  }

  try {
    const payloadZones = editablePotZones.value.map((z) => {
      const preset = VARIETY_PRESETS[z.variety] || VARIETY_PRESETS.umum
      return {
        id: z.id,
        variety: z.variety,
        xMin: z.xMin,
        xMax: z.xMax,
        ripeRefIndex: preset.ripeRefIndex,
        unripeThresholdIndex: preset.unripeThresholdIndex,
      }
    })

    if (isSupabaseEnabled) {
      if (effectiveScope === 'session') {
        await saveSupabaseSessionPotZones({
          date: sess.date,
          sessionTime: sess.sessionTime,
          potZones: payloadZones,
        })
      } else {
        await saveSupabasePotZones(payloadZones)
      }
      potZonesDirty.value = false
      await fetchAnalysisData()
      manualBoxFeedback.value = {
        tone: 'ok',
        message:
          effectiveScope === 'session'
            ? `Edit pot khusus sesi ${sess.date} (${sess.sessionTime} WITA) tersimpan di Supabase. Jalankan \`sync-manual\` untuk menghitung ulang kematangan sesi ini tanpa mengubah sesi lain.`
            : 'Konfigurasi pot default tersimpan di Supabase untuk sesi-sesi berikutnya.',
      }
      return
    }

    const response = await fetch(buildApiUrl('/analysis/pot-zones'), {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        potZones: payloadZones,
        date: sess?.date || selectedDate.value,
        sessionTime: effectiveScope === 'session' ? sess.sessionTime : undefined,
        scope: effectiveScope,
      }),
    })
    const payload = await response.json()
    if (!response.ok || !payload.ok) {
      manualBoxFeedback.value = {
        tone: 'error',
        message: payload.message || 'Gagal menyimpan zona pot ke backend.',
      }
      return
    }
    potZonesDirty.value = false
    await fetchAnalysisData()
    manualBoxFeedback.value = {
      tone: 'ok',
      message:
        effectiveScope === 'session'
          ? `Zona pot sesi ${sess.sessionTime} WITA tersimpan & seluruh buah pada tanggal ini sudah dihitung ulang.`
          : payload.recomputed
            ? 'Zona pot default tersimpan & seluruh buah pada tanggal ini sudah dihitung ulang.'
            : 'Zona pot default berhasil disimpan di analyzer/config.json.',
    }
  } catch (err) {
    manualBoxFeedback.value = {
      tone: 'error',
      message:
        err instanceof Error
          ? `Gagal menyimpan zona pot: ${err.message}`
          : 'Gagal menyimpan zona pot.',
    }
  } finally {
    isSavingPotZones.value = false
  }
}

async function resetSessionPotZones() {
  const sess = activeVisualSession.value
  if (!sess?.date || !sess?.sessionTime || isSavingPotZones.value) return
  isSavingPotZones.value = true
  manualBoxFeedback.value = {
    tone: 'info',
    message: `Mengembalikan zona pot sesi ${sess.sessionTime} WITA ke default...`,
  }
  try {
    if (isSupabaseEnabled) {
      await deleteSupabaseSessionPotZones({ date: sess.date, sessionTime: sess.sessionTime })
      potZonesDirty.value = false
      await fetchAnalysisData()
      manualBoxFeedback.value = {
        tone: 'ok',
        message: `Edit khusus sesi ${sess.sessionTime} WITA dihapus (kembali ke default). Jalankan \`sync-manual\` untuk menghitung ulang.`,
      }
      return
    }

    const query = new URLSearchParams({ date: sess.date, sessionTime: sess.sessionTime })
    const response = await fetch(buildApiUrl(`/analysis/pot-zones?${query.toString()}`), {
      method: 'DELETE',
    })
    const payload = await response.json()
    if (!response.ok || !payload.ok) {
      manualBoxFeedback.value = {
        tone: 'error',
        message: payload.message || 'Gagal mereset zona pot sesi.',
      }
      return
    }
    potZonesDirty.value = false
    await fetchAnalysisData()
    manualBoxFeedback.value = {
      tone: 'ok',
      message: `Zona pot sesi ${sess.sessionTime} WITA kembali ke default dan hasil analisis sudah dihitung ulang.`,
    }
  } catch (err) {
    manualBoxFeedback.value = {
      tone: 'error',
      message:
        err instanceof Error ? `Gagal mereset zona pot: ${err.message}` : 'Gagal mereset zona pot.',
    }
  } finally {
    isSavingPotZones.value = false
  }
}

// Mode tampilan gambar: 'segmented' (overlay kontur GrabCut) atau 'original' (foto asli)
const imageViewMode = ref('segmented')
const hoveredTrack = ref(null)

// Mode menggambar kotak cabai manual
const isDrawingMode = ref(false)
const isSavingManualBox = ref(false)
const manualBoxFeedback = ref(null) // { tone: 'ok' | 'error' | 'info', message: string }
const visualStageRef = ref(null)
const dragStart = ref(null)
const draftRect = ref(null)

function resolveImageSrc(rawPath, cacheTag = null) {
  if (!rawPath) return ''
  const str = String(rawPath)
  let resolved
  if (/^https?:\/\//i.test(str)) {
    resolved = str
  } else if (str.startsWith('/results/') || str.startsWith('results/')) {
    resolved = buildApiUrl(str.startsWith('/') ? str : `/${str}`)
  } else {
    resolved = buildApiUrl(`/captures/${str.replace(/^\/+/, '')}`)
  }
  if (cacheTag) {
    const sep = resolved.includes('?') ? '&' : '?'
    return `${resolved}${sep}v=${cacheTag}`
  }
  return resolved
}

const activeVisualUrl = computed(() => {
  const sess = activeVisualSession.value
  if (!sess) return ''
  const cacheTag = report.value?.generatedAtEpochSec ?? null
  if (imageViewMode.value === 'segmented' && sess.segmentedImageUrl) {
    return resolveImageSrc(sess.segmentedImageUrl, cacheTag)
  }
  return resolveImageSrc(sess.imagePath)
})

const hasSegmentedOverlay = computed(() => Boolean(activeVisualSession.value?.segmentedImageUrl))

const sessionManualBoxes = computed(() => {
  const sess = activeVisualSession.value
  if (!sess) return []
  return manualBoxes.value.filter((mb) => {
    if (mb.imagePath && sess.imagePath && !/^https?:\/\//i.test(sess.imagePath)) {
      return mb.imagePath === sess.imagePath
    }
    return mb.date === sess.date && (!mb.sessionTime || mb.sessionTime === sess.sessionTime)
  })
})

const sessionOverrides = computed(() => {
  const sess = activeVisualSession.value
  if (!sess) return []
  return detectionOverrides.value.filter(
    (ov) => ov.date === sess.date && (!ov.sessionTime || ov.sessionTime === sess.sessionTime),
  )
})

function computeBoxIou(a, b) {
  const ix1 = Math.max(a.x1, b.x1)
  const iy1 = Math.max(a.y1, b.y1)
  const ix2 = Math.min(a.x2, b.x2)
  const iy2 = Math.min(a.y2, b.y2)
  const iw = Math.max(0, ix2 - ix1)
  const ih = Math.max(0, iy2 - iy1)
  const inter = iw * ih
  if (inter <= 0) return 0
  const areaA = Math.max(0, a.x2 - a.x1) * Math.max(0, a.y2 - a.y1)
  const areaB = Math.max(0, b.x2 - b.x1) * Math.max(0, b.y2 - b.y1)
  const union = areaA + areaB - inter
  return union > 0 ? inter / union : 0
}

function findMatchingOverride(bbox, isOwnManual = false) {
  let matched = null
  let best = 0
  for (const ov of sessionOverrides.value) {
    if (isOwnManual && ov.action === 'delete') continue
    const iou = computeBoxIou(bbox, ov.bbox)
    if (iou >= 0.5 && iou >= best) {
      best = iou
      matched = ov
    }
  }
  return matched
}

function formatOverrideAction(action) {
  if (action === 'delete') return 'Hapus Salah Deteksi'
  if (action === 'not_anomaly') return 'Jadikan Cabai (Bukan Anomali)'
  if (action === 'mark_anomaly') return 'Tandai Anomali'
  return action
}

function selectBoxForEdit(item) {
  stopBoxEditDrag()
  selectedBox.value = item
  highlightedTrackId.value = item ? item.trackId : null
  isEditingBox.value = false
  editingRect.value = item?.bbox ? { ...item.bbox } : null
  hasBoxEdit.value = false
}

function enterBoxEditMode() {
  if (!selectedBox.value?.bbox || isDrawingMode.value) return
  isEditingBox.value = true
  editingRect.value = { ...selectedBox.value.bbox }
  hasBoxEdit.value = false
}

function handleBoxClick(item) {
  if (isDrawingMode.value) return
  if (selectedBox.value?.key === item.key) {
    selectBoxForEdit(null)
  } else {
    selectBoxForEdit(item)
  }
}

function resetBoxEdit() {
  stopBoxEditDrag()
  isEditingBox.value = false
  if (!selectedBox.value?.bbox) {
    editingRect.value = null
    hasBoxEdit.value = false
    return
  }
  editingRect.value = { ...selectedBox.value.bbox }
  hasBoxEdit.value = false
}

function onWindowBoxPointerMove(event) {
  if (!activeBoxDrag) return
  const pt = getNormalizedPointer(event)
  if (!pt) return
  const { mode, startPt, startRect } = activeBoxDrag
  const dx = pt.x - startPt.x
  const dy = pt.y - startPt.y
  const minSize = 0.008
  let { x1, y1, x2, y2 } = startRect

  if (mode === 'move') {
    const w = startRect.x2 - startRect.x1
    const h = startRect.y2 - startRect.y1
    const nx1 = Math.max(0, Math.min(1 - w, startRect.x1 + dx))
    const ny1 = Math.max(0, Math.min(1 - h, startRect.y1 + dy))
    x1 = nx1
    y1 = ny1
    x2 = nx1 + w
    y2 = ny1 + h
  } else {
    if (mode.includes('w')) x1 = Math.max(0, Math.min(startRect.x2 - minSize, startRect.x1 + dx))
    if (mode.includes('e')) x2 = Math.min(1, Math.max(startRect.x1 + minSize, startRect.x2 + dx))
    if (mode.includes('n')) y1 = Math.max(0, Math.min(startRect.y2 - minSize, startRect.y1 + dy))
    if (mode.includes('s')) y2 = Math.min(1, Math.max(startRect.y1 + minSize, startRect.y2 + dy))
  }

  editingRect.value = {
    x1: Number(x1.toFixed(6)),
    y1: Number(y1.toFixed(6)),
    x2: Number(x2.toFixed(6)),
    y2: Number(y2.toFixed(6)),
  }
  hasBoxEdit.value = true
}

function stopBoxEditDrag() {
  if (!activeBoxDrag) return
  activeBoxDrag = null
  window.removeEventListener('pointermove', onWindowBoxPointerMove)
  window.removeEventListener('pointerup', stopBoxEditDrag)
  window.removeEventListener('pointercancel', stopBoxEditDrag)
}

function startBoxEditDrag(event, mode) {
  if (!isEditingBox.value || isDrawingMode.value || isSavingBoxEdit.value || !selectedBox.value) return
  if (event.button !== undefined && event.button !== 0) return
  const pt = getNormalizedPointer(event)
  const baseRect = editingRect.value || selectedBox.value.bbox
  if (!pt || !baseRect) return
  event.preventDefault()
  event.stopPropagation()
  hoveredTrack.value = null
  activeBoxDrag = {
    mode,
    startPt: pt,
    startRect: { ...baseRect },
  }
  window.addEventListener('pointermove', onWindowBoxPointerMove)
  window.addEventListener('pointerup', stopBoxEditDrag)
  window.addEventListener('pointercancel', stopBoxEditDrag)
}

async function saveEditedBoxPosition() {
  const item = selectedBox.value
  const newBbox = editingRect.value
  const sess = activeVisualSession.value
  if (!item || !newBbox || !sess || !hasBoxEdit.value || isSavingBoxEdit.value) return

  if (newBbox.x2 - newBbox.x1 < 0.006 || newBbox.y2 - newBbox.y1 < 0.006) {
    manualBoxFeedback.value = {
      tone: 'error',
      message: 'Ukuran kotak terlalu kecil — perbesar sedikit melingkupi buah cabai.',
    }
    return
  }

  isSavingBoxEdit.value = true
  manualBoxFeedback.value = {
    tone: 'info',
    message: `Menyimpan posisi baru ${item.trackId} & menghitung ulang GrabCut...`,
  }

  const isOwnSameSessionManual =
    item.isManual &&
    Boolean(item.manualId) &&
    sessionManualBoxes.value.some((mb) => String(mb.id) === String(item.manualId))

  try {
    if (isSupabaseEnabled) {
      if (isOwnSameSessionManual) {
        await deleteSupabaseManualBox(item.manualId)
        await addSupabaseManualBox({
          date: sess.date,
          sessionTime: sess.sessionTime,
          bbox: newBbox,
          note: `${item.trackId || ''} (edited)`.trim(),
        })
      } else {
        const alreadyDeleted = sessionOverrides.value.some(
          (ov) => ov.action === 'delete' && computeBoxIou(item.bbox, ov.bbox) >= 0.85,
        )
        if (!alreadyDeleted) {
          await addSupabaseDetectionOverride({
            date: sess.date,
            sessionTime: sess.sessionTime,
            bbox: item.bbox,
            action: 'delete',
            note: `${item.trackId || ''} (reposition)`.trim(),
          })
        }
        await addSupabaseManualBox({
          date: sess.date,
          sessionTime: sess.sessionTime,
          bbox: newBbox,
          note: `${item.trackId || ''} (reposition)`.trim(),
        })
      }
      selectBoxForEdit(null)
      isSavingBoxEdit.value = false
      await triggerSupabaseSync(false)
      return
    }

    if (isOwnSameSessionManual) {
      const query = new URLSearchParams({ date: sess.date })
      await fetch(
        buildApiUrl(`/analysis/manual-boxes/${encodeURIComponent(item.manualId)}?${query.toString()}`),
        { method: 'DELETE' },
      )
    } else {
      await fetch(buildApiUrl('/analysis/detection-overrides'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          date: sess.date,
          sessionTime: sess.sessionTime,
          bbox: item.bbox,
          action: 'delete',
          note: `${item.trackId || ''} (reposition)`.trim(),
        }),
      })
    }

    const res = await fetch(buildApiUrl('/analysis/manual-boxes'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        date: sess.date,
        sessionTime: sess.sessionTime,
        imagePath: sess.imagePath,
        bbox: newBbox,
      }),
    })
    const payload = await res.json()
    if (!res.ok || !payload.ok) {
      manualBoxFeedback.value = {
        tone: 'error',
        message: payload.message || 'Gagal menyimpan posisi baru kotak.',
      }
      return
    }
    selectBoxForEdit(null)
    await fetchAnalysisData()
    manualBoxFeedback.value = {
      tone: 'ok',
      message: `Posisi baru ${item.trackId} berhasil disimpan & dihitung ulang.`,
    }
  } catch (err) {
    manualBoxFeedback.value = {
      tone: 'error',
      message:
        err instanceof Error
          ? `Gagal menyimpan posisi kotak: ${err.message}`
          : 'Gagal menyimpan posisi kotak.',
    }
  } finally {
    isSavingBoxEdit.value = false
  }
}

function isTrackInActiveSession(trackId) {
  return overlayBoxes.value.some((item) => item.trackId === trackId)
}

function focusTrackBox(trackId) {
  if (!trackId) return
  if (isDrawingMode.value) {
    isDrawingMode.value = false
    dragStart.value = null
    draftRect.value = null
  }
  const target = overlayBoxes.value.find((item) => item.trackId === trackId)
  if (!target) {
    manualBoxFeedback.value = {
      tone: 'info',
      message: `${trackId} tidak terdeteksi pada sesi ${activeVisualSession.value?.sessionTime || '-'} WITA.`,
    }
    visualStageRef.value?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    return
  }

  selectBoxForEdit(target)
  hoveredTrack.value = target
  if (highlightTimer) clearTimeout(highlightTimer)
  highlightTimer = setTimeout(() => {
    highlightedTrackId.value = null
  }, 4500)

  visualStageRef.value?.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

async function applyBoxOverride(item, action) {
  const sess = activeVisualSession.value
  if (!sess || !item?.bbox || isSavingOverride.value) return

  // Cegah duplikat koreksi identik pada kotak yang sama (hanya jika hampir persis identik IoU >= 0.85
  // agar kotak tetangga yang agak bertumpuk tetap bisa dihapus dan tetap tercapai ambang backend IoU >= 0.50)
  const existingSame = sessionOverrides.value.find(
    (ov) => ov.action === action && computeBoxIou(item.bbox, ov.bbox) >= 0.85,
  )
  if (existingSame) {
    selectedBox.value = null
    manualBoxFeedback.value = {
      tone: 'info',
      message: `Koreksi "${formatOverrideAction(action)}" untuk kotak ini sudah tercatat. Klik "↻ Sync & Hitung Ulang" untuk menyegarkan.`,
    }
    return
  }

  isSavingOverride.value = true
  manualBoxFeedback.value = {
    tone: 'info',
    message: isSupabaseEnabled
      ? `Menyimpan koreksi (${formatOverrideAction(action)}) ke Supabase & menyinkronkan...`
      : `Menyimpan koreksi (${formatOverrideAction(action)}) & menghitung ulang...`,
  }

  try {
    if (isSupabaseEnabled) {
      await addSupabaseDetectionOverride({
        date: sess.date,
        sessionTime: sess.sessionTime,
        bbox: item.bbox,
        action,
        note: `${item.trackId || ''} (${action})`.trim(),
      })
      selectedBox.value = null
      isSavingOverride.value = false
      await triggerSupabaseSync(false)
      return
    }

    const response = await fetch(buildApiUrl('/analysis/detection-overrides'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        date: sess.date,
        sessionTime: sess.sessionTime,
        bbox: item.bbox,
        action,
        note: `${item.trackId || ''} (${action})`.trim(),
      }),
    })
    const payload = await response.json()
    if (!response.ok || !payload.ok) {
      manualBoxFeedback.value = {
        tone: 'error',
        message: payload.message || 'Gagal menyimpan koreksi kotak deteksi.',
      }
      return
    }
    selectedBox.value = null
    await fetchAnalysisData()
    manualBoxFeedback.value = {
      tone: 'ok',
      message: `Koreksi "${formatOverrideAction(action)}" berhasil diterapkan & dihitung ulang.`,
    }
  } catch (err) {
    manualBoxFeedback.value = {
      tone: 'error',
      message:
        err instanceof Error
          ? `Gagal menyimpan koreksi: ${err.message}`
          : 'Gagal menyimpan koreksi deteksi.',
    }
  } finally {
    isSavingOverride.value = false
  }
}

async function removeDetectionOverride(overrideId) {
  if (!overrideId || isSavingOverride.value) return
  isSavingOverride.value = true
  manualBoxFeedback.value = {
    tone: 'info',
    message: 'Membatalkan koreksi deteksi...',
  }
  try {
    if (isSupabaseEnabled) {
      await deleteSupabaseDetectionOverride(overrideId)
      await fetchAnalysisData()
      manualBoxFeedback.value = {
        tone: 'ok',
        message: 'Koreksi dibatalkan. Klik "↻ Sync & Hitung Ulang" untuk menyegarkan hasil.',
      }
      return
    }

    const query = new URLSearchParams({ date: selectedDate.value })
    const response = await fetch(
      buildApiUrl(`/analysis/detection-overrides/${encodeURIComponent(overrideId)}?${query.toString()}`),
      { method: 'DELETE' },
    )
    const payload = await response.json()
    if (!response.ok || !payload.ok) {
      manualBoxFeedback.value = {
        tone: 'error',
        message: payload.message || 'Gagal membatalkan koreksi.',
      }
      return
    }
    await fetchAnalysisData()
    manualBoxFeedback.value = {
      tone: 'ok',
      message: 'Koreksi dibatalkan & hasil analisis sudah dihitung ulang.',
    }
  } catch (err) {
    manualBoxFeedback.value = {
      tone: 'error',
      message:
        err instanceof Error ? `Gagal membatalkan koreksi: ${err.message}` : 'Gagal membatalkan koreksi.',
    }
  } finally {
    isSavingOverride.value = false
  }
}

async function triggerSupabaseSync(allDates = false) {
  if (isSyncingSupabase.value) return
  isSyncingSupabase.value = true
  manualBoxFeedback.value = {
    tone: 'info',
    message: allDates
      ? 'Menghitung ulang SEMUA tanggal di Supabase (GrabCut + varietas pot + koreksi kotak)...'
      : `Menjalankan Sync GrabCut untuk tanggal ${selectedDate.value} ke Supabase...`,
  }
  try {
    const response = await fetch(buildApiUrl('/analysis/sync-supabase'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        date: selectedDate.value,
        allDates,
      }),
    })
    const contentType = response.headers.get('content-type') || ''
    if (!contentType.includes('application/json')) {
      manualBoxFeedback.value = {
        tone: 'error',
        message:
          'Backend lokal belum menyala. Jalankan `npm start` di folder backend (atau jalankan workflow `sync-manual` di GitHub Actions).',
      }
      return
    }
    const payload = await response.json()
    if (!response.ok || !payload.ok) {
      manualBoxFeedback.value = {
        tone: 'error',
        message: payload.message || 'Sync Supabase gagal dijalankan.',
      }
      return
    }
    selectedBox.value = null
    await fetchAnalysisData()
    manualBoxFeedback.value = {
      tone: 'ok',
      message: allDates
        ? `Sync selesai! ${payload.totalDates ?? ''} tanggal di Supabase sudah dihitung ulang.`
        : `Sync selesai! ${payload.totalTracks ?? 0} buah pada ${selectedDate.value} sudah diperbarui di Supabase.`,
    }
  } catch {
    manualBoxFeedback.value = {
      tone: 'error',
      message:
        'Tidak bisa terhubung ke backend lokal untuk Sync. Pastikan `backend/server.js` menyala atau jalankan `sync-manual` di GitHub Actions.',
    }
  } finally {
    isSyncingSupabase.value = false
  }
}

const overlayBoxes = computed(() => {
  const sess = activeVisualSession.value
  const tracks = report.value?.tracks ?? []
  const items = []
  const coveredManualIds = new Set()

  if (sess && tracks.length) {
    for (const track of tracks) {
      const obs = (track.observations || []).find(
        (o) => o.date === sess.date && o.sessionTime === sess.sessionTime,
      )
      if (!obs?.bbox) continue
      const isManual = obs.source === 'manual'
      if (obs.manualId) coveredManualIds.add(String(obs.manualId))
      const isOwnManual =
        isManual &&
        Boolean(obs.manualId) &&
        sessionManualBoxes.value.some((mb) => String(mb.id) === String(obs.manualId))
      const matchedOverride = findMatchingOverride(obs.bbox, isOwnManual)
      items.push({
        key: obs.manualId ? `manual-${obs.manualId}` : `${track.trackId}-${obs.sessionTime}`,
        trackId: track.trackId,
        stage: obs.stage || track.currentStage,
        maturityIndex: obs.maturityIndex ?? track.currentMaturityIndex,
        rawMaturityIndex: obs.rawMaturityIndex ?? null,
        potId: obs.potId || null,
        variety: obs.variety || null,
        isAnomaly: Boolean(obs.isAnomaly || track.isAnomaly),
        ratePerDay: track.ratePerDay,
        estimatedDaysToRipe: track.estimatedDaysToRipe,
        bbox: obs.bbox,
        isManual,
        manualId: obs.manualId || null,
        pendingSync: false,
        pendingOverrideAction: matchedOverride?.action || null,
      })
    }
  }

  // Tampilkan kotak manual yang belum dihitung GrabCut (mis. baru disimpan di Supabase sebelum sync-manual)
  for (const mb of sessionManualBoxes.value) {
    if (coveredManualIds.has(String(mb.id))) continue
    items.push({
      key: `pending-${mb.id}`,
      trackId: 'MANUAL (Menunggu GrabCut)',
      stage: 'Menunggu Analisis Warna',
      maturityIndex: null,
      isAnomaly: false,
      ratePerDay: null,
      estimatedDaysToRipe: null,
      bbox: mb.bbox,
      isManual: true,
      manualId: mb.id,
      pendingSync: true,
    })
  }

  return items
})

const activeSessionManualChips = computed(() => {
  return overlayBoxes.value.filter((item) => item.isManual && item.manualId)
})

function stageStrokeColor(stage, isAnomaly, pendingSync = false) {
  if (pendingSync) return '#06b6d4'
  if (isAnomaly || stage === 'Anomali') return '#c026d3'
  if (stage === 'Matang') return '#dc2626'
  if (stage === 'Setengah Matang') return '#d97706'
  return '#16a34a'
}

function toggleDrawingMode() {
  isDrawingMode.value = !isDrawingMode.value
  dragStart.value = null
  draftRect.value = null
  if (isDrawingMode.value) {
    selectBoxForEdit(null)
    hoveredTrack.value = null
    manualBoxFeedback.value = {
      tone: 'info',
      message:
        'Mode kotak manual aktif: klik dan seret pada buah cabai di foto untuk menambahkan bounding box baru.',
    }
  } else {
    manualBoxFeedback.value = null
  }
}

function getNormalizedPointer(event) {
  const el = visualStageRef.value
  if (!el) return null
  const rect = el.getBoundingClientRect()
  if (rect.width <= 0 || rect.height <= 0) return null
  const x = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width))
  const y = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height))
  return { x, y }
}

function handleStagePointerDown(event) {
  if (!isDrawingMode.value || isSavingManualBox.value) return
  if (event.button !== undefined && event.button !== 0) return
  const pt = getNormalizedPointer(event)
  if (!pt) return
  event.preventDefault()
  event.currentTarget?.setPointerCapture?.(event.pointerId)
  dragStart.value = pt
  draftRect.value = { x1: pt.x, y1: pt.y, x2: pt.x, y2: pt.y }
}

function handleStagePointerMove(event) {
  if (!isDrawingMode.value || !dragStart.value) return
  const pt = getNormalizedPointer(event)
  if (!pt) return
  draftRect.value = {
    x1: Math.min(dragStart.value.x, pt.x),
    y1: Math.min(dragStart.value.y, pt.y),
    x2: Math.max(dragStart.value.x, pt.x),
    y2: Math.max(dragStart.value.y, pt.y),
  }
}

async function handleStagePointerUp(event) {
  if (!isDrawingMode.value || !dragStart.value) return
  const pt = getNormalizedPointer(event)
  const start = dragStart.value
  dragStart.value = null

  if (!pt) {
    draftRect.value = null
    return
  }

  const bbox = {
    x1: Number(Math.min(start.x, pt.x).toFixed(6)),
    y1: Number(Math.min(start.y, pt.y).toFixed(6)),
    x2: Number(Math.max(start.x, pt.x).toFixed(6)),
    y2: Number(Math.max(start.y, pt.y).toFixed(6)),
  }
  draftRect.value = null

  if (bbox.x2 - bbox.x1 < 0.008 || bbox.y2 - bbox.y1 < 0.008) {
    manualBoxFeedback.value = {
      tone: 'error',
      message: 'Kotak terlalu kecil — seret sedikit lebih lebar melingkupi buah cabai.',
    }
    return
  }

  await saveNewManualBox(bbox)
}

async function saveNewManualBox(bbox) {
  const sess = activeVisualSession.value
  if (!sess) return
  isSavingManualBox.value = true
  manualBoxFeedback.value = {
    tone: 'info',
    message: isSupabaseEnabled
      ? 'Menyimpan kotak manual ke Supabase...'
      : 'Menyimpan kotak manual & menghitung GrabCut + CIE L*a*b*...',
  }

  try {
    if (isSupabaseEnabled) {
      await addSupabaseManualBox({
        date: sess.date,
        sessionTime: sess.sessionTime,
        bbox,
      })
      await fetchAnalysisData()
      manualBoxFeedback.value = {
        tone: 'ok',
        message:
          'Kotak manual tersimpan di Supabase. Jalankan workflow `sync-manual` (atau sesi cloud berikutnya) untuk menghitung GrabCut, Iₘ, dan estimasi panen.',
      }
      return
    }

    const response = await fetch(buildApiUrl('/analysis/manual-boxes'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        date: sess.date,
        sessionTime: sess.sessionTime,
        imagePath: sess.imagePath,
        bbox,
      }),
    })
    const payload = await response.json()
    if (!response.ok || !payload.ok) {
      manualBoxFeedback.value = {
        tone: 'error',
        message: payload.message || 'Gagal menyimpan kotak manual ke backend.',
      }
      return
    }
    await fetchAnalysisData()
    manualBoxFeedback.value = {
      tone: 'ok',
      message: payload.recomputed
        ? 'Kotak manual tersimpan dan GrabCut + indeks kematangan (Iₘ) sudah dihitung ulang.'
        : payload.warning || 'Kotak manual tersimpan.',
    }
  } catch (err) {
    manualBoxFeedback.value = {
      tone: 'error',
      message:
        err instanceof Error
          ? `Gagal menyimpan kotak manual: ${err.message}`
          : 'Gagal menyimpan kotak manual.',
    }
  } finally {
    isSavingManualBox.value = false
  }
}

async function removeManualBox(manualId) {
  if (!manualId || isSavingManualBox.value) return
  const sess = activeVisualSession.value
  isSavingManualBox.value = true
  manualBoxFeedback.value = {
    tone: 'info',
    message: 'Menghapus kotak manual & memperbarui hasil...',
  }

  try {
    if (isSupabaseEnabled) {
      await deleteSupabaseManualBox(manualId)
      hoveredTrack.value = null
      await fetchAnalysisData()
      manualBoxFeedback.value = {
        tone: 'ok',
        message:
          'Kotak manual dihapus dari Supabase. Jalankan `sync-manual` bila ingin menyinkronkan ulang laporan harian.',
      }
      return
    }

    const query = new URLSearchParams({ date: sess?.date || selectedDate.value })
    const response = await fetch(
      buildApiUrl(`/analysis/manual-boxes/${encodeURIComponent(manualId)}?${query.toString()}`),
      { method: 'DELETE' },
    )
    const payload = await response.json()
    if (!response.ok || !payload.ok) {
      manualBoxFeedback.value = {
        tone: 'error',
        message: payload.message || 'Gagal menghapus kotak manual.',
      }
      return
    }
    hoveredTrack.value = null
    await fetchAnalysisData()
    manualBoxFeedback.value = {
      tone: 'ok',
      message: 'Kotak manual berhasil dihapus dan analisis diperbarui.',
    }
  } catch (err) {
    manualBoxFeedback.value = {
      tone: 'error',
      message:
        err instanceof Error
          ? `Gagal menghapus kotak manual: ${err.message}`
          : 'Gagal menghapus kotak manual.',
    }
  } finally {
    isSavingManualBox.value = false
  }
}

const sessionOptions = computed(() => {
  const slotMatches = new Map()
  for (const opt of scheduledSessionOptions) {
    slotMatches.set(
      opt.value,
      capturedSessions.value
        .map((item) => item.sessionTime)
        .filter((t) => t && matchesSessionFilter(t, opt.value)),
    )
  }

  const decoratedScheduled = scheduledSessionOptions.map((opt) => {
    const matched = [...new Set(slotMatches.get(opt.value) || [])]
    if (matched.length === 1 && matched[0] !== opt.value) {
      return {
        value: opt.value,
        label: `${opt.label.replace(/\)$/, '')} · terekam ${matched[0]})`,
      }
    }
    return opt
  })

  const extraTimes = []
  for (const item of capturedSessions.value) {
    const t = item.sessionTime
    if (!t || extraTimes.includes(t)) continue
    const matchedSlot = scheduledSessionOptions.find((opt) => matchesSessionFilter(t, opt.value))
    if (!matchedSlot || (slotMatches.get(matchedSlot.value)?.length ?? 0) > 1) {
      extraTimes.push(t)
    }
  }

  return [
    { value: 'all', label: 'Semua sesi (terjadwal & manual WITA)' },
    ...decoratedScheduled,
    ...extraTimes.map((time) => ({
      value: time,
      label: `Sesi Spesifik (${time} WITA)`,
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
          note: `Dihitung dari laju perubahan Indeks Kematangan Kromatik Im (Color Index CIE L*a*b*, Mao dkk., 2025) ternormalisasi per varietas pot (Bara / Pelita / Juwita) menuju ambang panen optimum Im ≥ ${harvestTargetIndex.value}.`,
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
  stopBoxEditDrag()
  if (highlightTimer) {
    clearTimeout(highlightTimer)
    highlightTimer = null
  }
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
          <div class="visual-toggle" role="group" aria-label="Mode tampilan citra dan anotasi manual">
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
            <button
              type="button"
              class="toggle-pill"
              :class="{ 'toggle-pill--active': showPotZonesOverlay }"
              @click="showPotZonesOverlay = !showPotZonesOverlay"
            >
              {{ showPotZonesOverlay ? 'Sembunyikan Zona Pot' : 'Tampilkan Zona Pot' }}
            </button>
            <button
              type="button"
              class="toggle-pill toggle-pill--manual"
              :class="{ 'toggle-pill--active': isDrawingMode }"
              :disabled="isSavingManualBox"
              @click="toggleDrawingMode"
            >
              {{ isDrawingMode ? 'Selesai Menggambar' : '+ Tambah Kotak Manual' }}
            </button>
            <button
              v-if="isSupabaseEnabled"
              type="button"
              class="toggle-pill toggle-pill--sync"
              :disabled="isSyncingSupabase"
              @click="triggerSupabaseSync(false)"
            >
              {{ isSyncingSupabase ? 'Menyinkronkan...' : '↻ Sync & Hitung Ulang' }}
            </button>
          </div>
        </div>

        <div class="pot-zones-bar" aria-label="Edit varietas dan batas posisi tiap pot per sesi">
          <div class="pot-zones-bar__header">
            <div class="pot-zones-bar__title-row">
              <strong>Edit Data Per Pot</strong>
              <span class="pot-zones-bar__session mono">
                Sesi {{ activeVisualSession?.date }} · {{ activeVisualSession?.sessionTime }} WITA
              </span>
              <span
                class="pot-zones-bar__badge"
                :class="
                  activeSessionHasCustomPots
                    ? 'pot-zones-bar__badge--custom'
                    : 'pot-zones-bar__badge--default'
                "
              >
                {{ activeSessionHasCustomPots ? 'Khusus Sesi Ini' : 'Mengikuti Default' }}
              </span>
            </div>
            <div class="pot-zones-bar__actions">
              <button
                v-if="activeSessionHasCustomPots"
                type="button"
                class="btn btn--secondary pot-zones-bar__btn"
                :disabled="isSavingPotZones"
                @click="resetSessionPotZones"
              >
                Reset ke Default
              </button>
              <button
                type="button"
                class="btn btn--secondary pot-zones-bar__btn"
                :disabled="isSavingPotZones || !potZonesDirty"
                @click="savePotZonesConfig('global')"
              >
                Jadikan Default
              </button>
              <button
                type="button"
                class="btn btn--primary pot-zones-bar__save"
                :disabled="isSavingPotZones || !potZonesDirty"
                @click="savePotZonesConfig('session')"
              >
                {{ isSavingPotZones ? 'Menyimpan...' : 'Simpan Sesi Ini' }}
              </button>
            </div>
          </div>

          <div class="pot-zones-bar__items">
            <label
              v-for="(zone, idx) in editablePotZones"
              :key="zone.id"
              class="pot-zone-item"
            >
              <span class="pot-zone-item__head">
                <strong>{{ zone.id }}</strong>
                <span class="pot-zone-item__range mono">
                  {{ Math.round(zone.xMin * 100) }}%–{{ Math.round(zone.xMax * 100) }}%
                </span>
              </span>
              <select
                :value="zone.variety"
                class="pot-zone-item__select"
                :disabled="isSavingPotZones"
                @change="handlePotVarietyChange(idx, $event.target.value)"
              >
                <option v-for="opt in varietyOptions" :key="opt.value" :value="opt.value">
                  {{ opt.label }}
                </option>
              </select>
            </label>
          </div>

          <div v-if="editablePotZones.length >= 2" class="pot-zones-bar__dividers">
            <label
              v-for="(zone, idx) in editablePotZones.slice(0, -1)"
              :key="`slider-${zone.id}`"
              class="pot-divider-control"
            >
              <span class="pot-divider-control__label">
                Geser batas {{ zone.id }} | {{ editablePotZones[idx + 1].id }}
                <strong class="mono">{{ Math.round(zone.xMax * 100) }}%</strong>
              </span>
              <input
                type="range"
                :min="Math.round((zone.xMin + 0.1) * 100)"
                :max="Math.round((editablePotZones[idx + 1].xMax - 0.1) * 100)"
                step="1"
                :value="Math.round(zone.xMax * 100)"
                :disabled="isSavingPotZones"
                class="pot-divider-control__slider"
                @input="handleDividerChange(idx, $event.target.value)"
              />
            </label>
          </div>
        </div>

        <p
          v-if="manualBoxFeedback"
          class="manual-feedback"
          :class="`manual-feedback--${manualBoxFeedback.tone}`"
          role="status"
          aria-live="polite"
        >
          {{ manualBoxFeedback.message }}
        </p>

        <div
          ref="visualStageRef"
          class="visual-stage"
          :class="{ 'visual-stage--drawing': isDrawingMode }"
          @mouseleave="hoveredTrack = null"
          @pointerdown="handleStagePointerDown"
          @pointermove="handleStagePointerMove"
          @pointerup="handleStagePointerUp"
        >
          <img
            :src="activeVisualUrl"
            :alt="`Visualisasi deteksi dan segmentasi GrabCut sesi ${activeVisualSession?.date} ${activeVisualSession?.sessionTime}`"
            class="visual-stage__img"
            draggable="false"
          />
          <svg
            v-if="overlayBoxes.length || draftRect || showPotZonesOverlay"
            class="visual-stage__svg"
            viewBox="0 0 1000 1000"
            preserveAspectRatio="none"
            aria-label="Lapisan kotak deteksi buah cabai interaktif"
          >
            <g v-if="showPotZonesOverlay" class="visual-stage__zones" aria-hidden="true">
              <line
                v-for="zone in editablePotZones.slice(1)"
                :key="`div-${zone.id}`"
                :x1="zone.xMin * 1000"
                y1="0"
                :x2="zone.xMin * 1000"
                y2="1000"
                stroke="rgba(255, 255, 255, 0.55)"
                stroke-width="1.5"
                stroke-dasharray="8 6"
                vector-effect="non-scaling-stroke"
              />
            </g>
            <rect
              v-for="item in overlayBoxes"
              :key="item.key"
              :x="item.bbox.x1 * 1000"
              :y="item.bbox.y1 * 1000"
              :width="Math.max(4, (item.bbox.x2 - item.bbox.x1) * 1000)"
              :height="Math.max(4, (item.bbox.y2 - item.bbox.y1) * 1000)"
              :stroke="
                selectedBox?.key === item.key
                  ? '#38bdf8'
                  : item.pendingOverrideAction === 'delete'
                    ? '#9ca3af'
                    : stageStrokeColor(item.stage, item.isAnomaly, item.pendingSync)
              "
              :stroke-dasharray="
                item.isManual || item.pendingOverrideAction === 'delete' ? '6 4' : undefined
              "
              :stroke-width="selectedBox?.key === item.key ? 2.5 : 1.5"
              vector-effect="non-scaling-stroke"
              :fill="selectedBox?.key === item.key ? 'rgba(56, 189, 248, 0.16)' : 'transparent'"
              class="visual-stage__box"
              :class="{ 'visual-stage__box--disabled': isDrawingMode }"
              tabindex="0"
              @mouseenter="!isDrawingMode && (hoveredTrack = item)"
              @focus="!isDrawingMode && (hoveredTrack = item)"
              @click.stop="handleBoxClick(item)"
            />
            <rect
              v-if="draftRect"
              :x="draftRect.x1 * 1000"
              :y="draftRect.y1 * 1000"
              :width="Math.max(2, (draftRect.x2 - draftRect.x1) * 1000)"
              :height="Math.max(2, (draftRect.y2 - draftRect.y1) * 1000)"
              stroke="#06b6d4"
              stroke-dasharray="5 3"
              stroke-width="1.5"
              vector-effect="non-scaling-stroke"
              fill="rgba(6, 182, 212, 0.18)"
            />
          </svg>

          <div v-if="showPotZonesOverlay" class="pot-zone-badges" aria-hidden="true">
            <span
              v-for="zone in editablePotZones"
              :key="`badge-${zone.id}`"
              class="pot-zone-badge"
              :style="{
                left: `${zone.xMin * 100}%`,
                width: `${(zone.xMax - zone.xMin) * 100}%`,
              }"
            >
              <span class="pot-zone-badge__pill">
                {{ zone.id }} · {{ formatVarietyName(zone.variety) }}
              </span>
            </span>
          </div>

          <div
            v-if="selectedBox && isEditingBox && editingRect && !isDrawingMode"
            class="visual-edit-box"
            :style="{
              left: `${editingRect.x1 * 100}%`,
              top: `${editingRect.y1 * 100}%`,
              width: `${Math.max(0.6, (editingRect.x2 - editingRect.x1) * 100)}%`,
              height: `${Math.max(0.6, (editingRect.y2 - editingRect.y1) * 100)}%`,
            }"
            title="Seret kotak untuk memindahkan, atau tarik titik sudut untuk ubah ukuran"
            @pointerdown="startBoxEditDrag($event, 'move')"
          >
            <span
              class="visual-edit-box__handle visual-edit-box__handle--nw"
              @pointerdown="startBoxEditDrag($event, 'nw')"
            ></span>
            <span
              class="visual-edit-box__handle visual-edit-box__handle--ne"
              @pointerdown="startBoxEditDrag($event, 'ne')"
            ></span>
            <span
              class="visual-edit-box__handle visual-edit-box__handle--sw"
              @pointerdown="startBoxEditDrag($event, 'sw')"
            ></span>
            <span
              class="visual-edit-box__handle visual-edit-box__handle--se"
              @pointerdown="startBoxEditDrag($event, 'se')"
            ></span>
          </div>

          <div
            v-if="selectedBox && !isDrawingMode"
            class="visual-spotlight-pin"
            :class="{ 'visual-spotlight-pin--pulse': highlightedTrackId === selectedBox.trackId }"
            :style="{
              left: `${(((editingRect || selectedBox.bbox).x1 + (editingRect || selectedBox.bbox).x2) / 2) * 100}%`,
              top: `${(editingRect || selectedBox.bbox).y1 * 100}%`,
            }"
            aria-hidden="true"
          >
            <span class="visual-spotlight-pin__badge mono">{{ selectedBox.trackId }}</span>
            <span class="visual-spotlight-pin__arrow"></span>
          </div>

          <div v-if="hoveredTrack && !isDrawingMode" class="visual-tooltip" role="status">
            <p class="visual-tooltip__id mono">
              {{ hoveredTrack.trackId }}
              <span v-if="hoveredTrack.isManual" class="visual-tooltip__badge">Manual</span>
            </p>
            <p v-if="hoveredTrack.potId" class="visual-tooltip__row">
              <span>Pot / Varietas:</span>
              <strong>
                {{ hoveredTrack.potId }}
                <template v-if="hoveredTrack.variety">
                  ({{ hoveredTrack.variety.charAt(0).toUpperCase() + hoveredTrack.variety.slice(1) }})
                </template>
              </strong>
            </p>
            <p class="visual-tooltip__row">
              <span>Fase:</span> <strong>{{ hoveredTrack.stage }}</strong>
            </p>
            <p v-if="!hoveredTrack.pendingSync" class="visual-tooltip__row tabular">
              <span>Indeks Kematangan (Iₘ):</span>
              <strong>{{ Number(hoveredTrack.maturityIndex ?? 0).toFixed(2) }}</strong>
            </p>
            <p
              v-if="!hoveredTrack.isAnomaly && !hoveredTrack.pendingSync"
              class="visual-tooltip__row tabular"
            >
              <span>Estimasi Panen (Iₘ ≥ {{ harvestTargetIndex }}):</span>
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
            <p v-else-if="hoveredTrack.pendingSync" class="visual-tooltip__row">
              <span>Status:</span> <strong>Tersimpan (menunggu sync GrabCut)</strong>
            </p>
            <p v-else class="visual-tooltip__row">
              <span>Status:</span> <strong>Anomali (dikecualikan dari estimasi)</strong>
            </p>
            <p v-if="hoveredTrack.pendingOverrideAction" class="visual-tooltip__row">
              <span>Koreksi:</span>
              <strong>{{ formatOverrideAction(hoveredTrack.pendingOverrideAction) }}</strong>
            </p>
            <p class="visual-tooltip__hint">Klik kotak untuk geser, ubah ukuran, atau hapus</p>
          </div>
        </div>

        <div v-if="selectedBox && !isDrawingMode" class="box-action-bar" role="region" aria-label="Aksi koreksi kotak terpilih">
          <div class="box-action-bar__info">
            <strong class="mono">{{ selectedBox.trackId }}</strong>
            <span>
              · {{ selectedBox.potId || 'Zona -' }}
              <template v-if="selectedBox.variety">({{ formatVarietyName(selectedBox.variety) }})</template>
              · <strong>{{ selectedBox.stage }}</strong>
            </span>
            <span v-if="isEditingBox" class="box-action-bar__hint">
              {{ hasBoxEdit ? '· Posisi diubah — klik Simpan Posisi Baru' : '· Mode edit aktif: seret kotak atau 4 titik sudutnya' }}
            </span>
          </div>
          <div class="box-action-bar__buttons">
            <button
              v-if="!isEditingBox"
              type="button"
              class="btn btn--secondary box-action-bar__btn"
              :disabled="isSavingOverride || isSavingManualBox"
              @click="enterBoxEditMode"
            >
              ✎ Edit Posisi / Ukuran
            </button>
            <template v-else>
              <button
                type="button"
                class="btn btn--primary box-action-bar__btn"
                :disabled="isSavingBoxEdit || !hasBoxEdit"
                @click="saveEditedBoxPosition"
              >
                {{ isSavingBoxEdit ? 'Menyimpan...' : '✓ Simpan Posisi Baru' }}
              </button>
              <button
                type="button"
                class="btn btn--secondary box-action-bar__btn"
                :disabled="isSavingBoxEdit"
                @click="resetBoxEdit"
              >
                Batal Edit
              </button>
            </template>
            <button
              v-if="selectedBox.isAnomaly"
              type="button"
              class="btn btn--primary box-action-bar__btn"
              :disabled="isSavingOverride"
              @click="applyBoxOverride(selectedBox, 'not_anomaly')"
            >
              ✓ Jadikan Cabai (Bukan Anomali)
            </button>
            <button
              v-else-if="!selectedBox.pendingSync"
              type="button"
              class="btn btn--secondary box-action-bar__btn"
              :disabled="isSavingOverride"
              @click="applyBoxOverride(selectedBox, 'mark_anomaly')"
            >
              ! Tandai Anomali
            </button>
            <template v-if="selectedBox.isManual && selectedBox.manualId">
              <button
                v-if="!sessionManualBoxes.some((mb) => String(mb.id) === String(selectedBox.manualId))"
                type="button"
                class="btn btn--danger-outline box-action-bar__btn"
                :disabled="isSavingOverride"
                @click="applyBoxOverride(selectedBox, 'delete')"
              >
                ✕ Hapus di Sesi Ini
              </button>
              <button
                type="button"
                class="btn btn--danger-outline box-action-bar__btn"
                :disabled="isSavingManualBox"
                @click="removeManualBox(selectedBox.manualId); selectBoxForEdit(null)"
              >
                {{
                  sessionManualBoxes.some((mb) => String(mb.id) === String(selectedBox.manualId))
                    ? '✕ Hapus Kotak Manual'
                    : '✕ Hapus Permanen (Semua Sesi)'
                }}
              </button>
            </template>
            <template v-else>
              <button
                type="button"
                class="btn btn--danger-outline box-action-bar__btn"
                :disabled="isSavingOverride"
                @click="applyBoxOverride(selectedBox, 'delete')"
              >
                ✕ Tutup / Hapus Kotak (Dipetik / Salah Deteksi)
              </button>
            </template>
            <button
              type="button"
              class="btn btn--secondary box-action-bar__btn"
              @click="selectBoxForEdit(null)"
            >
              Tutup
            </button>
          </div>
        </div>

        <div v-if="sessionOverrides.length" class="manual-chips">
          <p class="manual-chips__label">
            Riwayat Koreksi Deteksi Sesi Ini ({{ sessionOverrides.length }}):
          </p>
          <div class="manual-chips__list">
            <div v-for="ov in sessionOverrides" :key="ov.id" class="manual-chip">
              <span class="mono">{{ formatOverrideAction(ov.action) }}</span>
              <span class="manual-chip__meta">
                {{
                  ov.action === 'delete' && !overlayBoxes.some((b) => computeBoxIou(b.bbox, ov.bbox) >= 0.5)
                    ? '✓ Sudah dihapus'
                    : ov.note || 'Tersimpan'
                }}
              </span>
              <button
                type="button"
                class="manual-chip__del"
                :disabled="isSavingOverride"
                aria-label="Batalkan koreksi deteksi"
                @click="removeDetectionOverride(ov.id)"
              >
                ×
              </button>
            </div>
          </div>
        </div>

        <div v-if="activeSessionManualChips.length" class="manual-chips">
          <p class="manual-chips__label">
            Kotak Manual pada Sesi Ini ({{ activeSessionManualChips.length }}):
          </p>
          <div class="manual-chips__list">
            <div
              v-for="item in activeSessionManualChips"
              :key="item.manualId"
              class="manual-chip"
              @mouseenter="hoveredTrack = item"
              @mouseleave="hoveredTrack = null"
            >
              <span class="mono">{{ item.trackId }}</span>
              <span class="manual-chip__meta">
                {{
                  item.pendingSync
                    ? 'Menunggu sync'
                    : `${item.stage} · Iₘ ${Number(item.maturityIndex ?? 0).toFixed(1)}`
                }}
              </span>
              <button
                type="button"
                class="manual-chip__del"
                :disabled="isSavingManualBox"
                :aria-label="`Hapus kotak manual ${item.trackId}`"
                @click="removeManualBox(item.manualId)"
              >
                ×
              </button>
            </div>
          </div>
        </div>
      </div>
      <div v-else-if="report && selectedSession !== 'all'" class="state-box state-box--empty" role="status">
        <p class="state-box__title">Belum ada foto pada sesi ini</p>
        <p class="state-box__message">
          Belum ada hasil capture untuk <strong>{{ selectedSessionLabel }}</strong> pada tanggal
          <span class="mono">{{ selectedDate }}</span>.
        </p>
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
              <tr
                v-for="track in report.tracks"
                :key="track.trackId"
                :class="{ 'data-table__row--selected': selectedBox?.trackId === track.trackId }"
              >
                <td data-label="ID Objek" class="mono">
                  <button
                    type="button"
                    class="track-id-link mono"
                    :class="{ 'track-id-link--missing': !isTrackInActiveSession(track.trackId) }"
                    :title="
                      isTrackInActiveSession(track.trackId)
                        ? `Sorot kotak ${track.trackId} pada foto sesi aktif`
                        : `${track.trackId} tidak terdeteksi pada sesi aktif`
                    "
                    @click="focusTrackBox(track.trackId)"
                  >
                    {{ track.trackId }}
                  </button>
                </td>
                <td data-label="Posisi Spasial">{{ track.gridZone }}</td>
                <td data-label="Pengamatan Terakhir" class="tabular">{{ track.lastSeen }}</td>
                <td data-label="Fase Terkini">{{ track.currentStage }}</td>
              </tr>
            </tbody>
            <tbody v-else-if="report && activeTab === 'rate' && report.tracks?.length">
              <tr
                v-for="track in report.tracks"
                :key="track.trackId"
                :class="{ 'data-table__row--selected': selectedBox?.trackId === track.trackId }"
              >
                <td data-label="ID Objek" class="mono">
                  <button
                    type="button"
                    class="track-id-link mono"
                    :class="{ 'track-id-link--missing': !isTrackInActiveSession(track.trackId) }"
                    :title="
                      isTrackInActiveSession(track.trackId)
                        ? `Sorot kotak ${track.trackId} pada foto sesi aktif`
                        : `${track.trackId} tidak terdeteksi pada sesi aktif`
                    "
                    @click="focusTrackBox(track.trackId)"
                  >
                    {{ track.trackId }}
                  </button>
                </td>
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
  flex-wrap: wrap;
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
  cursor: pointer;
}

.toggle-pill--active {
  background: var(--color-core);
  border-color: var(--color-core);
  color: #ffffff;
}

.toggle-pill--manual.toggle-pill--active {
  background: #0891b2;
  border-color: #0891b2;
}

.toggle-pill:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.manual-feedback {
  margin: 0 0 10px;
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  font-size: 0.875rem;
  border: 1px solid var(--border-subtle);
}

.manual-feedback--info {
  background: rgba(8, 145, 178, 0.08);
  border-color: rgba(8, 145, 178, 0.35);
  color: var(--text-primary);
}

.manual-feedback--ok {
  background: rgba(22, 163, 74, 0.1);
  border-color: rgba(22, 163, 74, 0.35);
  color: var(--text-primary);
}

.manual-feedback--error {
  background: rgba(220, 38, 38, 0.1);
  border-color: rgba(220, 38, 38, 0.35);
  color: #b91c1c;
}

.visual-stage {
  position: relative;
  width: 100%;
  border-radius: var(--radius-sm);
  overflow: hidden;
  border: 1px solid var(--border-subtle);
  background: #111827;
}

.visual-stage--drawing {
  cursor: crosshair;
  touch-action: none;
  user-select: none;
  border-color: #0891b2;
}

.visual-stage__img {
  display: block;
  width: 100%;
  height: auto;
  pointer-events: none;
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

.visual-stage__box--disabled {
  pointer-events: none;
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
  pointer-events: none;
}

.visual-tooltip__id {
  margin: 0 0 4px;
  font-weight: 700;
  color: #86efac;
  display: flex;
  align-items: center;
  gap: 8px;
}

.visual-tooltip__badge {
  font-size: 0.72rem;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 999px;
  background: rgba(6, 182, 212, 0.24);
  color: #67e8f9;
}

.manual-chips {
  margin-top: 10px;
}

.manual-chips__label {
  margin: 0 0 6px;
  font-size: 0.8125rem;
  font-weight: 600;
  color: var(--text-secondary);
}

.manual-chips__list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.manual-chip {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 4px 10px;
  border-radius: var(--radius-sm);
  border: 1px dashed #0891b2;
  background: var(--bg-sidebar);
  font-size: 0.8125rem;
}

.manual-chip__meta {
  color: var(--text-secondary);
}

.manual-chip__del {
  border: none;
  background: transparent;
  color: #dc2626;
  font-size: 1rem;
  font-weight: 700;
  line-height: 1;
  cursor: pointer;
  padding: 0 2px;
}

.manual-chip__del:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.pot-zones-bar {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
  margin-bottom: 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-sidebar);
}

.pot-zones-bar__header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.pot-zones-bar__title-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: 0.875rem;
}

.pot-zones-bar__session {
  font-size: 0.8125rem;
  color: var(--text-secondary);
}

.pot-zones-bar__badge {
  font-size: 0.72rem;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 999px;
}

.pot-zones-bar__badge--custom {
  background: rgba(217, 119, 6, 0.16);
  color: #b45309;
  border: 1px solid rgba(217, 119, 6, 0.35);
}

.pot-zones-bar__badge--default {
  background: rgba(107, 114, 128, 0.12);
  color: var(--text-secondary);
  border: 1px solid var(--border-subtle);
}

.pot-zones-bar__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.pot-zones-bar__btn,
.pot-zones-bar__save {
  min-height: 34px;
  padding: 5px 12px;
  font-size: 0.8125rem;
}

.pot-zones-bar__items {
  display: grid;
  grid-template-columns: repeat(3, minmax(150px, 1fr));
  gap: 10px;
}

.pot-zones-bar__dividers {
  display: grid;
  grid-template-columns: repeat(2, minmax(180px, 1fr));
  gap: 12px;
  padding-top: 6px;
  border-top: 1px dashed var(--border-subtle);
}

.pot-divider-control {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 0.78rem;
  color: var(--text-secondary);
}

.pot-divider-control__label {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.pot-divider-control__slider {
  width: 100%;
  accent-color: var(--color-core);
  cursor: pointer;
}

.pot-zone-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 0.8125rem;
}

.pot-zone-item__head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
}

.pot-zone-item__range {
  font-size: 0.75rem;
  color: var(--text-secondary);
}

.pot-zone-item__select {
  min-height: 34px;
  padding: 4px 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-page);
  color: var(--text-primary);
  font-size: 0.8125rem;
  font-weight: 600;
}

.pot-zone-badges {
  position: absolute;
  top: 8px;
  left: 0;
  right: 0;
  pointer-events: none;
}

.pot-zone-badge {
  position: absolute;
  top: 0;
  display: flex;
  justify-content: center;
}

.pot-zone-badge__pill {
  background: rgba(17, 24, 39, 0.76);
  color: #f9fafb;
  font-size: 0.75rem;
  font-weight: 700;
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.22);
}

.toggle-pill--sync {
  border-color: #0284c7;
  color: #0369a1;
  background: rgba(2, 132, 199, 0.08);
  font-weight: 700;
}

.toggle-pill--sync:hover:not(:disabled) {
  background: #0284c7;
  color: #ffffff;
}

.visual-tooltip__hint {
  margin: 6px 0 0;
  padding-top: 5px;
  border-top: 1px solid rgba(255, 255, 255, 0.16);
  font-size: 0.72rem;
  color: #93c5fd;
}

.box-action-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 10px;
  padding: 10px 14px;
  border-radius: var(--radius-sm);
  border: 1px solid #38bdf8;
  background: rgba(14, 165, 233, 0.08);
}

.box-action-bar__info {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 0.85rem;
}

.box-action-bar__buttons {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.box-action-bar__btn {
  min-height: 34px;
  padding: 5px 12px;
  font-size: 0.8125rem;
}

.btn--danger-outline {
  border: 1px solid #dc2626;
  background: transparent;
  color: #dc2626;
  border-radius: var(--radius-sm);
  font-weight: 600;
  cursor: pointer;
}

.btn--danger-outline:hover:not(:disabled) {
  background: #dc2626;
  color: #ffffff;
}

@media (max-width: 640px) {
  .pot-zones-bar__items,
  .pot-zones-bar__dividers {
    grid-template-columns: 1fr;
  }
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

.data-table__row--selected {
  background: rgba(56, 189, 248, 0.12);
}

.track-id-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid rgba(14, 165, 233, 0.4);
  background: rgba(14, 165, 233, 0.1);
  color: #0369a1;
  font-size: 0.875rem;
  font-weight: 700;
  cursor: pointer;
  transition:
    background-color 0.15s ease,
    border-color 0.15s ease,
    transform 0.1s ease;
}

.track-id-link:hover {
  background: rgba(14, 165, 233, 0.2);
  border-color: #0284c7;
  transform: translateY(-1px);
}

.track-id-link--missing {
  border-color: var(--border-subtle);
  background: var(--bg-subtle);
  color: var(--text-secondary);
}

.visual-spotlight-pin {
  position: absolute;
  transform: translate(-50%, calc(-100% - 8px));
  display: flex;
  flex-direction: column;
  align-items: center;
  pointer-events: none;
  z-index: 8;
}

.visual-edit-box {
  position: absolute;
  border: 2px solid #38bdf8;
  background: rgba(56, 189, 248, 0.22);
  box-shadow: 0 0 0 1px rgba(15, 23, 42, 0.45);
  cursor: move;
  z-index: 7;
  touch-action: none;
  box-sizing: border-box;
}

.visual-edit-box__handle {
  position: absolute;
  width: 10px;
  height: 10px;
  background: #ffffff;
  border: 2px solid #0284c7;
  border-radius: 2px;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.4);
  z-index: 9;
}

.visual-edit-box__handle--nw {
  top: -6px;
  left: -6px;
  cursor: nwse-resize;
}

.visual-edit-box__handle--ne {
  top: -6px;
  right: -6px;
  cursor: nesw-resize;
}

.visual-edit-box__handle--sw {
  bottom: -6px;
  left: -6px;
  cursor: nesw-resize;
}

.visual-edit-box__handle--se {
  bottom: -6px;
  right: -6px;
  cursor: nwse-resize;
}

.box-action-bar__hint {
  font-size: 0.82rem;
  color: #0369a1;
  font-weight: 500;
}

.visual-spotlight-pin__badge {
  padding: 3px 9px;
  border-radius: 999px;
  background: #0284c7;
  color: #ffffff;
  font-size: 0.78rem;
  font-weight: 700;
  letter-spacing: 0.02em;
  box-shadow: 0 4px 12px rgba(2, 132, 199, 0.45);
  border: 1.5px solid #e0f2fe;
  white-space: nowrap;
}

.visual-spotlight-pin__arrow {
  width: 0;
  height: 0;
  border-left: 6px solid transparent;
  border-right: 6px solid transparent;
  border-top: 7px solid #0284c7;
}

.visual-spotlight-pin--pulse .visual-spotlight-pin__badge {
  animation: spotlight-bounce 0.85s ease-in-out 4;
}

@keyframes spotlight-bounce {
  0%,
  100% {
    transform: translateY(0);
    box-shadow: 0 0 0 0 rgba(56, 189, 248, 0.75);
  }
  50% {
    transform: translateY(-5px);
    box-shadow: 0 0 0 8px rgba(56, 189, 248, 0);
  }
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
