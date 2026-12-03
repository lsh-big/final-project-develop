import React, { useEffect, useRef, useState } from 'react'
import { api, fmtNum, fmtWon, uploadFinancialFile } from '../api'
import { useAuth } from '../auth'
import { Badge, Card, EmptyState, ErrorBox, Loading, SectionTitle } from '../components/ui'
import { MonthlyClosing, WorkspaceRecords } from './FinancialWorkspace'
import FinancialAssistant from './FinancialAssistant'

const KINDS = {
  financial_monthly: {
    label: '월별 재무',
    fields: [
      ['revenue', '매출', 'money', true], ['operating_profit', '영업이익', 'money', true],
      ['raw_material_cost', '원자재비', 'money'], ['labor_cost', '인건비', 'money'],
      ['other_cost', '기타비용', 'money'], ['export_amount', '원화 환산 수출액', 'money'],
      ['import_amount', '원화 환산 수입액', 'money'], ['fx_avg_rate', '월평균 원/달러 환율', 'number'],
    ],
  },
  product_monthly: {
    label: '제품별 실적', identity: 'product_name',
    fields: [['product_name', '제품명', 'text', true], ['revenue', '매출', 'money', true], ['cost', '원가', 'money', true]],
  },
  customer_monthly: {
    label: '거래처별 실적', identity: 'customer_name',
    fields: [['customer_name', '거래처명', 'text', true], ['country', '국가', 'text'], ['revenue', '매출', 'money', true]],
  },
  material_purchase: {
    label: '원자재 구매', identity: 'material_name',
    fields: [['material_name', '원자재명', 'text', true], ['amount_krw', '원화 환산 구매 금액', 'money', true], ['currency', '결제 통화', 'text']],
  },
}

const PRIMARY = 'rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-50'
const SECONDARY = 'rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50'
const INPUT = 'rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 disabled:bg-slate-50'
const CELL = 'whitespace-nowrap px-3 py-2.5'
const NUMBER_CELL = CELL + ' text-right tabular-nums'
const EXACT_NUMBER = new Intl.NumberFormat('ko-KR', { maximumSignificantDigits: 21 })
const METHODS = { manual: '직접 입력', upload: '파일 업로드' }
const PDF_FIELDS = ['revenue', 'operating_profit', 'raw_material_cost', 'labor_cost', 'other_cost']
const ACTIONS = { created: '등록', updated: '수정', deleted: '삭제' }
const RECONCILIATION_STATUS = {
  missing: ['자료 부족', 'slate'],
  ambiguous: ['월별 재무 중복', 'amber'],
  unconfirmed: ['범위 미확인', 'slate'],
  matched: ['합계 일치', 'green'],
  mismatch: ['합계 불일치', 'amber'],
}
const KST = new Intl.DateTimeFormat('ko-KR', {
  timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hour12: false,
})
const KST_MONTH = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit',
})

function fieldLabel(kind, field) {
  return field === 'month' ? '월' : KINDS[kind].fields.find(([key]) => key === field)?.[1] || field
}

function monthLabel(month) {
  const [year, monthNumber] = month.split('-')
  return year + '년 ' + Number(monthNumber) + '월'
}

function displayValue(kind, field, value, precise = false) {
  if (value == null || value === '') return '—'
  const type = KINDS[kind].fields.find(([key]) => key === field)?.[2]
  if (type === 'money') {
    return precise ? value.toLocaleString('ko-KR', { maximumSignificantDigits: 21 }) + '원' : fmtWon(value)
  }
  if (type === 'number') {
    return precise ? value.toLocaleString('ko-KR', { maximumSignificantDigits: 21 }) : fmtNum(value, 2)
  }
  return value
}

function DataTable({ columns, children, scrollLabel }) {
  return (
    <div className="overflow-x-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-600"
      role={scrollLabel ? 'region' : undefined} aria-label={scrollLabel} tabIndex={scrollLabel ? 0 : undefined}>
      <table className="w-full text-left text-sm">
        <thead className="bg-slate-50 text-xs text-slate-600">
          <tr>{columns.map(column => {
            const label = typeof column === 'string' ? column : column.label
            const cell = column.numeric ? NUMBER_CELL : CELL
            return <th key={label} scope="col" className={cell + ' font-medium'}>{label}</th>
          })}</tr>
        </thead>
        <tbody className="divide-y divide-slate-100">{children}</tbody>
      </table>
    </div>
  )
}

function RecordsPagination({ result, position, busy, onPageChange }) {
  const { page, page_size: pageSize, total, total_pages: totalPages, items } = result
  const offset = (page - 1) * pageSize
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
      <p className="text-xs text-slate-600" role="status">
        전체 {fmtNum(total)}건{items.length > 0 && ' · ' + fmtNum(offset + 1) + '–' + fmtNum(offset + items.length) + '건 표시'}
      </p>
      {totalPages > 1 && (
        <nav aria-label={'등록 데이터 페이지 ' + position} className="flex items-center gap-2 text-xs text-slate-600">
          <button type="button" className={SECONDARY + ' min-h-10'} disabled={busy || page <= 1}
            onClick={() => onPageChange(page - 1)}>이전</button>
          <span className="whitespace-nowrap tabular-nums">{fmtNum(page)} / {fmtNum(totalPages)}쪽</span>
          <button type="button" className={SECONDARY + ' min-h-10'} disabled={busy || page >= totalPages}
            onClick={() => onPageChange(page + 1)}>다음</button>
        </nav>
      )}
    </div>
  )
}

