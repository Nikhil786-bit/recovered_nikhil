import React, { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Icon from '../components/Icon.jsx'
import { apiGet, apiSend, formatDate, statusClass, statusLabel } from '../api.js'

export default function DocumentHistory() {
  const [batches, setBatches] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [busyId, setBusyId] = useState(null)

  const load = useCallback(async () => {
    try {
      setError('')
      const data = await apiGet('/batches?limit=200')
      setBatches(data.batches || [])
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  useEffect(() => {
    const anyProcessing = batches.some((b) => b.status === 'processing')
    if (!anyProcessing) return
    const t = setInterval(load, 3000)
    return () => clearInterval(t)
  }, [batches, load])

  const processBatch = async (id) => {
    setBusyId(id)
    try {
      await apiSend(`/batches/${id}/process`, 'POST')
      await load()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="content-inner">
      <div className="page-head">
        <div>
          <h1>Document History</h1>
          <p>All uploaded and imported batches with processing status and reports.</p>
        </div>
        <div className="page-actions">
          <Link to="/upload" className="btn btn-primary"><Icon name="upload" size={16} /> Upload Documents</Link>
          <button className="btn" onClick={load} disabled={loading}><Icon name="refresh" size={15} /> Refresh</button>
        </div>
      </div>

      {error && <div className="banner banner-error"><Icon name="discrepancy" size={16} /> {error}</div>}

      <div className="card">
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>Batch</th>
                <th>Country</th>
                <th>Source</th>
                <th>Status</th>
                <th>Progress</th>
                <th>Created</th>
                <th>Completed</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={9} className="muted">Loading…</td></tr>
              ) : batches.length === 0 ? (
                <tr><td colSpan={9} className="muted">No batches yet. Upload documents to get started.</td></tr>
              ) : batches.map((b) => (
                <tr key={b.id}>
                  <td className="cell-mono">#{b.id}</td>
                  <td className="cell-strong cell-wrap">{b.name}</td>
                  <td>{b.country || '—'}</td>
                  <td><span className="badge badge-grey">{b.source}</span></td>
                  <td><span className={statusClass(b.status)}>{statusLabel(b.status)}</span></td>
                  <td>
                    <div>{b.processing_progress?.pages_processed || 0}/{b.processing_progress?.total_pages || 0} pages · {b.processing_progress?.percentage || 0}%</div>
                    <div className="card-sub">{b.processed_documents}/{b.total_documents} documents</div>
                  </td>
                  <td className="muted">{formatDate(b.created_at)}</td>
                  <td className="muted">{formatDate(b.completed_at)}</td>
                  <td>
                    <div className="page-actions">
                      <Link to={`/extraction?batch=${b.id}`} className="btn btn-sm">
                        <Icon name="extraction" size={14} /> Results
                      </Link>
                      {b.report_id && (
                        <a className="btn btn-sm btn-green" href={`/api/reports/${b.report_id}/download`}>
                          <Icon name="download" size={14} /> Excel
                        </a>
                      )}
                      {(b.status === 'uploaded' || b.status === 'failed' || b.status === 'processing') && (
                        <button
                          className="btn btn-sm"
                          disabled={busyId === b.id || b.status === 'processing'}
                          onClick={() => processBatch(b.id)}
                        >
                          <Icon name="play" size={13} /> {b.status === 'processing' ? 'Processing' : 'Process'}
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
