import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import Icon from '../components/Icon.jsx'
import { apiGet, statusClass, statusLabel } from '../api.js'

const TABS = [
  { key: 'ALL', label: 'All Issues' },
  { key: 'MISMATCH', label: 'Mismatch' },
  { key: 'MISSING', label: 'Missing' },
  { key: 'NEEDS_REVIEW', label: 'Needs Review' },
]

export default function DiscrepancyReport() {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [tab, setTab] = useState('ALL')

  const load = useCallback(async () => {
    try {
      setError('')
      const res = await apiGet('/discrepancies')
      setData(res)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const issues = data?.issues || []
  const counts = data?.counts || {}
  const filtered = useMemo(
    () => (tab === 'ALL' ? issues : issues.filter((i) => i.status === tab)),
    [issues, tab],
  )

  const renderDetails = (row) => {
    const entries = (row.documents || []).filter((d) => d.status === 'FOUND' || d.status === 'MISSING')
    if (entries.length === 0) return <span className="muted">—</span>
    return (
      <div>
        {entries.map((d) => (
          <div key={`${row.id}-${d.document_id}`} style={{ fontSize: 12.5, marginBottom: 2 }}>
            <strong>{d.document_name}</strong>:{' '}
            {d.status === 'MISSING'
              ? <span style={{ color: 'var(--red)' }}>missing</span>
              : <span>{d.value || '—'}</span>}
          </div>
        ))}
      </div>
    )
  }

  return (
    <div className="content-inner">
      <div className="page-head">
        <div>
          <h1>Discrepancy Report</h1>
          <p>Fields that are mismatched, missing, or need manual review.</p>
        </div>
        <div className="page-actions">
          <button className="btn" onClick={load}><Icon name="refresh" size={15} /> Refresh</button>
        </div>
      </div>

      {error && <div className="banner banner-error"><Icon name="discrepancy" size={16} /> {error}</div>}

      <div className="stats-grid">
        <div className="stat-card">
          <div className="stat-top">
            <span className="stat-label">Mismatches</span>
            <span className="stat-icon tone-red"><Icon name="comparison" size={18} /></span>
          </div>
          <div className="stat-value">{counts.mismatch ?? 0}</div>
        </div>
        <div className="stat-card">
          <div className="stat-top">
            <span className="stat-label">Missing Fields</span>
            <span className="stat-icon tone-amber"><Icon name="file" size={18} /></span>
          </div>
          <div className="stat-value">{counts.missing ?? 0}</div>
        </div>
        <div className="stat-card">
          <div className="stat-top">
            <span className="stat-label">Needs Review</span>
            <span className="stat-icon tone-blue"><Icon name="eye" size={18} /></span>
          </div>
          <div className="stat-value">{counts.needs_review ?? 0}</div>
        </div>
      </div>

      <div className="card">
        <div className="tabs">
          {TABS.map((t) => (
            <button
              key={t.key}
              className={`tab${tab === t.key ? ' active' : ''}`}
              onClick={() => setTab(t.key)}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Batch</th>
                <th>Field</th>
                <th>Status</th>
                <th>Document Values</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={5} className="muted">Loading…</td></tr>
              ) : filtered.length === 0 ? (
                <tr><td colSpan={5} className="muted">No discrepancies found.</td></tr>
              ) : filtered.map((row) => (
                <tr key={row.id}>
                  <td>
                    <div className="cell-strong">{row.batch_name || `Batch #${row.batch_id}`}</div>
                    <div className="muted" style={{ fontSize: 11.5 }}>{row.batch_country || row.country}</div>
                  </td>
                  <td className="cell-strong">{row.field_label || row.field_name}</td>
                  <td><span className={statusClass(row.status)}>{statusLabel(row.status)}</span></td>
                  <td className="cell-wrap">{renderDetails(row)}</td>
                  <td>
                    <Link to={`/comparison?batch=${row.batch_id}`} className="btn btn-sm">
                      <Icon name="eye" size={14} /> View
                    </Link>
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
