const rawApiBase = (import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/+$/, '')

export function buildApiUrl(path) {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  if (rawApiBase) {
    return `${rawApiBase}${normalizedPath}`
  }
  return `/api${normalizedPath}`
}

export function buildWsUrl() {
  const token = (import.meta.env.VITE_CCTV_TOKEN ?? '').trim()
  const explicitWs = (import.meta.env.VITE_CCTV_WS_URL || '').trim()

  let baseWsUrl
  if (explicitWs) {
    baseWsUrl = explicitWs
  } else if (rawApiBase) {
    const apiUrl = new URL(rawApiBase, location.origin)
    const wsProtocol = apiUrl.protocol === 'https:' ? 'wss:' : 'ws:'
    baseWsUrl = `${wsProtocol}//${apiUrl.host}/stream`
  } else {
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
    baseWsUrl = `${scheme}://${location.host}/cctv-stream`
  }

  const streamUrl = new URL(baseWsUrl, location.origin)
  if (token) {
    streamUrl.searchParams.set('token', token)
  }

  return {
    wsUrl: streamUrl.toString(),
    displayEndpoint: `${streamUrl.protocol}//${streamUrl.host}${streamUrl.pathname}`,
    hasToken: Boolean(token),
  }
}

export function getBackendLabel() {
  return rawApiBase || 'proxy /api (target VITE_PROXY_TARGET atau localhost:3000)'
}

