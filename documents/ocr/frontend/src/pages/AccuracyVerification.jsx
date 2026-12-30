import React, { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import Icon from '../components/Icon.jsx'
import { apiGet, apiSend, statusClass, statusLabel } from '../api.js'

export default function AccuracyVerification() {
  const [searchParams, setSearchParams] = useSearchParams()
  const requestedDocument = searchParams.get('document') || ''
  const [documents, setDocuments] = useState([])
  const [selected, setSelected] = useState(requestedDocument)
  const [result, setResult] = useState(null)
  const [summary, setSummary] = useState(null)
  const [loading, setLoading] = useState(true)
  const [running, setRunning] = useState(false)
  const [drafts, setDrafts] = useState({})
  const [error, setError] = useState('')

  const loadDocuments = useCallback(async () => {
    try {
      const [docs, overview] = await Promise.all([
        apiGet('/documents'),
        apiGet('/accuracy/summary'),
      ])
      setDocuments(docs.documents || [])
      setSummary(overview)
      if (!selected && docs.documents?.length) {
        setSelected(String(docs.documents[0].id))
      }
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [selected])

  useEffect(() => { loadDocuments() }, [loadDocuments])

  const loadResult = useCallback(async () => {
    if (!selected) {
      setResult(null)
      return
    }
    try {
      setError('')
      const value = await apiGet(`/accuracy/${selected}`)
      setResult(value)
    } catch (err) {
      setResult(null)
      if (!err.message.includes('has not been run')) setError(err.message)
    }
  }, [selected])

  useEffect(() => { loadResult() }, [loadResult])
  useEffect(() => { setDrafts({}) }, [selected])

  const verify = async () => {
    if (!selected) return
    setRunning(true)
    setError('')
    try {
      const value = await apiSend(`/accuracy/verify/${selected}`, 'POST')
      setResult(value)
      const overview = await apiGet('/accuracy/summary')
      setSummary(overview)
    } catch (err) {
      setError(err.message)
    } finally {
      setRunning(false)
    }
  }

  const saveCorrection = async (field) => {
    const value = drafts[field.field_name] ?? field.extracted_value
    try {
      setError('')
      await apiSend(`/accuracy/correct/${field.field_id}`, 'PUT', { field_value: value })
      const refreshed = await apiSend(`/accuracy/verify/${selected}`, 'POST')
      setResult(refreshed)
      setDrafts((current) => ({ ...current, [field.field_name]: value }))
      setSummary(await apiGet('/accuracy/summary'))
    } catch (err) {
      setError(err.message)
    }
  }

  const selectDocument = (value) => {
    setSelected(value)
    setSearchParams(value ? { document: value } : {})
  }
  const selectedDoc = documents.find((doc) => String(doc.id) === String(selected))
  const metrics = result?.metrics?.summary || {}
  const percent = (value) => value == null ? 'Not available' : `${(value * 100).toFixed(2)}%`

  return (
    <div className="content-inner">
      <div className="page-head">
        <div>
          <h1>Accuracy Verification</h1>
          <p>Compare OCR output with the original PDF text layer; selectable text is not complete visual ground truth.</p>
        </div>
        <div className="page-actions">
          {selected && <a className="btn" href={`/api/accuracy/${selected}/pdf`} target="_blank" rel="noreferrer">View Original PDF</a>}
          {selected && <a className="btn" href={`/api/accuracy/export/${selected}`}><Icon name="download" size={15} /> Export Workbook</a>}
          <button className="btn btn-primary" onClick={verify} disabled={!selected || running}>
            <Icon name="check" size={15} /> {running ? 'Verifying…' : 'Verify Against PDF'}
          </button>
        </div>
      </div>

      {error && <div className="banner banner-error"><Icon name="discrepancy" size={16} /> {error}</div>}

      <div className="grid-2-equal" style={{ marginBottom: 16 }}>
        <div className="card">
          <div className="card-title">Reference-based Coverage</div>
          <div className="kv-grid">
            <div className="kv"><div className="kv-label">Documents verified</div><div className="kv-value">{summary?.verified_documents ?? '—'} / {summary?.documents ?? '—'}</div></div>
            <div className="kv"><div className="kv-label">Fields requiring review</div><div className="kv-value">{summary?.manual_review_fields ?? '—'}</div></div>
            <div className="kv"><div className="kv-label">Mean selectable-text CER</div><div className="kv-value">{percent(summary?.mean_selectable_text_cer)}</div></div>
            <div className="kv"><div className="kv-label">Mean selectable-text WER</div><div className="kv-value">{percent(summary?.mean_selectable_text_wer)}</div></div>
          </div>
          <p className="card-sub">{summary?.warning || 'Metrics are unavailable until a document is verified.'}</p>
        </div>
        <div className="card">
          <div className="card-title">Select a Document</div>
          <div className="field">
            <label htmlFor="accuracy-document">Uploaded PDF</label>
            <select id="accuracy-document" className="input" value={selected} onChange={(event) => selectDocument(event.target.value)} disabled={loading}>
              <option value="">Select a document…</option>
              {documents.map((doc) => <option key={doc.id} value={String(doc.id)}>{doc.original_filename} · {statusLabel(doc.status)}</option>)}
            </select>
          </div>
          {selectedDoc && <p className="card-sub" style={{ marginTop: 10 }}>{selectedDoc.page_count || 0} pages · {selectedDoc.country} · {statusLabel(selectedDoc.status)}</p>}
        </div>
      </div>

      {loading ? <div className="card"><div className="empty-state">Loading documents…</div></div> : !selected ? (
        <div className="card"><div className="empty-state"><strong>No documents available</strong>Upload a PDF to run verification.</div></div>
      ) : result ? (
        <div className="stack">
          <div className="banner banner-warn">{result.reference_limitation || result.metrics?.warning}</div>
          <div className="card">
            <div className="card-title">
              {result.file_name} · Selectable PDF Text Agreement
              <span className={statusClass('MANUAL_REVIEW')}>Manual review required</span>
            </div>
            <div className="chip-row" style={{ marginBottom: 14 }}>
              <span className="chip">Pages {metrics.pdf_pages ?? 0}</span>
              <span className="chip">Text-layer pages {metrics.pages_with_selectable_text ?? 0}</span>
              <span className="chip">CER <strong>{percent(metrics.cer)}</strong></span>
              <span className="chip">WER <strong>{percent(metrics.wer)}</strong></span>
              <span className="chip">Ground truth confirmed <strong>No</strong></span>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Page</th><th>Reference characters</th><th>OCR characters</th><th>CER</th><th>WER</th></tr></thead>
                <tbody>{(result.metrics?.pages || []).map((page) => (
                  <tr key={page.page}>
                    <td>{page.page}</td><td>{page.reference_characters}</td><td>{page.ocr_characters}</td>
                    <td>{percent(page.cer?.rate)}</td><td>{percent(page.wer?.rate)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          </div>
          <div className="card">
            <div className="card-title">Field Evidence</div>
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Field</th><th>OCR extracted value</th><th>Evidence status</th><th>Review note</th></tr></thead>
                <tbody>{(result.field_evidence || []).map((field) => (
                  <tr key={field.field_name}>
                    <td className="cell-strong">{field.field_name.replace(/_/g, ' ')}</td>
                    <td>
                      <input
                        className="input"
                        value={drafts[field.field_name] ?? field.extracted_value}
                        onChange={(event) => setDrafts((current) => ({ ...current, [field.field_name]: event.target.value }))}
                        aria-label={`Correct ${field.field_name}`}
                      />
                      {field.field_id && <button className="btn btn-sm" style={{ marginTop: 6 }} onClick={() => saveCorrection(field)}>Save human correction</button>}
                    </td>
                    <td><span className={statusClass(field.status)}>{statusLabel(field.status)}</span></td>
                    <td>{field.evidence || 'No selectable-text evidence; visually inspect the original page.'}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          </div>
        </div>
      ) : (
        <div className="card"><div className="empty-state"><strong>Verification not run</strong>Select a PDF and run a reference comparison.</div></div>
      )}
    </div>
  )
}
