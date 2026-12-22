import React, { useCallback, useEffect, useState } from 'react'
import Icon from '../components/Icon.jsx'
import { apiGet, formatDate } from '../api.js'

export default function ExcelReports() {
  const [reports, setReports] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      setError('')
      const res = await apiGet('/reports')
      setReports(res.reports || [])
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  return (
    <div className="content-inner">
      <div className="page-head">
        <div>
          <h1>Excel Reports</h1>
          <p>Download complete verification reports (existing 7 sheets + rule-based comparison & discrepancy sheets).</p>
        </div>
        <div className="page-actions">
          <button className="btn" onClick={load}><Icon name="refresh" size={15} /> Refresh</button>
        </div>
      </div>

      {error && <div className="banner banner-error"><Icon name="discrepancy" size={16} /> {error}</div>}

      <div className="card">
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Report File</th>
                <th>Batch</th>
                <th>Country</th>
                <th>Size</th>
                <th>Generated</th>
                <th>Download</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={6} className="muted">Loading…</td></tr>
              ) : reports.length === 0 ? (
                <tr><td colSpan={6} className="muted">No reports generated yet. Process a batch to create one.</td></tr>
              ) : reports.map((r) => (
                <tr key={r.id}>
                  <td className="cell-strong cell-wrap">
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                      <Icon name="reports" size={16} /> {r.file_name}
                    </span>
                  </td>
                  <td>{r.batch_name || (r.batch_id ? `Batch #${r.batch_id}` : '—')}</td>
                  <td>{r.country || '—'}</td>
                  <td>{r.size_kb} KB</td>
                  <td className="muted">{formatDate(r.created_at)}</td>
                  <td>
                    {r.exists ? (
                      <a className="btn btn-sm btn-green" href={r.download_url}>
                        <Icon name="download" size={14} /> Download Excel
                      </a>
                    ) : (
                      <span className="badge badge-red">File missing</span>
                    )}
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
