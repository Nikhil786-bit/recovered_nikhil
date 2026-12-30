import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import Icon from '../components/Icon.jsx'
import { apiGet, COUNTRIES, formatDate, statusClass, statusLabel } from '../api.js'
import { Link } from 'react-router-dom'

const FIELD_ORDER = [
  ['invoice_number', 'Invoice Number'],
  ['invoice_date', 'Invoice Date'],
  ['invoice_value', 'Invoice Value'],
  ['currency', 'Currency'],
  ['assessment_value', 'Assessment Value'],
  ['duty_amount', 'Duty Amount'],
  ['item_name', 'Item Name'],
  ['item_description', 'Item Description'],
  ['item_quantity', 'Item Quantity'],
]

export default function ExtractionResults() {
  const [searchParams] = useSearchParams()
  const batchParam = searchParams.get('batch') || ''
  const [docs, setDocs] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [country, setCountry] = useState('')
  const [role, setRole] = useState('')
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState('')
  const [detail, setDetail] = useState(null)
  const [detailLoading, setDetailLoading] = useState(false)

  const load = useCallback(async () => {
    try {
      setError('')
      const params = new URLSearchParams()
      if (batchParam) params.set('batch_id', batchParam)
      if (country) params.set('country', country)
      if (role) params.set('role', role)
      if (status) params.set('status', status)
      const qs = params.toString()
      const data = await apiGet(`/documents${qs ? `?${qs}` : ''}`)
      setDocs(data.documents || [])
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [batchParam, country, role, status])

  useEffect(() => { load() }, [load])

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    if (!q) return docs
    return docs.filter((d) =>
      `${d.original_filename} ${d.invoice_number} ${d.document_type} ${d.country}`.toLowerCase().includes(q),
    )
  }, [docs, search])

  const openDetail = async (id) => {
    setDetailLoading(true)
    setDetail({ id })
    try {
      const data = await apiGet(`/documents/${id}`)
      setDetail(data)
    } catch (e) {
      setError(e.message)
      setDetail(null)
    } finally {
      setDetailLoading(false)
    }
  }

  return (
    <div className="content-inner">
      <div className="page-head">
        <div>
          <h1>Extraction Results</h1>
          <p>Extracted fields from OCR output (existing extract_fields.py pipeline + role-aware rules).</p>
        </div>
        <div className="page-actions">
          <button className="btn" onClick={load}><Icon name="refresh" size={15} /> Refresh</button>
        </div>
      </div>

      {error && <div className="banner banner-error"><Icon name="discrepancy" size={16} /> {error}</div>}

      <div className="card">
        <div className="filter-bar">
          <div className="field">
            <label>Search</label>
            <input
              className="input"
              placeholder="Filename, invoice no…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <div className="field">
            <label>Country</label>
            <select className="input" value={country} onChange={(e) => setCountry(e.target.value)}>
              <option value="">All countries</option>
              {COUNTRIES.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          <div className="field">
            <label>Role</label>
            <select className="input" value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="">All roles</option>
              <option value="commercial_invoice">Commercial Invoice</option>
              <option value="bill_of_export">Bill of Export</option>
              <option value="customs_document">Customs Document / BOE</option>
              <option value="other">Other</option>
            </select>
          </div>
          <div className="field">
            <label>Status</label>
            <select className="input" value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">All statuses</option>
              <option value="uploaded">Uploaded</option>
              <option value="processing">Processing</option>
              <option value="processed">Processed</option>
              <option value="verified">Verified</option>
              <option value="discrepancy">Discrepancy</option>
              <option value="needs_review">Needs Review</option>
              <option value="failed">Failed</option>
            </select>
          </div>
          {batchParam && (
            <div className="field">
              <label>Batch</label>
              <div className="input" style={{ display: 'flex', alignItems: 'center' }}>#{batchParam}</div>
            </div>
          )}
        </div>

        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th></th>
                <th>Document</th>
                <th>Type / Role</th>
                <th>Country</th>
                <th>Invoice No</th>
                <th>Invoice Date</th>
                <th>Invoice Value</th>
                <th>Currency</th>
                <th>Assessment Value</th>
                <th>Duty</th>
                <th>Item</th>
                <th>Qty</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={13} className="muted">Loading…</td></tr>
              ) : filtered.length === 0 ? (
                <tr><td colSpan={13} className="muted">No documents found.</td></tr>
              ) : filtered.map((d) => {
                const f = d.fields || {}
                return (
                  <tr key={d.id}>
                    <td>
                      <button className="icon-btn" title="View details" onClick={() => openDetail(d.id)}>
                        <Icon name="eye" size={17} />
                      </button>
                    </td>
                    <td className="cell-strong cell-wrap">{d.original_filename}</td>
                    <td>
                      <div>{d.document_type || '—'}</div>
                      <div className="muted" style={{ fontSize: 11.5 }}>{d.role_label}</div>
                    </td>
                    <td>{d.country}</td>
                    <td className="cell-mono">{f.invoice_number || '—'}</td>
                    <td>{f.invoice_date || '—'}</td>
                    <td className="cell-mono">{f.invoice_value || '—'}</td>
                    <td>{f.currency || '—'}</td>
                    <td className="cell-mono">{f.assessment_value || '—'}</td>
                    <td className="cell-mono">{f.duty_amount || '—'}</td>
                    <td className="cell-wrap">{f.item_name || '—'}</td>
                    <td>{f.item_quantity || '—'}</td>
                    <td><span className={statusClass(d.status)}>{statusLabel(d.status)}</span></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      {detail && (
        <div className="modal-overlay" onClick={() => setDetail(null)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <h3>{detail.original_filename || 'Document details'}</h3>
              <button className="icon-btn" onClick={() => setDetail(null)}><Icon name="close" size={18} /></button>
            </div>
            <div className="modal-body">
              {detailLoading ? (
                <div className="empty-state">Loading details…</div>
              ) : (
                <>
                  <div className="kv-grid">
                    <div className="kv">
                      <div className="kv-label">Document Type</div>
                      <div className="kv-value">{detail.document_type || '—'}</div>
                    </div>
                    <div className="kv">
                      <div className="kv-label">Role</div>
                      <div className="kv-value">{detail.role_label || detail.role}</div>
                    </div>
                    <div className="kv">
                      <div className="kv-label">Country</div>
                      <div className="kv-value">{detail.country}</div>
                    </div>
                    <div className="kv">
                      <div className="kv-label">Status</div>
                      <div className="kv-value"><span className={statusClass(detail.status)}>{statusLabel(detail.status)}</span></div>
                    </div>
                    <div className="kv">
                      <div className="kv-label">Pages</div>
                      <div className="kv-value">{detail.page_count} {detail.source_pages ? `(pages ${detail.source_pages})` : ''}</div>
                    </div>
                    <div className="kv">
                      <div className="kv-label">Created</div>
                      <div className="kv-value">{formatDate(detail.created_at)}</div>
                    </div>
                    {detail.error_message && (
                      <div className="kv" style={{ gridColumn: '1 / -1' }}>
                        <div className="kv-label">Error</div>
                        <div className="kv-value" style={{ color: 'var(--red)' }}>{detail.error_message}</div>
                      </div>
                    )}
                  </div>

                  <div className="card-title">Extracted Fields</div>
                  <div className="kv-grid">
                    {FIELD_ORDER.map(([key, label]) => {
                      const val = detail.fields?.[key] || ''
                      return (
                        <div className="kv" key={key}>
                          <div className="kv-label">{label}</div>
                          <div className="kv-value">
                            {val || <span style={{ color: 'var(--red)' }}>Missing</span>}
                          </div>
                        </div>
                      )
                    })}
                  </div>

                  <div className="card-title">
                    Complete Item Rows
                    <span className="card-sub">{(detail.items || []).filter((row) => row.row_type === 'item').length} candidate item rows</span>
                  </div>
                  {(detail.items || []).length === 0 ? (
                    <div className="empty-state">No structured item rows detected. Review the page-wise OCR text below.</div>
                  ) : (
                    <div className="table-wrap" style={{ marginBottom: 18 }}>
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Page</th><th>Row</th><th>Type</th>
                            {['order_number', 'part_number', 'serial_number', 'item_name', 'description', 'quantity', 'uom', 'unit_price', 'amount', 'currency', 'net_weight', 'gross_weight', 'packages', 'measurement'].map((key) => (
                              <th key={key}>{key.replace(/_/g, ' ')}</th>
                            ))}
                            <th>Missing</th>
                          </tr>
                        </thead>
                        <tbody>
                          {detail.items.map((row, index) => (
                            <tr key={`${row.page}-${row.table_index}-${row.row_index}-${index}`}>
                              <td>{row.page ?? '—'}</td><td>{row.row_index ?? '—'}</td><td>{row.row_type}</td>
                              {['order_number', 'part_number', 'serial_number', 'item_name', 'description', 'quantity', 'uom', 'unit_price', 'amount', 'currency', 'net_weight', 'gross_weight', 'packages', 'measurement'].map((key) => (
                                <td key={key} className="cell-wrap">{row.values?.[key] || '—'}</td>
                              ))}
                              <td>{(row.missing_fields || []).join(', ') || '—'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  <div className="page-actions" style={{ marginBottom: 14 }}>
                    <a className="btn" href={`/api/accuracy/${detail.id}/pdf`} target="_blank" rel="noreferrer">View Original PDF</a>
                  </div>

                  {(detail.image_manifest?.assets || []).length > 0 && (
                    <>
                      <div className="card-title">
                        Preserved OCR Images
                        <span className="card-sub">
                          {detail.image_manifest.preserved_count}/{detail.image_manifest.reference_count} image references preserved
                        </span>
                      </div>
                      <div className="chip-row" style={{ marginBottom: 18 }}>
                        {detail.image_manifest.assets.map((asset, index) => (
                          <span className="chip" key={`${asset.source_page}-${asset.filename}-${index}`}>
                            Page {asset.source_page}: {asset.filename} · {asset.preserved ? `${asset.width || '?'}×${asset.height || '?'}` : 'missing'}
                          </span>
                        ))}
                      </div>
                    </>
                  )}

                  {(detail.pages || []).length > 0 && (
                    <>
                      <div className="card-title">Page-wise OCR Content</div>
                      {detail.pages.map((page) => (
                        <details key={page.page} style={{ marginBottom: 8 }}>
                          <summary>
                            Page {page.page} · {page.status} · {page.processing_time_seconds ?? '—'}s
                            {page.error ? ` · ${page.error}` : ''}
                          </summary>
                          <pre className="raw-text">{page.complete_text || 'No OCR text available.'}</pre>
                        </details>
                      ))}
                    </>
                  )}

                  {detail.raw_text && (
                    <>
                      <div className="card-title">Complete Raw OCR Text</div>
                      <pre className="raw-text">{detail.raw_text}</pre>
                    </>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
