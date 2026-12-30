import React, { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import Icon from '../components/Icon.jsx'
import { apiGet, statusClass, statusLabel } from '../api.js'

const LEGEND = [
  ['MATCH', 'All expected documents agree'],
  ['MISMATCH', 'Values differ across documents'],
  ['MISSING', 'Expected field not found'],
  ['NOT_AVAILABLE', 'Document or value is unavailable'],
  ['MANUAL_REVIEW', 'A person must verify this field'],
  ['NEEDS_REVIEW', 'Manual verification needed'],
  ['NOT_APPLICABLE', 'Field not expected in that document'],
]

export default function DocumentComparison() {
  const [searchParams, setSearchParams] = useSearchParams()
  const batchParam = searchParams.get('batch') || ''
  const [batches, setBatches] = useState([])
  const [selected, setSelected] = useState(batchParam)
  const [data, setData] = useState(null)
  const [batchDetail, setBatchDetail] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const loadBatches = useCallback(async () => {
    try {
      const res = await apiGet('/comparison/batches')
      const list = res.batches || []
      setBatches(list)
      if (!batchParam && list.length > 0) {
        setSelected(String(list[0].id))
        setSearchParams({ batch: String(list[0].id) }, { replace: true })
      }
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [batchParam, setSearchParams])

  useEffect(() => { loadBatches() }, [loadBatches])

  const loadComparison = useCallback(async () => {
    if (!selected) {
      setData(null)
      setBatchDetail(null)
      return
    }
    setLoading(true)
    try {
      setError('')
      const [comp, detail] = await Promise.all([
        apiGet(`/comparison?batch_id=${selected}`),
        apiGet(`/batches/${selected}`),
      ])
      setData(comp)
      setBatchDetail(detail)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [selected])

  useEffect(() => { loadComparison() }, [loadComparison])

  const onSelectBatch = (value) => {
    setSelected(value)
    if (value) setSearchParams({ batch: value })
    else setSearchParams({})
  }

  const docs = data?.documents || []
  const rows = data?.rows || []
  const itemChecks = data?.item_comparisons?.comparisons || []
  const unkeyedItems = data?.item_comparisons?.unkeyed_rows || []
  const summary = batchDetail?.comparison_summary || {}

  return (
    <div className="content-inner">
      <div className="page-head">
        <div>
          <h1>Document Comparison</h1>
          <p>Field-by-field comparison across Commercial Invoice, Bill of Export and Customs Document (Bill of Entry).</p>
        </div>
        <div className="page-actions">
          {batchDetail?.report_id && (
            <a className="btn btn-green" href={`/api/reports/${batchDetail.report_id}/download`}>
              <Icon name="download" size={15} /> Download Excel
            </a>
          )}
          <button className="btn" onClick={loadComparison}><Icon name="refresh" size={15} /> Refresh</button>
        </div>
      </div>

      {error && <div className="banner banner-error"><Icon name="discrepancy" size={16} /> {error}</div>}

      <div className="card" style={{ marginBottom: 16 }}>
        <div className="filter-bar" style={{ marginBottom: 0 }}>
          <div className="field" style={{ minWidth: 320, flex: 1 }}>
            <label>Batch</label>
            <select className="input" value={selected} onChange={(e) => onSelectBatch(e.target.value)}>
              <option value="">Select a batch…</option>
              {batches.map((b) => (
                <option key={b.id} value={String(b.id)}>
                  #{b.id} · {b.name} ({b.status})
                </option>
              ))}
            </select>
          </div>
          {data?.batch && (
            <div className="field">
              <label>Invoice Number</label>
              <div className="input" style={{ display: 'flex', alignItems: 'center' }}>
                {data.batch.invoice_number || '—'}
              </div>
            </div>
          )}
        </div>
      </div>

      {!selected ? (
        <div className="card">
          <div className="empty-state">
            <strong>No comparison data</strong>
            Process a batch to see the document comparison matrix.
          </div>
        </div>
      ) : loading ? (
        <div className="card"><div className="empty-state">Loading comparison…</div></div>
      ) : (
        <div className="stack">
          <div className="card">
            <div className="card-title">
              Comparison Summary
              <span className="card-sub">
                {summary.total || 0} checks · {summary.matches || 0} match · {summary.mismatches || 0} mismatch · {summary.missing || 0} missing · {summary.needs_review || 0} needs review
              </span>
            </div>
            <div className="legend">
              {LEGEND.map(([st, desc]) => (
                <span key={st} className={statusClass(st)} title={desc}>{statusLabel(st)}</span>
              ))}
            </div>

            <div className="table-wrap">
              <table className="data-table matrix">
                <thead>
                  <tr>
                    <th>Field</th>
                    {docs.map((d) => (
                      <th key={d.id}>
                        {d.name}
                        <span className="doc-head-role">{d.role_label}</span>
                      </th>
                    ))}
                    <th>Overall Status</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.length === 0 ? (
                    <tr><td colSpan={docs.length + 2} className="muted">No comparison rows for this batch.</td></tr>
                  ) : rows.map((row) => (
                    <tr key={row.field_name}>
                      <td className="cell-strong">{row.field_label || row.field_name}</td>
                      {docs.map((d) => {
                        const entry = (row.documents || []).find((e) => e.document_id === d.id)
                        if (!entry) return <td key={d.id} className="muted">—</td>
                        if (entry.status === 'NOT_APPLICABLE') {
                          return <td key={d.id}><span className="cell-na">N/A</span></td>
                        }
                        if (entry.status === 'MISSING') {
                          return <td key={d.id}><span className="cell-missing">Missing</span></td>
                        }
                        return (
                          <td key={d.id}>
                            <span className="cell-val">{entry.value || '—'}</span>
                          </td>
                        )
                      })}
                      <td>
                        <span className={statusClass(row.status)}>{statusLabel(row.status)}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card">
            <div className="card-title">
              Item Row Comparison
              <span className="card-sub">{itemChecks.length} field checks · stable part/order numbers only</span>
            </div>
            {itemChecks.length === 0 ? (
              <div className="empty-state">No comparable item rows found. Rows without a stable identifier require manual review.</div>
            ) : (
              <div className="table-wrap">
                <table className="data-table matrix">
                  <thead>
                    <tr>
                      <th>Item key</th>
                      <th>Field</th>
                      {docs.map((doc) => (
                        <th key={doc.id}>{doc.name}<span className="doc-head-role">{doc.role_label}</span></th>
                      ))}
                      <th>Difference</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {itemChecks.map((row, index) => (
                      <tr key={`${row.item_key}-${row.field_name}-${index}`}>
                        <td className="cell-mono">{row.item_key}</td>
                        <td className="cell-strong">{row.field_name.replace(/_/g, ' ')}</td>
                        {docs.map((doc) => {
                          const value = row.documents?.find((entry) => entry.document_name === doc.name)
                          return (
                            <td key={doc.id}>
                              <span className="cell-val">
                                {value?.value || (value?.status === 'NOT_AVAILABLE' ? 'Not available' : 'Missing')}
                              </span>
                              <span className={statusClass(value?.status)}>{statusLabel(value?.status)}</span>
                            </td>
                          )
                        })}
                        <td className="cell-mono">{row.difference ?? '—'}</td>
                        <td><span className={statusClass(row.status)}>{statusLabel(row.status)}</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {unkeyedItems.length > 0 && (
              <div style={{ marginTop: 14 }}>
                <div className="card-title">Rows requiring manual matching</div>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead><tr><th>Document</th><th>Page</th><th>Extracted row</th><th>Status</th></tr></thead>
                    <tbody>
                      {unkeyedItems.map((row, index) => (
                        <tr key={`${row.document_name}-${row.page}-${index}`}>
                          <td>{row.document_name}</td>
                          <td>{row.page ?? '—'}</td>
                          <td className="cell-wrap">{JSON.stringify(row.values)}</td>
                          <td><span className={statusClass(row.status)}>{statusLabel(row.status)}</span></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>

          {docs.length > 0 && (
            <div className="card">
              <div className="card-title">Documents in this Batch</div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Document</th>
                      <th>Role</th>
                      <th>Detected Type</th>
                      <th>Status</th>
                      <th>Original PDF</th>
                    </tr>
                  </thead>
                  <tbody>
                    {docs.map((d) => (
                      <tr key={d.id}>
                        <td className="cell-strong">{d.name}</td>
                        <td>{d.role_label}</td>
                        <td>{d.document_type}</td>
                        <td><span className={statusClass(d.status)}>{statusLabel(d.status)}</span></td>
                        <td><a className="btn btn-sm" href={`/api/accuracy/${d.id}/pdf`} target="_blank" rel="noreferrer">View PDF</a></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
