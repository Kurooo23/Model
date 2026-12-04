const WITA_OFFSET_MS = 8 * 60 * 60 * 1000

/**
 * Mengembalikan tanggal hari ini dalam zona waktu WITA (UTC+8) format YYYY-MM-DD.
 * Konsisten dengan penamaan folder capture di backend dan parser waktu di worker Python.
 */
export function getWitaDateString(ms = Date.now()) {
  return new Date(ms + WITA_OFFSET_MS).toISOString().slice(0, 10)
}

export function formatWitaTime(date = new Date()) {
  const clock = date.toLocaleTimeString('id-ID', {
    timeZone: 'Asia/Makassar',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  })
  return `${clock} WITA`
}