function CustomerReconciliation({ data, canWrite, busy, onCoverageChange, onViewData, assistantOpen, onToggleAssistant }) {
  const [statusLabel, tone] = RECONCILIATION_STATUS[data.status]
  return (
    <Card className="p-4 sm:p-5">
      <SectionTitle right={<Badge tone={tone}>{statusLabel}</Badge>}>거래처 매출 대사</SectionTitle>
      <dl className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        {[
          ['월별 총매출', data.monthly_total],
          ['등록된 거래처 매출 합계', data.customer_total],
          ['차액 (총매출 − 거래처 합계)', data.difference],
        ].map(([label, value]) => (
          <div key={label} className="rounded-lg bg-slate-50 p-3">
            <dt className="text-xs text-slate-600">{label}</dt>
            <dd className="mt-1 text-base font-semibold tabular-nums text-slate-900">
              {value == null ? '—' : value.toLocaleString('ko-KR') + '원'}
            </dd>
          </div>
        ))}
      </dl>
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" className={PRIMARY} disabled={busy} aria-expanded={assistantOpen}
          aria-controls={assistantOpen ? 'financial-assistant' : undefined} onClick={onToggleAssistant}>이 차이 확인하기</button>
        <button type="button" className={SECONDARY} disabled={busy} aria-controls="registered-data"
          onClick={() => onViewData('financial_monthly')}>월별 재무 보기</button>
        <button type="button" className={SECONDARY} disabled={busy} aria-controls="registered-data"
          onClick={() => onViewData('customer_monthly')}>거래처 데이터 보기</button>
      </div>
      {canWrite && (
        <label className="mt-3 flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" checked={data.complete} disabled={busy || (!data.can_confirm && !data.complete)}
            onChange={event => onCoverageChange(event.target.checked)} className="accent-brand-600" />
          이달의 전체 거래처 매출을 등록했습니다
        </label>
      )}
      <p className="mt-2 text-xs text-slate-600">전체 거래처를 포함한 달에만 합계 불일치를 표시합니다. 각 합계는 원 단위로 비교합니다.</p>
    </Card>
  )
}

function ChangeHistory({ changes, month, failed, busy, onLoadMore }) {
  return (
    <Card className="overflow-hidden">
      <div className="p-4 sm:px-5"><SectionTitle className="mb-0" right={<span className="text-xs text-slate-500">{month}</span>}>데이터 변경 이력</SectionTitle></div>
      {changes === null ? (!failed && <Loading />) : changes.items.length === 0 ? (
        <EmptyState title="기록된 변경 이력이 없습니다" desc="직접 입력이나 파일 업로드로 값이 바뀌면 이곳에 표시됩니다." />
      ) : (
        <>
          <DataTable columns={['변경 시각', '데이터 종류', '대상', '작업', '등록 방식', '담당자', '변경 내역']}>
            {changes.items.map(item => (
              <tr key={item.id}>
                <td className={CELL}>{KST.format(new Date(item.created_at))}</td>
                <td className={CELL}>{KINDS[item.data_kind].label}</td>
                <td className={CELL}>{item.name || month}</td>
                <td className={CELL}><Badge tone={item.action === 'deleted' ? 'red' : 'blue'}>{ACTIONS[item.action]}</Badge></td>
                <td className={CELL} title={item.filename || undefined}>{METHODS[item.method]}</td>
                <td className={CELL}>{item.changed_by}</td>
                <td className="min-w-44 px-3 py-2.5">
                  <details>
                    <summary className="cursor-pointer text-sm font-medium text-brand-700">
                      {Object.keys(item.fields).length}개 항목 보기
                    </summary>
                    {item.filename && <p className="mt-2 break-words text-xs text-slate-600">{item.filename}</p>}
                    <DataTable columns={['항목', '이전 값', '이후 값']}>
                      {Object.entries(item.fields).map(([field, values]) => (
                        <tr key={field}>
                          <td className={CELL}>{fieldLabel(item.data_kind, field)}</td>
                          <td className={CELL}>{displayValue(item.data_kind, field, values.before, true)}</td>
                          <td className={CELL}>{displayValue(item.data_kind, field, values.after, true)}</td>
                        </tr>
                      ))}
                    </DataTable>
                  </details>
                </td>
              </tr>
            ))}
          </DataTable>
          {changes.next_before_id && (
            <div className="border-t border-slate-200 p-3">
              <button type="button" className={SECONDARY} disabled={busy} onClick={onLoadMore}>이전 기록 더 보기</button>
            </div>
          )}
        </>
      )}
    </Card>
  )
}

