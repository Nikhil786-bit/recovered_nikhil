import React, { useCallback, useEffect, useMemo, useState } from 'react'
import Icon from '../components/Icon.jsx'
import { apiGet, formatDate, statusClass } from '../api.js'

const LEVELS = ['ALL', 'INFO', 'WARNING', 'ERROR']

export default function SystemLogs() {
  const [logs, setLogs] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [level, setLevel] = useState('ALL')
  const [search, setSearch] = useState('')

  const load = useCallback(async () => {
    try {
      setError('')
      const res = await apiGet('/logs?limit=400')
      setLogs(res.logs || [])
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    return logs.filter((l) => {
      if (level !== 'ALL' && l.level !== level) return false
      if (!q) return true
      return `${l.event} ${l.message} ${l.details}`.toLowerCase().includes(q)
    })
  }, [logs, level, search])

  return (
    <div className="content-inner">
      <div className="page-head">
        <div>
          <h1>System Logs</h1>
          <p>Processing events, uploads, OCR runs and errors.</p>
        </div>
        <div className="page-actions">
          <button className="btn" onClick={load}><Icon name="refresh" size={15} /> Refresh</button>
        </div>
      </div>

      {error && <div className="banner banner-error"><Icon name="discrepancy" size={16} /> {error}</div>}

      <div className="card">
        <div className="filter-bar">
          <div className="field" style={{ flex: 1, minWidth: 240 }}>
            <label>Search</label>
            <input
              className="input"
              placeholder="Search event, message…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <div className="tabs" style={{ marginBottom: 0 }}>
            {LEVELS.map((l) => (
              <button
                key={l}
                className={`tab${level === l ? ' active' : ''}`}
                onClick={() => setLevel(l)}
              >
                {l}
              </button>
            ))}
          </div>
        </div>

        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Time</th>
                <th>Level</th>
                <th>Event</th>
                <th>Message</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={4} className="muted">Loading…</td></tr>
              ) : filtered.length === 0 ? (
                <tr><td colSpan={4} className="muted">No logs found.</td></tr>
              ) : filtered.map((log) => (
                <tr key={log.id}>
                  <td className="muted" style={{ whiteSpace: 'nowrap' }}>{formatDate(log.created_at)}</td>
                  <td><span className={statusClass(log.level === 'ERROR' ? 'FAILED' : log.level === 'WARNING' ? 'NEEDS_REVIEW' : 'COMPLETED')}>{log.level}</span></td>
                  <td className="cell-mono">{log.event}</td>
                  <td className="cell-wrap">
                    {log.message}
                    {log.details && (
                      <details style={{ marginTop: 4 }}>
                        <summary style={{ cursor: 'pointer', fontSize: 11.5, color: 'var(--text-muted)' }}>details</summary>
                        <pre className="raw-text" style={{ marginTop: 6 }}>{log.details}</pre>
                      </details>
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
