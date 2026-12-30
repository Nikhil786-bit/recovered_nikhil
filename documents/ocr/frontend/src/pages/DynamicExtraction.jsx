import React, { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import Icon from '../components/Icon.jsx'
import { apiDownload, apiGet, apiSend, statusClass, statusLabel } from '../api.js'

const SUGGESTIONS = [
  {
    group: 'Invoice Information',
    fields: [
      'Invoice Number', 'Invoice Date', 'Invoice Value',
      'Invoice Amount (INV.AMT)', 'Currency (CUR)', 'Amount',
      'Grand Total', 'Total',
    ],
  },
  {
    group: 'BE / Customs Information',
    fields: [
      'BE Number', 'BE Date', 'BE Type', 'Port Code',
      'IEC/BR', 'GSTIN/Type', 'CB Code', 'AD Code', 'Challan Number',
    ],
  },
  {
    group: 'Shipment Information',
    fields: [
      'Port of Loading', 'MAWB Number', 'HAWB Number',
      'Package (PKG)', 'Number of Boxes', 'Country of Origin',
    ],
  },
  {
    group: 'Weight & Measurement',
    fields: [
      'G.WT (KGS)', 'Net Weight', 'Gross Weight', "Measurement (M'MENT)",
    ],
  },
  {
    group: 'Product & Order Information',
    fields: [
      'Order Number', 'Part Number', 'Description', 'Quantity', 'UOM',
      'Unit Price USD', 'Amount USD', 'Customer Order Reference Number', 'HS Code',
    ],
  },
]

function resultBadge(status) {
  if (status === 'FOUND') return 'badge badge-green'
  if (status === 'AMBIGUOUS') return 'badge badge-amber'
  if (status === 'N/A') return 'badge badge-grey'
  return 'badge badge-grey'
}

function resultLabel(status) {
  if (status === 'FOUND') return 'Found'
  if (status === 'AMBIGUOUS') return 'Ambiguous'
  if (status === 'N/A') return 'N/A'
  return statusLabel(status)
}

function pagesText(pages) {
  if (!pages || pages.length === 0) return '-'
  return pages.join(', ')
}

function contextText(context) {
  if (!context) return ''
  const labels = {
    part_number: 'Part No', serial_number: 'S.No', hs_code: 'HS Code',
    item_name: 'Item', description: 'Description',
    quantity: 'Quantity', uom: 'UOM',
  }
  const parts = Object.entries(labels)
    .map(([key, label]) => (context[key] ? `${label}: ${context[key]}` : ''))
    .filter(Boolean)
  return parts.join(' | ')
}

export default function DynamicExtraction() {
  const [searchParams] = useSearchParams()
  const docParam = searchParams.get('document') || ''
  const batchParam = searchParams.get('batch') || ''

  const [docs, setDocs] = useState([])
  const [docsLoading, setDocsLoading] = useState(true)
  const [selectedId, setSelectedId] = useState('')
  const [info, setInfo] = useState(null)
  const [infoLoading, setInfoLoading] = useState(false)

  const [fieldInput, setFieldInput] = useState('')
  const [fields, setFields] = useState([])

  const [extracting, setExtracting] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [results, setResults] = useState(null)
  const [expanded, setExpanded] = useState({})
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')

  const loadDocs = async () => {
    try {
      setError('')
      const qs = batchParam ? `?batch_id=${encodeURIComponent(batchParam)}` : ''
      const data = await apiGet(`/documents${qs}`)
      setDocs(data.documents || [])
    } catch (e) {
      setError(e.message)
    } finally {
      setDocsLoading(false)
    }
  }

  useEffect(() => { loadDocs() }, [batchParam])

  useEffect(() => {
    if (docParam) {
      // Explicit ?document= takes precedence.
      if (selectedId !== String(docParam)) {
        setSelectedId(String(docParam))
      }
      return
    }
    if (docs.length === 0) return
    // Auto-select the latest document only when the current selection is no
    // longer present in the filtered list (e.g. after switching batches or
    // after a new upload). This prevents stale document IDs from being reused
    // for extraction while preserving a deliberate manual selection.
    if (!docs.some((d) => String(d.id) === selectedId)) {
      setSelectedId(String(docs[0].id))
    }
  }, [docs, docParam, selectedId])

  useEffect(() => {
    if (!selectedId) {
      setInfo(null)
      setResults(null)
      return
    }
    let stopped = false
    setInfoLoading(true)
    setResults(null)
    setError('')
    setMessage('')
    apiGet(`/documents/${selectedId}/info`)
      .then((data) => { if (!stopped) setInfo(data) })
      .catch((e) => { if (!stopped) setError(e.message) })
      .finally(() => { if (!stopped) setInfoLoading(false) })
    return () => { stopped = true }
  }, [selectedId])

  const addField = (name) => {
    const value = (name ?? fieldInput).trim()
    if (!value) return
    setFields((prev) => {
      if (prev.some((f) => f.name.toLowerCase() === value.toLowerCase())) return prev
      return [...prev, { name: value }]
    })
    setFieldInput('')
  }

  const submitFieldInput = (e) => {
    e.preventDefault()
    addField()
  }

  const removeField = (index) => {
    setFields((prev) => prev.filter((_, i) => i !== index))
  }

  const editField = (index, value) => {
    setFields((prev) => prev.map((f, i) => (i === index ? { ...f, name: value } : f)))
  }

  const clearFields = () => {
    setFields([])
    setResults(null)
  }

  const ready = info?.ocr_status === 'Completed'

  const submitExtract = async () => {
    if (!selectedId || fields.length === 0) return
    setExtracting(true)
    setError('')
    setMessage('')
    try {
      const payload = { fields: fields.map((f) => f.name.trim()).filter(Boolean) }
      const data = await apiSend(`/documents/${selectedId}/extract`, 'POST', payload)
      setResults(data)
      setExpanded({})
      setMessage(`Extraction completed using ${data.content_source || 'saved OCR'}.`)
    } catch (e) {
      setError(e.message)
    } finally {
      setExtracting(false)
    }
  }

  const downloadExcel = async () => {
    if (!selectedId || fields.length === 0) return
    setExporting(true)
    setError('')
    try {
      const payload = { fields: fields.map((f) => f.name.trim()).filter(Boolean) }
      const blob = await apiDownload(`/documents/${selectedId}/extract/export`, 'POST', payload)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `document_${selectedId}_extraction.xlsx`
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
    } catch (e) {
      setError(e.message)
    } finally {
      setExporting(false)
    }
  }

  const toggleExpand = (key) => {
    setExpanded((prev) => ({ ...prev, [key]: !prev[key] }))
  }

  return (
    <div className="content-inner">
      <div className="page-head">
        <div>
          <h1>Dynamic Extraction</h1>
          <p>OCR reads the document first — then you choose exactly which fields to extract from the saved output.</p>
        </div>
        <div className="page-actions">
          <button className="btn" onClick={loadDocs}><Icon name="refresh" size={15} /> Refresh</button>
        </div>
      </div>

      {error && <div className="banner banner-error"><Icon name="discrepancy" size={16} /> {error}</div>}
      {message && <div className="banner banner-success"><Icon name="check" size={16} /> {message}</div>}

      {/* Section A/B: document selection + information */}
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="card-title">Document</div>
        <div className="form-row">
          <div className="field">
            <label htmlFor="doc-select">Select an uploaded document</label>
            <select
              id="doc-select"
              className="input"
              value={selectedId}
              onChange={(e) => setSelectedId(e.target.value)}
              disabled={docsLoading}
            >
              <option value="">{docsLoading ? 'Loading documents…' : 'Select a document'}</option>
              {docs.map((d) => (
                <option key={d.id} value={d.id}>
                  #{d.id} · {d.original_filename} ({d.document_type || 'Unknown type'})
                </option>
              ))}
            </select>
          </div>
        </div>

        {infoLoading && <div className="empty-state">Loading document information…</div>}

        {info && !infoLoading && (
          <div className="kv-grid" style={{ marginTop: 16, marginBottom: 0 }}>
            <div className="kv">
              <div className="kv-label">Document Name</div>
              <div className="kv-value">{info.document_name || '—'}</div>
            </div>
            <div className="kv">
              <div className="kv-label">Document Type</div>
              <div className="kv-value">{info.document_type || 'Not Identified'}</div>
            </div>
            <div className="kv">
              <div className="kv-label">Country</div>
              <div className="kv-value">{info.country || 'Not Identified'}</div>
            </div>
            <div className="kv">
              <div className="kv-label">Total Pages</div>
              <div className="kv-value">{info.total_pages || '—'}</div>
            </div>
            <div className="kv">
              <div className="kv-label">OCR Status</div>
              <div className="kv-value">
                <span className={statusClass(info.ocr_status)}>{statusLabel(info.ocr_status)}</span>
              </div>
            </div>
          </div>
        )}

        {info && !infoLoading && info.ocr_status !== 'Completed' && (
          <div className="banner banner-warn" style={{ marginTop: 14 }}>
            <Icon name="history" size={16} /> OCR is not completed yet. Wait for processing to finish before extracting fields.
          </div>
        )}
      </div>

      {/* Section C: field selection */}
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="card-title">
          What information do you want to extract?
          <span className="card-sub">{fields.length} field(s) selected</span>
        </div>

        <form className="field-row" onSubmit={submitFieldInput} style={{ display: 'flex', gap: 8, alignItems: 'flex-end' }}>
          <div className="field" style={{ flex: 1 }}>
            <label htmlFor="field-name">Enter field name</label>
            <input
              id="field-name"
              className="input"
              type="text"
              placeholder="e.g. Port of Loading, Consignee, HS Code…"
              value={fieldInput}
              onChange={(e) => setFieldInput(e.target.value)}
            />
          </div>
          <button type="submit" className="btn btn-primary" disabled={!ready}>
            <Icon name="check" size={15} /> Add Field
          </button>
          <button type="button" className="btn" onClick={clearFields} disabled={fields.length === 0}>
            Clear All
          </button>
        </form>

        {!ready && info && (
          <p className="card-sub" style={{ marginTop: 8 }}>
            Add fields after OCR processing completes.
          </p>
        )}

        {fields.length > 0 && (
          <div className="chip-row" style={{ marginTop: 12 }}>
            {fields.map((f, index) => (
              <span className="chip" key={`${f.name}-${index}`}>
                <input
                  className="chip-input"
                  value={f.name}
                  onChange={(e) => editField(index, e.target.value)}
                  aria-label="Edit field name"
                />
                <button
                  type="button"
                  className="chip-remove"
                  onClick={() => removeField(index)}
                  aria-label="Remove field"
                >
                  <Icon name="close" size={13} />
                </button>
              </span>
            ))}
          </div>
        )}

        <div className="card-sub" style={{ marginTop: 16, marginBottom: 8, fontWeight: 600 }}>
          Suggested fields (optional)
        </div>
        <div className="suggestion-groups">
          {SUGGESTIONS.map((group) => (
            <div className="suggestion-group" key={group.group}>
              <div className="suggestion-title">{group.group}</div>
              <div className="chip-row">
                {group.fields.map((name) => {
                  const selected = fields.some((f) => f.name.toLowerCase() === name.toLowerCase())
                  return (
                    <button
                      type="button"
                      key={name}
                      className={`chip chip-btn${selected ? ' chip-selected' : ''}`}
                      onClick={() => (selected ? undefined : addField(name))}
                      disabled={!ready}
                    >
                      {name}
                    </button>
                  )
                })}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Section D/E: extraction results + export */}
      <div className="card">
        <div className="card-title">
          Extraction Results
          {results && (
            <span className="card-sub">
              {results.results.filter((r) => r.status === 'FOUND').length} found ·{' '}
              {results.results.filter((r) => r.status === 'AMBIGUOUS').length} ambiguous ·{' '}
              {results.results.filter((r) => r.status === 'N/A').length} N/A
            </span>
          )}
        </div>

        <div className="page-actions" style={{ marginBottom: 14 }}>
          <button
            className="btn btn-primary"
            onClick={submitExtract}
            disabled={!ready || fields.length === 0 || extracting}
          >
            <Icon name="extraction" size={15} /> {extracting ? 'Extracting…' : 'Extract Information'}
          </button>
          <button
            className="btn btn-green"
            onClick={downloadExcel}
            disabled={!ready || fields.length === 0 || exporting}
          >
            <Icon name="download" size={15} /> {exporting ? 'Preparing…' : 'Download Excel'}
          </button>
        </div>

        {!results && (
          <div className="empty-state">
            <strong>No extraction results yet</strong>
            Add one or more fields above, then click “Extract Information”.
          </div>
        )}

        {results && results.results.length === 0 && (
          <div className="empty-state">
            <strong>Nothing to show</strong>
            No fields were submitted.
          </div>
        )}

        {results && results.results.length > 0 && (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th></th>
                  <th>Field Name</th>
                  <th>Extracted Value</th>
                  <th>Page</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {results.results.map((r, index) => {
                  const key = `${r.field}-${index}`
                  const isOpen = !!expanded[key]
                  return (
                    <React.Fragment key={key}>
                      <tr>
                        <td>
                          <button className="icon-btn" title="View evidence" onClick={() => toggleExpand(key)}>
                            <Icon name="chevron" size={16} style={{ transform: isOpen ? 'rotate(180deg)' : 'none' }} />
                          </button>
                        </td>
                        <td className="cell-strong">{r.field}</td>
                        <td className="cell-wrap">
                          {r.status === 'N/A' && <span className="muted">N/A</span>}
                          {r.status === 'FOUND' && r.value}
                          {r.status === 'AMBIGUOUS' && (
                            <ul className="value-list">
                              {(r.possible_values || []).map((pv, i) => (
                                <li key={i}>{pv.value} <span className="muted">(page {pagesText(pv.pages)})</span></li>
                              ))}
                            </ul>
                          )}
                        </td>
                        <td>{pagesText(r.pages)}</td>
                        <td><span className={resultBadge(r.status)}>{resultLabel(r.status)}</span></td>
                      </tr>
                      {isOpen && (
                        <tr className="evidence-row">
                          <td colSpan={5}>
                            <div className="evidence-box">
                              {r.status === 'FOUND' && (
                                <>
                                  <div><strong>Value:</strong> {r.value}</div>
                                  <div><strong>Matched Label:</strong> {r.matched_label || '—'}</div>
                                  <div><strong>Source:</strong> {r.source || '—'}</div>
                                  <div><strong>Page:</strong> {pagesText(r.pages)}</div>
                                  <div><strong>OCR Evidence:</strong></div>
                                  <pre className="raw-text">{r.evidence || '—'}</pre>
                                </>
                              )}
                              {r.status === 'AMBIGUOUS' && (
                                <>
                                  <div><strong>Multiple possible values found:</strong></div>
                                  {(r.possible_values || []).map((pv, i) => (
                                    <div key={i} className="evidence-entry">
                                      <div>
                                        <strong>Value:</strong> {pv.value} · <strong>Page:</strong> {pagesText(pv.pages)} · <strong>Label:</strong> {pv.matched_label || '—'}
                                        {contextText(pv.context) && (
                                          <div className="muted">{contextText(pv.context)}</div>
                                        )}
                                      </div>
                                      <pre className="raw-text">{pv.evidence || '—'}</pre>
                                    </div>
                                  ))}
                                </>
                              )}
                              {r.status === 'N/A' && (
                                <div className="muted">-</div>
                              )}
                            </div>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
