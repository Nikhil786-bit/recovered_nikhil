import React, { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import Icon from '../components/Icon.jsx'
import { apiGet, apiSend, apiUploadForm, COUNTRIES, formatDate, statusClass, statusLabel } from '../api.js'

const SLOTS = [
  {
    key: 'commercial_invoice',
    title: 'Commercial Invoice',
    hint: 'Invoice PDF (e.g. CNIN00298A.pdf)',
    accept: '.pdf',
  },
  {
    key: 'bill_of_export',
    title: 'Bill of Export',
    hint: 'Export declaration / shipping bill PDF',
    accept: '.pdf',
  },
  {
    key: 'customs_document',
    title: 'Customs Document (BOE)',
    hint: 'Bill of Entry PDF (Indian Customs)',
    accept: '.pdf',
  },
]

export default function UploadDocuments() {
  const [country, setCountry] = useState('China')
  const [batchName, setBatchName] = useState('')
  const [files, setFiles] = useState({})
  const [uploaded, setUploaded] = useState(null)
  const [batch, setBatch] = useState(null)
  const [processing, setProcessing] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const inputRefs = useRef({})

  const setFile = (key, file) => {
    setFiles((prev) => ({ ...prev, [key]: file || null }))
    setError('')
  }

  const clearFiles = () => {
    setFiles({})
    // Clear the native file inputs too, otherwise re-selecting the SAME file
    // does not fire onChange and the second upload silently stays empty.
    Object.values(inputRefs.current).forEach((el) => {
      if (el) el.value = ''
    })
  }

  const submitUpload = async (e) => {
    e.preventDefault()
    const chosen = SLOTS.filter((s) => files[s.key])
    if (chosen.length === 0) {
      setError('Please select at least one document (Commercial Invoice, Bill of Export or Customs Document).')
      return
    }
    setUploading(true)
    setError('')
    setMessage('')
    try {
      const fd = new FormData()
      fd.append('country', country)
      fd.append('batch_name', batchName || `${country} upload`)
      chosen.forEach((s) => fd.append(s.key, files[s.key]))
      const res = await apiUploadForm('/documents/upload', fd)
      setUploaded(res)
      const detail = await apiGet(`/batches/${res.batch_id}`)
      setBatch(detail)
      setProcessing(detail.status !== 'completed' && detail.status !== 'failed')
      setMessage(
        detail.status === 'failed'
          ? `Upload succeeded, but processing could not start: ${detail.error_message || 'unknown error'}`
          : `Uploaded ${res.documents.length} document(s). OCR processing has started automatically.`,
      )
    } catch (err) {
      setError(err.message)
    } finally {
      setUploading(false)
    }
  }

  const retryProcessing = async () => {
    if (!uploaded) return
    setProcessing(true)
    setError('')
    setMessage('')
    try {
      await apiSend(`/batches/${uploaded.batch_id}/process`, 'POST')
      const detail = await apiGet(`/batches/${uploaded.batch_id}`)
      setBatch(detail)
      setProcessing(detail.status !== 'completed' && detail.status !== 'failed')
    } catch (err) {
      setError(err.message)
      setProcessing(false)
    }
  }

  useEffect(() => {
    if (!processing || !uploaded) return
    let stopped = false
    const poll = async () => {
      try {
        const detail = await apiGet(`/batches/${uploaded.batch_id}`)
        if (stopped) return
        setBatch(detail)
        if (detail.status === 'completed' || detail.status === 'failed') {
          setProcessing(false)
          setMessage(
            detail.status === 'completed'
              ? 'Processing completed. You can now view extraction results, comparison and download the Excel report.'
              : `Processing failed: ${detail.error_message || 'unknown error'}`,
          )
        }
      } catch (err) {
        if (!stopped) setError(err.message)
      }
    }
    poll()
    const timer = setInterval(poll, 2500)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [processing, uploaded])

  useEffect(() => {
    if (!uploaded || processing) return
    const shouldPoll = batch?.status === 'processing' || batch?.status === 'uploaded'
    if (!shouldPoll) return
    setProcessing(true)
  }, [batch, processing, uploaded])

  const resetForm = () => {
    clearFiles()
    setBatchName('')
    setUploaded(null)
    setBatch(null)
    setProcessing(false)
    setMessage('')
    setError('')
  }

  const progress = batch?.processing_progress || {}
  const total = progress.total_pages || 0
  const done = progress.pages_processed || 0
  const pct = progress.percentage || 0

  return (
    <div className="content-inner">
      <div className="page-head">
        <div>
          <h1>Upload Documents</h1>
          <p>Upload the Commercial Invoice, Bill of Export and Customs Document (Bill of Entry) for verification.</p>
        </div>
      </div>

      {error && <div className="banner banner-error"><Icon name="discrepancy" size={16} /> {error}</div>}
      {message && <div className="banner banner-success"><Icon name="check" size={16} /> {message}</div>}

      <div className="card">
        <div className="card-title">
          Upload Batch
          {uploaded && <span className="badge badge-blue">Batch #{uploaded.batch_id}</span>}
        </div>

        <form onSubmit={submitUpload}>
          <div className="form-row">
            <div className="field">
              <label htmlFor="country">Country</label>
              <select
                id="country"
                className="input"
                value={country}
                onChange={(e) => setCountry(e.target.value)}
                disabled={!!uploaded}
              >
                {COUNTRIES.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="batchName">Batch Name (optional)</label>
              <input
                id="batchName"
                className="input"
                type="text"
                placeholder="e.g. China shipment 27.07.2026"
                value={batchName}
                onChange={(e) => setBatchName(e.target.value)}
                disabled={!!uploaded}
              />
            </div>
          </div>

          <div className="upload-grid">
            {SLOTS.map((s) => {
              const file = files[s.key]
              return (
                <label
                  key={s.key}
                  className={`upload-slot${file ? ' has-file' : ''}`}
                >
                  <span className="upload-slot-icon">
                    <Icon name={file ? 'file' : 'upload'} size={20} />
                  </span>
                  <span className="upload-slot-title">{s.title}</span>
                  <span className="upload-slot-hint">{s.hint}</span>
                  {file ? (
                    <span className="upload-file-name">{file.name} ({(file.size / 1024).toFixed(0)} KB)</span>
                  ) : (
                    <span className="upload-slot-hint">Click to select PDF</span>
                  )}
                  <input
                    ref={(el) => { inputRefs.current[s.key] = el }}
                    type="file"
                    accept={s.accept}
                    disabled={!!uploaded}
                    onChange={(e) => setFile(s.key, e.target.files?.[0])}
                  />
                </label>
              )
            })}
          </div>

          {!uploaded && (
            <div className="page-actions">
              <button type="submit" className="btn btn-primary" disabled={uploading}>
                <Icon name="upload" size={16} /> {uploading ? 'Uploading…' : 'Upload Documents'}
              </button>
              <button type="button" className="btn" onClick={clearFiles} disabled={uploading}>
                Clear Files
              </button>
            </div>
          )}
        </form>
      </div>

      {uploaded && (
        <div className="stack" style={{ marginTop: 16 }}>
          <div className="card">
            <div className="card-title">
              Uploaded Documents
              <span className="card-sub">{batch?.name || uploaded.batch_name} · {batch?.country || uploaded.country}</span>
            </div>

            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Document</th>
                    <th>Role</th>
                    <th>Detected Type</th>
                    <th>Status</th>
                    <th>Pages processed</th>
                    <th>Invoice No</th>
                  </tr>
                </thead>
                <tbody>
                  {(batch?.documents || uploaded.documents || []).map((d) => (
                    <tr key={d.id}>
                      <td className="cell-strong">{d.original_filename}</td>
                      <td>{d.role}</td>
                      <td>{d.document_type}</td>
                      <td><span className={statusClass(d.status)}>{statusLabel(d.status)}</span></td>
                      <td>
                        {d.processing?.pages_processed ?? 0}/{d.processing?.total_pages ?? d.page_count ?? '—'}
                        {d.processing?.failed_pages > 0 && (
                          <span className="badge badge-red" style={{ marginLeft: 6 }}>{d.processing.failed_pages} failed</span>
                        )}
                      </td>
                      <td className="cell-mono">{d.invoice_number || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {(processing || batch?.status === 'processing' || batch?.status === 'uploaded') && (
              <div style={{ marginTop: 16 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12.5, marginBottom: 6 }}>
                  <span>{progress.status || 'Queued'} · {progress.ocr_model || 'PaddleOCR-VL'} · {progress.processing_time_seconds || 0}s</span>
                  <strong>{done}/{total} pages ({pct}%)</strong>
                </div>
                <div className="progress-bar"><div className="progress-fill" style={{ width: `${pct}%` }} /></div>
                <p className="card-sub" style={{ marginTop: 8 }}>
                  {progress.successful_pages || 0} successful · {progress.failed_pages || 0} failed pages. Progress refreshes automatically.
                </p>
                {(progress.documents || []).filter((d) => d.error_message || d.errors?.length).map((d) => (
                  <p key={d.document_id} className="card-sub" style={{ color: 'var(--red)', marginTop: 5 }}>
                    {d.file_name}: {d.error_message || d.errors.map((e) => `Page ${e.page}: ${e.error}`).join('; ')}
                  </p>
                ))}
              </div>
            )}

            <div className="page-actions" style={{ marginTop: 16 }}>
              {!processing && batch?.status === 'failed' && (
                <button className="btn btn-green" onClick={retryProcessing} disabled={processing}>
                  <Icon name="refresh" size={15} /> Retry Processing
                </button>
              )}
              {batch?.processing_progress?.report_ready && (
                <>
                  <Link to={`/extraction?batch=${uploaded.batch_id}`} className="btn btn-primary">
                    <Icon name="extraction" size={15} /> View Results
                  </Link>
                  <Link to={`/extraction?batch=${uploaded.batch_id}`} className="btn">
                    <Icon name="extraction" size={15} /> Extraction Results
                  </Link>
                  <Link to={`/dynamic-extraction?batch=${uploaded.batch_id}`} className="btn">
                    <Icon name="extraction" size={15} /> Dynamic Extraction
                  </Link>
                  {batch?.report_id && (
                    <a className="btn btn-green" href={`/api/reports/${batch.report_id}/download`}>
                      <Icon name="download" size={15} /> Download Excel
                    </a>
                  )}
                </>
              )}
              {!processing && (
                <button className="btn" onClick={resetForm}>
                  <Icon name="upload" size={15} /> New Upload
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
