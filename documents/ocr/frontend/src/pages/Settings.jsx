import React, { useCallback, useEffect, useState } from 'react'
import Icon from '../components/Icon.jsx'
import { apiGet, apiSend, COUNTRIES, statusLabel } from '../api.js'

const EDITABLE = [
  { key: 'company_name', label: 'Company Name', type: 'text' },
  { key: 'customer_label', label: 'Customer / App Label', type: 'text' },
  { key: 'default_country', label: 'Default Country', type: 'country' },
  { key: 'ocr_pipeline_version', label: 'OCR Pipeline Version', type: 'text' },
  { key: 'ocr_dpi', label: 'OCR DPI', type: 'number' },
  { key: 'ocr_device', label: 'OCR Device (e.g. gpu:0)', type: 'text' },
  { key: 'auto_seed_existing', label: 'Auto Import Existing OCR Data', type: 'bool' },
]

export default function Settings() {
  const [form, setForm] = useState({})
  const [system, setSystem] = useState(null)
  const [info, setInfo] = useState(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')

  const load = useCallback(async () => {
    try {
      setError('')
      const [s, i] = await Promise.all([apiGet('/settings'), apiGet('/system/info')])
      setForm(s.settings || {})
      setSystem(s.system || null)
      setInfo(i)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const save = async (e) => {
    e.preventDefault()
    setSaving(true)
    setError('')
    setMessage('')
    try {
      await apiSend('/settings', 'PUT', form)
      setMessage('Settings saved.')
      await load()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const syncExisting = async () => {
    if (!window.confirm('Re-import all existing output_pagewise documents into the database? This replaces previously imported legacy batches.')) {
      return
    }
    try {
      setError('')
      setMessage('')
      await apiSend('/sync-existing?force=true', 'POST')
      setMessage('Existing OCR data import started in the background. Check Dashboard / System Logs for progress.')
      await load()
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <div className="content-inner">
      <div className="page-head">
        <div>
          <h1>Settings</h1>
          <p>Application preferences and backend environment details.</p>
        </div>
      </div>

      {error && <div className="banner banner-error"><Icon name="discrepancy" size={16} /> {error}</div>}
      {message && <div className="banner banner-success"><Icon name="check" size={16} /> {message}</div>}

      <div className="grid-2-equal">
        <div className="card">
          <div className="card-title">Application Settings</div>
          {loading ? (
            <div className="empty-state">Loading…</div>
          ) : (
            <form onSubmit={save}>
              <div className="stack" style={{ gap: 12 }}>
                {EDITABLE.map((item) => (
                  <div className="field" key={item.key}>
                    <label htmlFor={item.key}>{item.label}</label>
                    {item.type === 'country' ? (
                      <select
                        id={item.key}
                        className="input"
                        value={form[item.key] || ''}
                        onChange={(e) => setForm({ ...form, [item.key]: e.target.value })}
                      >
                        {COUNTRIES.map((c) => <option key={c} value={c}>{c}</option>)}
                      </select>
                    ) : item.type === 'bool' ? (
                      <select
                        id={item.key}
                        className="input"
                        value={String(form[item.key] || 'true')}
                        onChange={(e) => setForm({ ...form, [item.key]: e.target.value })}
                      >
                        <option value="true">Enabled</option>
                        <option value="false">Disabled</option>
                      </select>
                    ) : (
                      <input
                        id={item.key}
                        className="input"
                        type={item.type}
                        value={form[item.key] ?? ''}
                        onChange={(e) => setForm({ ...form, [item.key]: e.target.value })}
                      />
                    )}
                  </div>
                ))}
              </div>
              <div className="page-actions" style={{ marginTop: 16 }}>
                <button type="submit" className="btn btn-primary" disabled={saving}>
                  <Icon name="check" size={15} /> {saving ? 'Saving…' : 'Save Settings'}
                </button>
                <button type="button" className="btn" onClick={load}>
                  <Icon name="refresh" size={15} /> Reload
                </button>
              </div>
            </form>
          )}
        </div>

        <div className="stack">
          <div className="card">
            <div className="card-title">System Information</div>
            {!system ? (
              <div className="empty-state">Unavailable</div>
            ) : (
              <div className="kv-grid">
                <div className="kv">
                  <div className="kv-label">Database</div>
                  <div className="kv-value cell-mono">{system.database_url}</div>
                </div>
                <div className="kv">
                  <div className="kv-label">OCR JSON Root</div>
                  <div className="kv-value cell-mono">{system.ocr_json_root}</div>
                  <div className="kv-value">
                    <span className={system.ocr_json_root_exists ? 'badge badge-green' : 'badge badge-red'}>
                      {system.ocr_json_root_exists ? 'Found' : 'Missing'}
                    </span>
                  </div>
                </div>
                <div className="kv">
                  <div className="kv-label">Fallback OCR Root</div>
                  <div className="kv-value cell-mono">{system.ocr_json_root_alt}</div>
                  <div className="kv-value">
                    <span className={system.ocr_json_root_alt_exists ? 'badge badge-green' : 'badge badge-grey'}>
                      {system.ocr_json_root_alt_exists ? 'Found' : 'Missing'}
                    </span>
                  </div>
                </div>
                <div className="kv">
                  <div className="kv-label">Python</div>
                  <div className="kv-value">{info?.python_version || '—'}</div>
                </div>
                <div className="kv">
                  <div className="kv-label">Batches / Documents / Reports</div>
                  <div className="kv-value">
                    {info?.counts?.batches ?? 0} / {info?.counts?.documents ?? 0} / {info?.counts?.reports ?? 0}
                  </div>
                </div>
                <div className="kv">
                  <div className="kv-label">Legacy Sync Status</div>
                  <div className="kv-value">{statusLabel(info?.legacy_sync_status || 'idle')}</div>
                </div>
              </div>
            )}
          </div>

          <div className="card">
            <div className="card-title">Existing OCR Data</div>
            <p className="card-sub" style={{ marginBottom: 12 }}>
              Import documents from <span className="cell-mono">output_pagewise/</span> into the database as legacy batches.
              This does not modify any existing scripts, JSON files or PDFs.
            </p>
            <button className="btn btn-danger-ghost" onClick={syncExisting}>
              <Icon name="refresh" size={15} /> Re-import Existing OCR Data
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