function PdfAmounts({ pdf, edits, errors, disabled, onEdit, children }) {
  const { fields, page, period, unit, month, blocked_reason: blockedReason } = pdf
  const fieldInfo = KINDS.financial_monthly.fields.filter(([field]) => PDF_FIELDS.includes(field))
  return (
    <Card className="p-4 sm:p-5">
      <SectionTitle>PDF 추출 결과</SectionTitle>
      <p className="text-sm text-slate-700">
        원본 {page}쪽 · 기간 {period || '확인 불가'} · 원본 단위 {unit || '확인 불가'}
        {month && ' · 기준 월 ' + month}
      </p>
      {blockedReason && <p role="alert" className="mt-2 text-sm text-amber-800">{blockedReason}</p>}
      {!blockedReason && <p className="mt-2 text-xs text-slate-600">원본과 대조해 금액을 확인하세요. 수정하는 경우 원 단위로 입력하세요.</p>}
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        {fieldInfo.map(([field, label, , required]) => {
          const source = fields[field]
          const error = errors.find(issue => issue.field === field)?.message
          const needsInput = required && !(edits[field] ?? source?.value ?? '').trim()
          const hint = source ? '원본 ' + source.page + '쪽 · ' + source.original + ' ' + unit
            : pdf.ambiguous_fields.includes(field) ? '원본에 여러 값이 있거나 금액 형식을 확인할 수 없습니다.' : '원본에서 금액을 찾지 못했습니다.'
          return (
            <div key={field} className="grid gap-1 text-sm text-slate-700">
              <label htmlFor={'pdf-amount-' + field}>{label} (원){required && ' · 필수'}</label>
              <input id={'pdf-amount-' + field} className={INPUT + ' w-full text-right tabular-nums' + (error ? ' border-rose-400' : '')}
                type="text" inputMode="decimal" maxLength={40}
                aria-describedby={'pdf-hint-' + field + (error ? ' pdf-error-' + field : '')} aria-invalid={Boolean(error)}
                value={edits[field] ?? source?.value ?? ''} disabled={disabled || Boolean(blockedReason)}
                onChange={event => onEdit(field, event.target.value)} />
              <span id={'pdf-hint-' + field} className={'text-xs ' + (needsInput && !blockedReason ? 'text-amber-800' : 'text-slate-600')}>{hint}</span>
              {error && <span id={'pdf-error-' + field} className="text-xs text-rose-700">{error}</span>}
            </div>
          )
        })}
      </div>
      {children}
    </Card>
  )
}

function UploadPreview({ preview }) {
  const { data_kind: kind, errors, changes, columns } = preview
  const rowUnit = preview.pdf ? '쪽' : '행'
  const [errorPage, setErrorPage] = useState(0)
  const pageSize = 20
  const firstError = errorPage * pageSize
  const lastError = Math.min(firstError + pageSize, errors.length)
  return (
    <Card className="overflow-hidden">
      <div className="p-4 sm:p-5">
        <SectionTitle right={<span className="text-xs text-slate-600">전체 {preview.row_count.toLocaleString('ko-KR')}행</span>}>
          업로드 미리보기 · {preview.data_kind_label}
        </SectionTitle>
        <div className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
          {[
            ['신규', preview.inserted, 'green'], ['갱신', preview.updated, 'blue'],
            ['변경 없음', preview.unchanged, 'slate'], ['오류', preview.error_count, preview.error_count ? 'red' : 'slate'],
          ].map(([label, count, tone]) => (
            <div key={label} className="flex items-center justify-between rounded-lg border border-slate-200 p-2.5">
              <Badge tone={tone}>{label}</Badge>
              <span className="font-semibold tabular-nums text-slate-900">{count.toLocaleString('ko-KR')}건</span>
            </div>
          ))}
        </div>
        {preview.months.length > 0 && (
          <p className="mt-3 text-xs text-slate-600">
            파일의 기준 월 {preview.months.length <= 3
              ? preview.months.join(', ')
              : preview.months[0] + ' ~ ' + preview.months.at(-1) + ' · ' + preview.months.length + '개월'}
          </p>
        )}
        {preview.warnings.map(warning => <p key={warning} className="mt-2 text-xs text-amber-800">{warning}</p>)}
        {errors.length > 0 && (
          <div role="alert" className="mt-4 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
            <p className="font-semibold">{preview.pdf ? 'PDF 추출 결과에서 오류를 확인한 후 다시 검증하세요.' : '아래 오류를 수정한 파일을 다시 선택하세요.'}</p>
            <ul className="mt-2 max-h-44 list-disc space-y-1 overflow-y-auto pl-5">
              {errors.slice(firstError, lastError).map(({ row, fields }) => (
                <li key={row}>{row}{rowUnit} · {fields.map(({ field, message }) => fieldLabel(kind, field) + ' ' + message).join(' / ')}</li>
              ))}
            </ul>
            {errors.length > pageSize && (
              <div className="mt-3 flex items-center gap-2 text-xs">
                <button type="button" className={SECONDARY} disabled={!errorPage} onClick={() => setErrorPage(errorPage - 1)}>이전 오류</button>
                <span aria-live="polite">{firstError + 1}–{lastError} / {errors.length}행</span>
                <button type="button" className={SECONDARY} disabled={lastError === errors.length} onClick={() => setErrorPage(errorPage + 1)}>다음 오류</button>
              </div>
            )}
          </div>
        )}
      </div>
      {changes.length > 0 && (
        <div className="border-t border-slate-200">
          <div className="px-4 pt-4 sm:px-5">
            <SectionTitle>갱신되는 값</SectionTitle>
            {preview.updated > changes.length && <p className="mb-3 text-xs text-slate-600">갱신 대상 중 처음 {changes.length}행을 표시합니다.</p>}
          </div>
          <DataTable columns={[preview.pdf ? '원본 쪽' : '파일 행', '기준 월', '대상', '항목',
            { label: '기존 값', numeric: true }, { label: '변경 값', numeric: true }]}>
            {changes.flatMap(change => Object.entries(change.fields).map(([field, values]) => (
              <tr key={change.row + '-' + field}>
                <td className={CELL}>{change.row}{rowUnit}</td>
                <td className={CELL}>{change.month}</td>
                <td className={CELL}>{change.name || KINDS[kind].label}</td>
                <td className={CELL}>{fieldLabel(kind, field)}</td>
                <td className={NUMBER_CELL + ' text-slate-600'}>{displayValue(kind, field, values.before, true)}</td>
                <td className={NUMBER_CELL + ' bg-brand-50 font-medium text-brand-800'}>{displayValue(kind, field, values.after, true)}</td>
              </tr>
            )))}
          </DataTable>
        </div>
      )}
      {columns.length > 0 && (
        <details className="border-t border-slate-200" open={changes.length === 0}>
          <summary className="cursor-pointer px-4 py-3 text-sm font-medium text-slate-700 sm:px-5">
            검증 통과 행 예시 · {preview.preview.length}행
          </summary>
          <DataTable columns={columns.map(field => fieldLabel(kind, field))}>
            {preview.preview.map((row, index) => (
              <tr key={index}>
                {columns.map(field => <td key={field} className={CELL}>{displayValue(kind, field, row[field], true)}</td>)}
              </tr>
            ))}
          </DataTable>
        </details>
      )}
    </Card>
  )
}

