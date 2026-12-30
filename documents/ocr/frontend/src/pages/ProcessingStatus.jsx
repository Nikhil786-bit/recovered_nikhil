import React, { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Icon from '../components/Icon.jsx'
import { apiGet, apiSend, formatDate, statusClass, statusLabel } from '../api.js'

export default function ProcessingStatus() {
  const [batches, setBatches] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [retrying, setRetrying] = useState(null)

  const load = useCallback(async () => {
    try {
      const response = await apiGet('/batches?limit=200')
      setBatches(response.batches || [])
      setError('')
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])
  useEffect(() => {
    const active = batches.some((batch) => ['uploaded', 'processing'].includes(batch.status))
    if (!active) return
    const timer = setInterval(load, 2500)
    return () => clearInterval(timer)
  }, [batches, load])

  const retry = async (batchId) => {
    setRetrying(batchId)
    try {
      await apiSend(`/batches/${batchId}/process`, 'POST')
      await load()
    } catch (err) {
      setError(err.message)
    } finally {
      setRetrying(null)
    }
  }

  return (
    <div className="content-inner">
      <div className="page-head">
        <div>
          <h1>Document Processing</h1>
          <p>Live page-level OCR progress, extraction status, failures and report readiness.</p>
        </div>
        <button className="btn" onClick={load}><Icon name="refresh" size={15} /> Refresh</button>
      </div>
      {error && <div className="banner banner-error"><Icon name="discrepancy" size={16} /> {error}</div>}
      {loading ? <div className="card"><div className="empty-state">Loading processing status…</div></div> : (
        <div className="stack">
          {batches.length === 0 ? <div className="card"><div className="empty-state">No processing batches found.</div></div> : batches.map((batch) => {
            const progress = batch.processing_progress || {}
            return (
              <div className="card" key={batch.id}>
                <div className="card-title">
                  <span>#{batch.id} · {batch.name}</span>
                  <span className={statusClass(progress.status || batch.status)}>{statusLabel(progress.status || batch.status)}</span>
                </div>
                <div className="chip-row" style={{ marginBottom: 12 }}>
                  <span className="chip">{progress.ocr_model || 'PaddleOCR-VL'}</span>
                  <span className="chip">{progress.pages_processed || 0}/{progress.total_pages || 0} pages</span>
                  <span className="chip">{progress.successful_pages || 0} successful</span>
                  <span className="chip">{progress.failed_pages || 0} failed</span>
                  <span className="chip">{progress.processing_time_seconds || 0}s</span>
                </div>
                <div className="progress-bar"><div className="progress-fill" style={{ width: `${progress.percentage || 0}%` }} /></div>
                <div className="page-actions" style={{ marginTop: 12 }}>
                  <Link className="btn btn-sm" to={`/extraction?batch=${batch.id}`}>Extraction Results</Link>
                  {batch.report_id && <a className="btn btn-sm btn-green" href={`/api/reports/${batch.report_id}/download`}><Icon name="download" size={14} /> Download Excel</a>}
                  {batch.status === 'failed' && <button className="btn btn-sm" onClick={() => retry(batch.id)} disabled={retrying === batch.id}><Icon name="refresh" size={14} /> {retrying === batch.id ? 'Retrying…' : 'Retry'}</button>}
                  <span className="card-sub">{formatDate(batch.created_at)}</span>
                </div>
                {(progress.documents || []).map((doc) => (
                  <div key={doc.document_id} style={{ marginTop: 14 }}>
                    <div className="card-title" style={{ marginBottom: 6 }}>
                      <span>{doc.file_name}</span>
                      <span className={statusClass(doc.status)}>{statusLabel(doc.status)}</span>
                    </div>
                    <div className="card-sub">
                      {doc.pages_processed}/{doc.total_pages} pages · {doc.successful_pages} successful · {doc.failed_pages} failed · {doc.processing_time_seconds}s
                    </div>
                    {(doc.error_message || doc.errors?.length > 0) && (
                      <div style={{ color: 'var(--red)', fontSize: 12, marginTop: 5 }}>
                        {doc.error_message || doc.errors.map((page) => `Page ${page.page}: ${page.error}`).join('; ')}
                      </div>
                    )}
                  </div>
                ))}
                {batch.error_message && <div className="banner banner-error" style={{ marginTop: 12, marginBottom: 0 }}>{batch.error_message}</div>}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
