import React, { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Icon from '../components/Icon.jsx'
import { apiGet, apiSend, formatDate, statusClass, statusLabel } from '../api.js'

const CARDS = [
  { key: 'total_documents', label: 'Total Documents', icon: 'extraction', tone: 'blue', foot: 'All uploaded & imported' },
  { key: 'processed_documents', label: 'Processed Documents', icon: 'check', tone: 'green', foot: 'OCR + extraction done' },
  { key: 'verified_documents', label: 'Verified Documents', icon: 'comparison', tone: 'green', foot: 'No discrepancies' },
  { key: 'pending_documents', label: 'Pending Documents', icon: 'history', tone: 'amber', foot: 'Waiting for processing' },
  { key: 'mismatched_documents', label: 'Mismatched Documents', icon: 'discrepancy', tone: 'red', foot: 'Field mismatch found' },
  { key: 'missing_fields', label: 'Missing Fields', icon: 'file', tone: 'red', foot: 'Expected field missing' },
]

export default function Dashboard() {
  const [data, setData] = useState(null)
  const [info, setInfo] = useState(null)
  const [error, setError] = useState('')
  const [syncing, setSyncing] = useState(false)
  const [loading, setLoading] = useState(true)

  const load = useCallback(async () => {
    try {
      const [d, i] = await Promise.all([apiGet('/dashboard'), apiGet('/system/info')])
      setData(d)
      setInfo(i)
      setError('')
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  useEffect(() => {
    if (info?.legacy_sync_status === 'running') {
      const t = setInterval(load, 3000)
      return () => clearInterval(t)
    }
  }, [info?.legacy_sync_status, load])

  const triggerSync = async () => {
    setSyncing(true)
    try {
      await apiSend('/sync-existing?force=false', 'POST')
      await load()
    } catch (e) {
      setError(e.message)
    } finally {
      setSyncing(false)
    }
  }

  const cards = data?.cards || {}
  const comparisons = data?.comparisons || {}
  const countryBreakdown = data?.country_breakdown || []
  const maxCountry = Math.max(1, ...countryBreakdown.map((c) => c.count))
  const syncRunning = info?.legacy_sync_status === 'running'

  return (
    <div className="content-inner">
      <div className="page-head">
        <div>
          <div className="page-eyebrow">ARGUS</div>
          <h1>AI-Based Document Verification</h1>
          <p>Intelligent Document Extraction, Cross-Verification &amp; Automation</p>
        </div>
        <div className="page-actions">
          <Link to="/upload" className="btn btn-primary">
            <Icon name="upload" size={16} /> Upload Documents
          </Link>
          <button className="btn" onClick={load} disabled={loading}>
            <Icon name="refresh" size={15} /> Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="banner banner-error">
          <Icon name="discrepancy" size={16} /> {error}
        </div>
      )}

      {syncRunning && (
        <div className="banner banner-info">
          <Icon name="refresh" size={16} />
          Importing existing OCR data from <span className="cell-mono">output_pagewise</span>… counts will refresh automatically.
        </div>
      )}

      {!syncRunning && data && (cards.total_documents || 0) === 0 && (
        <div className="banner banner-warn">
          <Icon name="history" size={16} />
          No documents yet. Upload documents or import existing OCR output.
          <button className="btn btn-sm" onClick={triggerSync} disabled={syncing}>
            {syncing ? 'Starting…' : 'Import Existing OCR Data'}
          </button>
        </div>
      )}

      <div className="stats-grid">
        {CARDS.map((c) => (
          <div className="stat-card" key={c.key}>
            <div className="stat-top">
              <span className="stat-label">{c.label}</span>
              <span className={`stat-icon tone-${c.tone}`}>
                <Icon name={c.icon} size={19} />
              </span>
            </div>
            <div>
              <div className="stat-value">{cards[c.key] ?? 0}</div>
            </div>
            <div className="stat-foot">{c.foot}</div>
          </div>
        ))}
      </div>

      <div className="grid-2">
        <div className="stack">
          <div className="card">
            <div className="card-title">
              Comparison Overview
            </div>
            <div className="chip-row">
              <span className="chip">Total checks <strong>{comparisons.total ?? 0}</strong></span>
              <span className="chip">Matches <strong>{comparisons.matches ?? 0}</strong></span>
              <span className="chip">Mismatches <strong>{comparisons.mismatches ?? 0}</strong></span>
              <span className="chip">Missing <strong>{comparisons.missing ?? 0}</strong></span>
              <span className="chip">Needs review <strong>{comparisons.needs_review ?? 0}</strong></span>
              <span className="chip">Not applicable <strong>{comparisons.not_applicable ?? 0}</strong></span>
            </div>
          </div>

          <div className="card">
            <div className="card-title">
              Recent Batches
              <Link to="/history" className="btn-link">View all →</Link>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Batch</th>
                    <th>Country</th>
                    <th>Status</th>
                    <th>Progress</th>
                    <th>Created</th>
                  </tr>
                </thead>
                <tbody>
                  {(data?.recent_batches || []).length === 0 ? (
                    <tr><td colSpan={5} className="muted">No batches yet.</td></tr>
                  ) : data.recent_batches.map((b) => (
                    <tr key={b.id}>
                      <td className="cell-strong">
                        <Link to={`/extraction?batch=${b.id}`}>{b.name}</Link>
                      </td>
                      <td>{b.country}</td>
                      <td><span className={statusClass(b.status)}>{statusLabel(b.status)}</span></td>
                      <td>
                        {b.processing_progress?.pages_processed || 0}/{b.processing_progress?.total_pages || 0} pages · {b.processing_progress?.percentage || 0}%
                      </td>
                      <td className="muted">{formatDate(b.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <div className="stack">
          <div className="card">
            <div className="card-title">Documents by Country</div>
            {countryBreakdown.length === 0 ? (
              <div className="empty-state">No document data yet.</div>
            ) : countryBreakdown.map((c) => (
              <div className="bar-row" key={c.country}>
                <span className="bar-label">{c.country}</span>
                <span className="bar-track">
                  <span className="bar-fill" style={{ width: `${(c.count / maxCountry) * 100}%` }} />
                </span>
                <span className="bar-value">{c.count}</span>
              </div>
            ))}
          </div>

          <div className="card">
            <div className="card-title">
              Recent Activity
              <Link to="/logs" className="btn-link">All logs →</Link>
            </div>
            <div className="activity-list">
              {(data?.recent_activity || []).length === 0 ? (
                <div className="empty-state">No activity logged yet.</div>
              ) : data.recent_activity.map((log) => (
                <div className="activity-item" key={log.id}>
                  <span className={`activity-dot ${log.level === 'ERROR' ? 'error' : log.level === 'WARNING' ? 'warn' : ''}`} />
                  <div>
                    <div className="activity-text">{log.message}</div>
                    <div className="activity-time">{log.event} · {formatDate(log.created_at)}</div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