export default function InternalData() {
  const { user } = useAuth()
  const canWrite = ['OWNER', 'ADMIN', 'MEMBER'].includes(user?.role)
  const [month, setMonth] = useState(() => KST_MONTH.format(new Date()))
  const [kind, setKind] = useState('financial_monthly')
  const [tab, setTab] = useState('data')
  const showData = tab === 'data'
  const showHistory = tab === 'history' || tab === 'changes'
  const showRegistration = showData || tab === 'upload' || showHistory
  const [summary, setSummary] = useState(null)
  const [rows, setRows] = useState(null)
  const [page, setPage] = useState(1)
  const [recordPage, setRecordPage] = useState(null)
  const [uploads, setUploads] = useState(null)
  const [changes, setChanges] = useState(null)
  const [form, setForm] = useState(null)
  const [editing, setEditing] = useState(null)
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const [assistantOpen, setAssistantOpen] = useState(false)
  const [pdfEdits, setPdfEdits] = useState({})
  const [pdfNeedsValidation, setPdfNeedsValidation] = useState(false)
  const [busy, setBusy] = useState('')
  const requestInProgress = useRef(false)
  const [revision, setRevision] = useState(0)
  const [feedback, setFeedback] = useState({ message: '', error: '' })
  const [loadErrors, setLoadErrors] = useState({})
  const dataHeading = useRef(null)
  const focusOnKindChange = useRef(false)
  const config = KINDS[kind]
  const showMargin = kind === 'financial_monthly' || kind === 'product_monthly'
  const dataColumns = config.fields.map(([, label, type]) => {
    if (type === 'money') return { label: label + ' (원)', numeric: true }
    if (type === 'number') return { label: label + ' (원/USD)', numeric: true }
    return label
  })
  const isPdf = file?.name.toLowerCase().endsWith('.pdf')
  const route = config.identity ? '/api/financial/records/' + kind : '/api/financial/monthly'
  const recordsPath = route + '?month=' + encodeURIComponent(month) + (config.identity ? '&page=' + page : '')
  const changesPath = '/api/financial/changes?month=' + encodeURIComponent(month)

  useEffect(() => {
    let active = true
    setSummary(null)
    setLoadErrors(previous => ({ ...previous, summary: '' }))
    if (month && showData) {
      api('/api/financial/summary?month=' + encodeURIComponent(month))
        .then(data => { if (active) setSummary(data) })
        .catch(error => { if (active) setLoadErrors(previous => ({ ...previous, summary: error.message })) })
    }
    return () => { active = false }
  }, [month, revision, showData])

  useEffect(() => {
    let active = true
    setRows(null)
    setRecordPage(null)
    setUploads(null)
    setChanges(null)
    setLoadErrors(previous => ({ ...previous, table: '' }))
    if (tab === 'history' || tab === 'changes' || (tab === 'data' && month)) {
      const path = tab === 'history' ? '/api/financial/uploads' : tab === 'changes' ? changesPath
        : recordsPath
      api(path)
        .then(data => {
          if (!active) return
          if (tab === 'history') setUploads(data)
          else if (tab === 'changes') setChanges(data)
          else if (!config.identity) setRows(data)
          else if (data.page > data.total_pages) setPage(data.total_pages)
          else {
            setRecordPage(data)
            setRows(data.items)
          }
        })
        .catch(error => { if (active) setLoadErrors(previous => ({ ...previous, table: error.message })) })
    }
    return () => { active = false }
  }, [tab, recordsPath, config.identity, month, revision, changesPath])

  const focusData = () => {
    dataHeading.current?.scrollIntoView({ block: 'start' })
    dataHeading.current?.focus({ preventScroll: true })
  }

  useEffect(() => {
    if (!focusOnKindChange.current) return
    focusOnKindChange.current = false
    focusData()
  }, [kind])

  const clearFeedback = () => setFeedback({ message: '', error: '' })
  const selectUploadFile = nextFile => {
    setFile(nextFile)
    setPreview(null)
    setPdfEdits({})
    setPdfNeedsValidation(false)
  }
  const changeView = (next, nextKind = kind) => {
    clearFeedback()
    if (next !== tab || nextKind !== kind) {
      setRows(null)
      setRecordPage(null)
      setAssistantOpen(false)
    }
    if (nextKind !== kind) setPage(1)
    setKind(nextKind)
    setTab(next)
    setForm(null)
    setEditing(null)
    if (next !== 'upload' || nextKind !== kind) {
      selectUploadFile(null)
    }
  }
  const viewReconciliationData = nextKind => {
    if (nextKind === kind) {
      focusData()
      return
    }
    focusOnKindChange.current = true
    changeView('data', nextKind)
  }

  const viewAssistantSource = (sourceMonth, source) => {
    setAssistantOpen(false)
    if (sourceMonth !== month) {
      setMonth(sourceMonth)
      setPage(1)
      setRows(null)
      setRecordPage(null)
    }
    if (source === 'changes') changeView('changes')
    else viewReconciliationData(source)
  }

  const openForm = (row = null) => {
    changeView('data')
    setEditing(row)
    setForm(Object.fromEntries(config.fields.map(([field]) => [field, row?.[field] ?? (field === 'currency' ? 'KRW' : '')])))
  }

  const goToPage = nextPage => {
    clearFeedback()
    setRows(null)
    setRecordPage(null)
    setForm(null)
    setEditing(null)
    setPage(nextPage)
    focusData()
  }

  const perform = async (action, operation) => {
    if (requestInProgress.current) return
    requestInProgress.current = true
    clearFeedback()
    setBusy(action)
    try {
      await operation()
    } catch (error) {
      setFeedback({ message: '', error: error.message })
    } finally {
      requestInProgress.current = false
      setBusy('')
    }
  }

  const changeCoverage = complete => perform('coverage', async () => {
    const reconciliation = await api('/api/financial/customer-coverage/' + month, {
      method: 'PUT', body: { complete },
    })
    setSummary(current => ({ ...current, reconciliation }))
    setFeedback({ error: '', message: '거래처 집계 범위를 저장했습니다.' })
  })

  const loadMoreChanges = () => perform('changes', async () => {
    const next = await api(changesPath + '&before_id=' + changes.next_before_id)
    setChanges(current => ({ items: [...current.items, ...next.items], next_before_id: next.next_before_id }))
  })

  const saveRow = event => {
    event.preventDefault()
    perform('save', async () => {
      const body = { month }
      for (const [field, label, type, required] of config.fields) {
        const value = String(form[field]).trim()
        if (!value && required) throw new Error(label + ' 값을 입력하세요.')
        if (value) {
          const parsed = type === 'text' ? value : Number(value)
          if (type !== 'text' && !Number.isFinite(parsed)) throw new Error(label + '에는 유한한 숫자를 입력하세요.')
          body[field] = parsed
        }
      }
      if (!config.identity && !editing && rows?.length) {
        if (!window.confirm('이 식별값의 데이터가 이미 있습니다. 기존 값을 갱신할까요?')) return
      }
      if (config.identity) body.expected_record_id = editing?.id ?? null
      let result
      try {
        result = await api(route, { method: 'POST', body })
      } catch (error) {
        if (!config.identity || editing || error.detail?.code !== 'record_exists') throw error
        if (!window.confirm('같은 식별값의 데이터가 이미 있습니다. 기존 값을 갱신할까요?')) return
        body.expected_record_id = error.detail.record_id
        result = await api(route, { method: 'POST', body })
      }
      setForm(null)
      setEditing(null)
      setRevision(value => value + 1)
      const analysis = result.pipeline ? ' · 분석 ' + result.pipeline.new_analyses + '건 생성' : ''
      setFeedback({ error: '', message: month + ' ' + config.label + ' 저장 완료' + analysis })
    })
  }

  const deleteRow = row => {
    if (!window.confirm((row[config.identity] || month) + ' 데이터를 삭제할까요?')) return
    perform('delete', async () => {
      await api(route + '/' + (config.identity ? row.id : row.month), { method: 'DELETE' })
      setForm(null)
      setEditing(null)
      setRevision(value => value + 1)
      setFeedback({ error: '', message: '데이터를 삭제했습니다.' })
    })
  }

  const canConfirmUpload = Boolean(file && preview?.data_kind === kind && preview.can_confirm && preview.preview_token && !pdfNeedsValidation)
  const upload = confirm => {
    if (!file || (confirm && !canConfirmUpload)) return
    return perform(confirm ? 'confirm' : 'preview', async () => {
      if (!confirm && !isPdf) setPreview(null)
      let result
      try {
        result = await uploadFinancialFile(file, kind, confirm ? preview.preview_token : null, isPdf ? pdfEdits : null)
      } catch (error) {
        if (confirm && isPdf) setPdfNeedsValidation(true)
        if (confirm && !isPdf) setPreview(null)
        throw error
      }
      if (!confirm) {
        setPreview(result)
        setPdfNeedsValidation(false)
        return
      }
      changeView('data')
      if (!result.months.includes(month) && result.months.length) {
        setPage(1)
        setMonth(result.months.at(-1))
      }
      setRevision(value => value + 1)
      const analysis = result.pipeline ? ' · 분석 ' + result.pipeline.new_analyses + '건 생성' : ''
      setFeedback({
        error: '', uploaded: true, message: '등록 완료 · 신규 ' + result.inserted + '건 · 갱신 ' + result.updated
          + '건 · 변경 없음 ' + result.unchanged + '건' + analysis
          + (result.warnings.length ? ' · ' + result.warnings.join(' / ') : ''),
      })
    })
  }

  const downloadTemplate = () => perform('template', async () => {
    const blob = await api('/api/financial/template?data_kind=' + encodeURIComponent(kind))
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'dayribbon_' + kind + '.xlsx'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  })

  return (
    <div className="min-w-0 space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-bold text-slate-900">내부 데이터 관리</h1>
            {user?.company_name && <Badge tone={user.company_name.startsWith('(데모)') ? 'purple' : 'slate'}>{user.company_name}</Badge>}
          </div>
          {showData && <p className="mt-2 text-sm font-medium text-brand-700">{monthLabel(month)} · {config.label}</p>}
        </div>
        <div className="flex flex-wrap items-end gap-2">
          {(showData || tab === 'changes' || tab === 'closing') && <label className="grid gap-1 text-xs font-medium text-slate-600">
            기준 월
            <input type="month" required min="0001-01" max="9999-12" className={INPUT} value={month} disabled={Boolean(busy)}
              onChange={event => {
                if (!event.target.value || !event.target.validity.valid) return
                setMonth(event.target.value)
                setPage(1)
                setSummary(null)
                setRows(null)
                setRecordPage(null)
                setChanges(null)
                setForm(null)
                setEditing(null)
                clearFeedback()
              }} />
          </label>}
          {canWrite && showData && (
            <button type="button" className={SECONDARY} disabled={Boolean(busy)} onClick={() => openForm()}>직접 입력</button>
          )}
        </div>
      </header>

      <nav aria-label="내부 데이터 관리" className="flex flex-wrap items-center gap-1 border-b border-slate-200 pb-1">
        {[['data', '등록 데이터'], ['history', '이력'], ['settlements', '외화 결제예정'],
          ['loans', '차입금 현황'], ['closing', '월별 마감']].map(([key, label]) => {
          const active = key === 'history' ? showHistory : tab === key
          return (
            <button key={key} type="button" disabled={Boolean(busy)} aria-current={active ? 'page' : undefined}
              onClick={() => changeView(key)}
              className={'min-h-10 rounded-lg px-3 py-2 text-sm font-medium '
                + (active ? 'bg-brand-50 text-brand-700' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900')}>
              {label}
            </button>
          )
        })}
        {canWrite && (
          <button type="button" disabled={Boolean(busy)} aria-current={tab === 'upload' ? 'page' : undefined}
            onClick={() => changeView('upload')} className={(tab === 'upload' ? SECONDARY : PRIMARY) + ' sm:ml-auto'}>
            파일 업로드
          </button>
        )}
      </nav>

      {showData && <div className="grid grid-cols-2 gap-2 sm:gap-3 xl:grid-cols-4">
        {Object.entries(KINDS).map(([key, item]) => {
          const data = summary?.[key]
          const countLabel = data
            ? (data.count ? data.count.toLocaleString('ko-KR') + '건 등록' : '미등록')
            : (loadErrors.summary ? '조회 실패' : '조회 중')
          return (
            <button key={key} type="button" aria-pressed={tab === 'data' && key === kind} disabled={Boolean(busy)}
              onClick={() => changeView('data', key)}
              className={'min-w-0 rounded-xl border p-3 text-left shadow-sm hover:border-brand-400 sm:p-4 '
                + (key === kind ? 'border-brand-300 bg-brand-50' : 'border-slate-200 bg-white')}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm font-semibold text-slate-900">{item.label}</span>
                {data?.needs_review && <Badge tone="amber">데이터 확인 필요</Badge>}
              </div>
              <div className="mt-3 text-lg font-semibold tabular-nums text-slate-900">{countLabel}</div>
              <div className="mt-1 text-xs text-slate-600">
                {data?.registered_at ? '최근 ' + KST.format(new Date(data.registered_at)) : data?.count ? '등록 시각 기록 없음' : '—'}
              </div>
            </button>
          )
        })}
      </div>}

      {showHistory && (
        <nav aria-label="이력 종류" className="flex flex-wrap gap-2">
          {[['history', '업로드 이력'], ['changes', '변경 이력']].map(([key, label]) => (
            <button key={key} type="button" disabled={Boolean(busy)} aria-current={tab === key ? 'page' : undefined}
              onClick={() => changeView(key)} className={tab === key ? PRIMARY : SECONDARY}>
              {label}
            </button>
          ))}
        </nav>
      )}

      {showRegistration && <ErrorBox error={feedback.error || loadErrors.summary || loadErrors.table} />}
      {feedback.message && (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          <p role="status">{feedback.message}</p>
          {feedback.uploaded && <button type="button" className="font-semibold underline" onClick={() => changeView('history')}>업로드 이력 보기</button>}
        </div>
      )}

      {showData && (
        <>
          {summary?.reconciliation && ['financial_monthly', 'customer_monthly'].includes(kind) && (
            <CustomerReconciliation data={summary.reconciliation} canWrite={canWrite}
              busy={Boolean(busy)} onCoverageChange={changeCoverage} onViewData={viewReconciliationData}
              assistantOpen={assistantOpen} onToggleAssistant={() => setAssistantOpen(open => !open)} />
          )}
          {assistantOpen && (
            <FinancialAssistant key={month + '/' + revision} month={month} kinds={KINDS} fieldLabel={fieldLabel}
              onClose={() => setAssistantOpen(false)} onViewSource={viewAssistantSource} />
          )}
          {canWrite && form && (
            <Card className="p-4 sm:p-5">
              <SectionTitle>{month} {config.label} {editing ? '수정' : '직접 입력'}</SectionTitle>
              <form onSubmit={saveRow} className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                {config.fields.map(([field, label, type, required]) => (
                  <label key={field} className="grid min-w-0 gap-1 text-xs font-medium text-slate-600">
                    {label}{type === 'money' ? ' (원)' : type === 'number' ? ' (원/USD)' : ''}{required && ' *'}
                    <input type={type === 'text' ? 'text' : 'number'} step="any" required={required}
                      readOnly={editing && config.identity === field} disabled={Boolean(busy)}
                      value={form[field]} onChange={event => setForm({ ...form, [field]: event.target.value })} className={INPUT + ' w-full'} />
                  </label>
                ))}
                <div className="col-span-full flex gap-2">
                  <button type="submit" className={PRIMARY} disabled={Boolean(busy) || rows === null}>{busy === 'save' ? '저장 중…' : '저장'}</button>
                  <button type="button" className={SECONDARY} disabled={Boolean(busy)} onClick={() => { setForm(null); setEditing(null) }}>취소</button>
                </div>
              </form>
            </Card>
          )}
          <Card id="registered-data" role="region" aria-labelledby="registered-data-heading" className="overflow-hidden">
            <div className="space-y-3 p-4 sm:px-5">
              <h2 id="registered-data-heading" ref={dataHeading} tabIndex={-1}
                className="scroll-mt-20 rounded text-sm font-semibold text-slate-800 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-brand-600">{config.label}</h2>
              {recordPage && <RecordsPagination result={recordPage} position="표 위" busy={Boolean(busy)} onPageChange={goToPage} />}
              {rows?.length > 0 && <p className="text-xs text-slate-600 sm:hidden">표를 좌우로 밀어 나머지 열을 확인하세요.</p>}
            </div>
            {rows === null ? (!loadErrors.table && <Loading />) : rows.length === 0 ? (
              <EmptyState title="선택한 월에 등록된 데이터가 없습니다" desc={canWrite ? '직접 입력하거나 파일을 업로드하세요.' : undefined} />
            ) : (
              <>
                <DataTable scrollLabel={config.label + ' 표'} columns={[...dataColumns,
                  ...(showMargin ? [{ label: '수익률 (%)', numeric: true }] : []),
                  '마지막 등록', '등록 방식', ...(canWrite ? ['관리'] : [])]}>
                  {rows.map(row => (
                    <tr key={row.id} className="hover:bg-slate-50">
                      {config.fields.map(([field, , type]) => {
                        const numeric = type === 'money' || type === 'number'
                        const value = row[field]
                        return <td key={field} className={numeric ? NUMBER_CELL : CELL}>
                          {value == null || value === '' ? '—' : numeric ? EXACT_NUMBER.format(value) : value}
                        </td>
                      })}
                      {showMargin && (
                        <td className={NUMBER_CELL}>{row.revenue ? fmtNum(100 * (kind === 'financial_monthly' ? row.operating_profit : row.revenue - row.cost) / row.revenue) : '—'}</td>
                      )}
                      <td className={CELL + ' text-xs text-slate-600'}>{row.registered_at ? KST.format(new Date(row.registered_at)) : '—'}</td>
                      <td className={CELL + ' text-xs text-slate-600'}>{METHODS[row.registration_method] || '기록 없음'}</td>
                      {canWrite && (
                        <td className={CELL}>
                          <button type="button" disabled={Boolean(busy)} onClick={() => openForm(row)} className="mr-3 text-xs font-medium text-brand-700 hover:underline">수정</button>
                          <button type="button" disabled={Boolean(busy)} onClick={() => deleteRow(row)} className="text-xs font-medium text-rose-700 hover:underline">삭제</button>
                        </td>
                      )}
                    </tr>
                  ))}
                </DataTable>
                {recordPage?.total_pages > 1 && (
                  <div className="border-t border-slate-200 p-4 sm:px-5">
                    <RecordsPagination result={recordPage} position="표 아래" busy={Boolean(busy)} onPageChange={goToPage} />
                  </div>
                )}
                {!config.identity && summary?.[kind]?.count > rows.length && (
                  <p className="border-t border-slate-200 px-4 py-3 text-xs text-slate-600">전체 {summary[kind].count}건 중 처음 {rows.length}건을 표시합니다.</p>
                )}
              </>
            )}
          </Card>
        </>
      )}

      {tab === 'upload' && canWrite && (
        <>
          <Card className="p-4 sm:p-5">
            <h2 className="mb-3 text-base font-semibold text-slate-900">등록할 파일 선택</h2>
            <div className="grid items-end gap-3 lg:grid-cols-[minmax(140px,1fr)_minmax(200px,2fr)_auto]">
              <div className="grid gap-1 text-xs font-medium text-slate-600">
                <label htmlFor="upload-data-kind">데이터 종류</label>
                <select id="upload-data-kind" value={kind} disabled={Boolean(busy)} className={INPUT}
                  onChange={event => changeView('upload', event.target.value)}>
                  {Object.entries(KINDS).map(([key, item]) => <option key={key} value={key}>{item.label}</option>)}
                </select>
              </div>
              <div className="grid min-w-0 gap-1 text-xs font-medium text-slate-600">
                <label htmlFor="financial-upload-file">파일 선택 {kind === 'financial_monthly' ? '(.xlsx, .csv, .pdf)' : '(.xlsx, .csv)'}</label>
                <input id="financial-upload-file" key={kind} type="file" accept={kind === 'financial_monthly' ? '.xlsx,.csv,.pdf' : '.xlsx,.csv'} disabled={Boolean(busy)}
                  onChange={event => { selectUploadFile(event.target.files?.[0] || null); clearFeedback() }}
                  className={INPUT + ' w-full min-w-0 file:mr-2 file:rounded file:border-0 file:bg-brand-50 file:px-2 file:text-brand-700'} />
              </div>
              <button type="button" className={SECONDARY + ' justify-self-start'} disabled={Boolean(busy)} onClick={downloadTemplate}>Excel 양식 받기</button>
            </div>
            {!isPdf && <p className="mt-3 text-xs text-slate-600">
              Excel·CSV의 필수 컬럼은 월, {config.fields.filter(([, , , required]) => required).map(([, label]) => label).join(', ')}입니다.
              CSV는 UTF-8과 CP949를 지원합니다. 비어 있는 선택 항목은 기존 값을 유지합니다.
            </p>}
            {kind === 'financial_monthly' && <p className="mt-2 text-xs text-slate-600">
              PDF는 텍스트를 선택할 수 있고 기간과 원화 단위가 표시된 월별 손익계산서를 사용하세요. 연간·분기·누계 자료와 스캔 이미지는 등록할 수 없습니다.
            </p>}
            {!preview && (
              <button type="button" className={PRIMARY + ' mt-4'} disabled={!file || Boolean(busy)} onClick={() => upload(false)}>
                {busy === 'preview' ? '검증 중…' : '검증 및 미리보기'}
              </button>
            )}
          </Card>
          {preview?.pdf && (
            <PdfAmounts pdf={preview.pdf} edits={pdfEdits} disabled={Boolean(busy)}
              errors={pdfNeedsValidation || preview.pdf.blocked_reason ? [] : preview.errors.flatMap(({ fields }) => fields)}
              onEdit={(field, value) => {
                setPdfEdits(current => ({ ...current, [field]: value }))
                setPdfNeedsValidation(true)
                clearFeedback()
              }}>
              {pdfNeedsValidation && (
                <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-slate-200 pt-4">
                  <button type="button" className={PRIMARY} disabled={Boolean(busy)} onClick={() => upload(false)}>
                    {busy === 'preview' ? '검증 중…' : '다시 검증'}
                  </button>
                  <p role="status" className="text-sm text-amber-800">등록을 확정하려면 금액을 다시 검증하세요.</p>
                </div>
              )}
            </PdfAmounts>
          )}
          {preview && !pdfNeedsValidation && !preview.pdf?.blocked_reason && (
            <UploadPreview key={preview.filename + preview.preview_token} preview={preview} />
          )}
          {canConfirmUpload && (
            <Card className="flex flex-wrap items-center justify-between gap-3 border-brand-200 bg-brand-50 p-4 sm:p-5">
              <p className="max-w-xl text-sm text-slate-800">
                {preview.updated > 0
                  ? '확정하면 기존 데이터 ' + fmtNum(preview.updated) + '건에 미리보기의 변경 값이 반영됩니다.'
                  : '미리보기를 확인한 뒤 등록을 확정하세요.'}
              </p>
              <button type="button" className={PRIMARY} disabled={Boolean(busy)} onClick={() => upload(true)}>
                {busy === 'confirm' ? '등록 중…' : '등록 확정'}
              </button>
            </Card>
          )}
        </>
      )}

      {tab === 'history' && (
        <Card className="overflow-hidden">
          <div className="p-4 sm:px-5"><SectionTitle className="mb-0">최근 업로드 이력</SectionTitle></div>
          {uploads === null ? (!loadErrors.table && <Loading />) : uploads.length === 0 ? (
            <EmptyState title="업로드 이력이 없습니다" />
          ) : (
            <DataTable columns={['파일명', '데이터 종류', '상태', '신규', '갱신', '변경 없음', '오류 행', '등록자', '등록 시각', '처리 상세']}>
              {uploads.map(item => (
                <tr key={item.id}>
                  <td className={CELL + ' font-medium'}>{item.filename}</td>
                  <td className={CELL}>{item.data_kind_label}</td>
                  <td className={CELL}><Badge tone={item.status === '완료' ? 'green' : item.status === '오류' ? 'red' : 'amber'}>{item.status}</Badge></td>
                  {[item.inserted, item.updated, item.unchanged, item.error_count].map((value, index) => (
                    <td key={index} className={CELL + ' tabular-nums'}>{value?.toLocaleString('ko-KR') ?? '—'}</td>
                  ))}
                  <td className={CELL}>{item.uploaded_by || '—'}</td>
                  <td className={CELL + ' text-xs text-slate-600'}>{item.created_at ? KST.format(new Date(item.created_at)) : '—'}</td>
                  <td className="min-w-32 px-3 py-2.5 text-xs">
                    {item.error || item.warnings ? (
                      <details>
                        <summary className="cursor-pointer font-medium text-brand-700">{item.error ? '실패 원인' : '경고 보기'}</summary>
                        <p className="mt-1 max-w-xs break-words text-slate-700">{item.error || item.warnings}</p>
                      </details>
                    ) : '—'}
                  </td>
                </tr>
              ))}
            </DataTable>
          )}
        </Card>
      )}
      {tab === 'changes' && (
        <ChangeHistory changes={changes} month={month} failed={Boolean(loadErrors.table)}
          busy={Boolean(busy)} onLoadMore={loadMoreChanges} />
      )}
      {['settlements', 'loans'].includes(tab) && <WorkspaceRecords key={tab} mode={tab} canWrite={canWrite} />}
      {tab === 'closing' && <MonthlyClosing key={month} month={month} canWrite={canWrite} />}
    </div>
  )
}
