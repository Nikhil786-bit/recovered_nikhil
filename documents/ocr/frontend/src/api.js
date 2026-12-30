const API = '/api'

async function doFetch(url, options) {
  try {
    return await fetch(url, options)
  } catch (e) {
    throw new Error(
      'Cannot reach the backend server. Make sure it is running (uvicorn backend.main:app) and try again.',
    )
  }
}

export async function apiGet(path) {
  const res = await doFetch(API + path)
  if (!res.ok) {
    let detail = `Request failed (${res.status})`
    try {
      const data = await res.json()
      if (data.detail) detail = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)
    } catch (e) { /* ignore */ }
    throw new Error(detail)
  }
  return res.json()
}

export async function apiSend(path, method, body) {
  const res = await doFetch(API + path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (!res.ok) {
    let detail = `Request failed (${res.status})`
    try {
      const data = await res.json()
      if (data.detail) detail = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)
    } catch (e) { /* ignore */ }
    throw new Error(detail)
  }
  return res.json()
}

export async function apiUploadForm(path, formData) {
  const res = await doFetch(API + path, { method: 'POST', body: formData })
  if (!res.ok) {
    let detail = `Upload failed (${res.status})`
    try {
      const data = await res.json()
      if (data.detail) detail = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)
    } catch (e) { /* ignore */ }
    throw new Error(detail)
  }
  return res.json()
}

export async function apiDownload(path, method, body) {
  const res = await doFetch(API + path, {
    method,
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (!res.ok) {
    let detail = `Download failed (${res.status})`
    try {
      const data = await res.json()
      if (data.detail) detail = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)
    } catch (e) { /* ignore */ }
    throw new Error(detail)
  }
  return res.blob()
}

export function formatDate(iso) {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString(undefined, {
    year: 'numeric', month: 'short', day: '2-digit',
    hour: '2-digit', minute: '2-digit',
  })
}

export function statusClass(status) {
  const s = String(status || '').toUpperCase()
  if (['MATCH', 'VERIFIED', 'FOUND', 'COMPLETED', 'SUCCESS', 'VERIFICATION COMPLETED'].includes(s)) return 'badge badge-green'
  if (['MISMATCH', 'FAILED', 'ERROR'].includes(s)) return 'badge badge-red'
  if (['MISSING'].includes(s)) return 'badge badge-orange'
  if (['NEEDS_REVIEW', 'MANUAL_REVIEW', 'PENDING', 'UPLOADED', 'QUEUED', 'PROCESSING', 'DISCREPANCY', 'EXTRACTION COMPLETED'].includes(s)) return 'badge badge-amber'
  if (['NOT_APPLICABLE', 'NOT_AVAILABLE', 'NOT COMPARABLE'].includes(s)) return 'badge badge-grey'
  if (['PROCESSED'].includes(s)) return 'badge badge-blue'
  return 'badge badge-grey'
}

export function statusLabel(status) {
  return String(status || '')
    .replace(/_/g, ' ')
    .toLowerCase()
    .replace(/\b\w/g, (c) => c.toUpperCase())
}

export const COUNTRIES = ['China', 'Hong Kong', 'Indonesia', 'Japan', 'Thailand']
