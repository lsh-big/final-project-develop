import React, { useEffect, useState } from 'react'
import { api } from '../api'
import { Badge, Card, EmptyState, ErrorBox, Loading, SectionTitle } from '../components/ui'

const BASE = '/api/financial/workspace'
const BUTTON = 'rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50'
const PRIMARY = 'rounded-lg bg-brand-600 px-3 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-50'
const INPUT = 'w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 disabled:bg-slate-50'
const CELL = 'whitespace-nowrap px-3 py-2.5'
const SEOUL_DATE = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Seoul', dateStyle: 'short' })
const SEOUL_TIME = new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', dateStyle: 'medium', timeStyle: 'short' })
const DIRECTIONS = { receive: '수취', pay: '지급' }
const RATE_TYPES = { fixed: '고정', variable: '변동' }
const PAYMENT_STATUSES = { pending: '예정', completed: '완료' }
const CLOSE_STATUSES = { open: ['마감 전', 'slate'], closed: ['마감 확인', 'green'], review: ['재확인 필요', 'amber'] }
const CHECK_LABELS = {
  financial_monthly: '월별 재무', product_monthly: '제품별 실적', customer_monthly: '거래처별 실적',
  material_purchase: '원자재 구매', reconciliation: '거래처 매출 대사',
}
const RECONCILIATION_STATUS = {
  matched: '합계 일치', mismatch: '합계 불일치', unconfirmed: '범위 미확인',
  missing: '자료 부족', ambiguous: '월별 재무 중복',
}
const HEATMAP_STATUS = {
  ready: { mark: '✓', label: '등록·일치', tone: 'green', style: 'bg-emerald-50 text-emerald-800 hover:bg-emerald-100' },
  review: { mark: '!', label: '확인 필요', tone: 'amber', style: 'bg-amber-50 text-amber-800 hover:bg-amber-100' },
  missing: { mark: '−', label: '미등록·자료 부족', tone: 'slate', style: 'bg-slate-100 text-slate-700 hover:bg-slate-200' },
}

function addDays(value, days) {
  const date = new Date(value + 'T00:00:00Z')
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}

function decimal(value) {
  const unsigned = value.replace(/^-/, '')
  const [whole, fraction = ''] = unsigned.split('.')
  const digits = fraction.replace(/0+$/, '')
  return (value.startsWith('-') ? '−' : '') + BigInt(whole).toLocaleString('ko-KR') + (digits ? '.' + digits : '')
}

function amount(value, currency) {
  return currency + ' ' + decimal(value)
}

function Table({ columns, children, scrollLabel }) {
  return (
    <div className="overflow-x-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-600"
      role={scrollLabel ? 'region' : undefined} aria-label={scrollLabel} tabIndex={scrollLabel ? 0 : undefined}>
      <table className="w-full text-left text-sm">
        <thead className="bg-slate-50 text-xs text-slate-600">
          <tr>{columns.map(label => <th key={label} scope="col" className={CELL + ' font-medium'}>{label}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-slate-100">{children}</tbody>
      </table>
    </div>
  )
}

const SETTLEMENT_FIELDS = [
  { key: 'counterparty', label: '거래처', maxLength: 200 },
  { key: 'direction', label: '수취·지급', options: DIRECTIONS },
  { key: 'currency', label: '외화 통화 코드', pattern: '[A-Za-z]{3}', maxLength: 3 },
  { key: 'amount', label: '외화 원금', type: 'number', min: '0.01', step: '0.01' },
  { key: 'due_on', label: '결제 예정일', type: 'date' },
  { key: 'status', label: '결제 상태', options: PAYMENT_STATUSES },
]

const LOAN_FIELDS = [
  { key: 'loan_ref', label: '차입 식별자', maxLength: 60 },
  { key: 'lender', label: '대출 기관', maxLength: 200 },
  { key: 'currency', label: '차입 통화 코드', pattern: '[A-Za-z]{3}', maxLength: 3 },
  { key: 'balance', label: '차입 잔액', type: 'number', min: '0', step: '0.01' },
  { key: 'rate', label: '적용 연이율 (%)', type: 'number', min: '0', max: '100', step: '0.0001' },
  { key: 'rate_type', label: '금리 유형', options: RATE_TYPES },
  { key: 'as_of', label: '잔액 기준일', type: 'date' },
  { key: 'repricing_on', label: '다음 금리 재산정일', type: 'date', optional: true },
]

function RecordForm({ settlement, entry, busy, onChange, onSave, onCancel }) {
  const fields = settlement ? SETTLEMENT_FIELDS : LOAN_FIELDS
  const visible = fields.filter(field => field.key !== 'repricing_on' || entry.rate_type === 'variable')
  return (
    <Card className="p-4 sm:p-5">
      <SectionTitle>{settlement ? '외화 결제예정' : '차입 잔액'} {entry.id ? '수정' : '등록'}</SectionTitle>
      <form onSubmit={onSave} className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {visible.map(({ key, label, options, optional, ...attributes }) => (
          <label key={key} className="grid min-w-0 gap-1 text-xs font-medium text-slate-600">
            {label}{optional ? ' (선택)' : ''}
            {options ? (
              <select className={INPUT} disabled={busy} value={entry[key]} onChange={event => onChange(key, event.target.value)}>
                {Object.entries(options).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
              </select>
            ) : (
              <input className={INPUT} disabled={busy} required={!optional}
                value={entry[key]} onChange={event => onChange(key, event.target.value)}
                {...attributes} {...(key === 'repricing_on' ? { min: entry.as_of } : {})} />
            )}
          </label>
        ))}
        <div className="col-span-full flex gap-2">
          <button type="submit" className={PRIMARY} disabled={busy}>{busy ? '저장 중…' : '저장'}</button>
          <button type="button" className={BUTTON} disabled={busy} onClick={onCancel}>취소</button>
        </div>
      </form>
    </Card>
  )
}

function Repricing({ item }) {
  if (item.rate_type === 'fixed' || !item.repricing_on) return item.rate_type === 'variable' ? '미정' : '—'
  const days = item.repricing_days
  return (
    <div className="flex items-center gap-2">
      {item.repricing_on}
      {days !== null && days < 0 && <Badge tone="amber">일정 지남</Badge>}
      {days !== null && days >= 0 && days <= 30 && <Badge tone="amber">{days === 0 ? '기준일' : days + '일 후'}</Badge>}
    </div>
  )
}

export function WorkspaceRecords({ mode, canWrite }) {
  const settlement = mode === 'settlements'
  const today = SEOUL_DATE.format(new Date())
  const [start, setStart] = useState(today)
  const [end, setEnd] = useState(() => addDays(today, 29))
  const [asOf, setAsOf] = useState(today)
  const [status, setStatus] = useState('pending')
  const [entry, setEntry] = useState(null)
  const [response, setResponse] = useState(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [loadFailed, setLoadFailed] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const base = BASE + '/' + mode
  const path = settlement
    ? (start && end && start <= end ? base + '?start=' + start + '&end=' + end : null)
    : (asOf ? base + '?as_of=' + asOf : null)
  const data = response?.path === path ? response.value : null
  const items = data?.items.filter(item => !settlement || item.status === status) || []

  useEffect(() => {
    let active = true
    setLoadFailed(false)
    if (path) {
      api(path).then(value => {
        if (active) setResponse({ path, value })
      }).catch(issue => {
        if (active) {
          setLoadFailed(true)
          setError(issue.message)
        }
      })
    }
    return () => { active = false }
  }, [path, refresh])

  const selectDate = (setter, value) => {
    setter(value)
    setError('')
    setMessage('')
  }

  const openEntry = row => {
    setError('')
    setMessage('')
    const defaults = settlement
      ? { counterparty: '', direction: 'receive', currency: 'USD', amount: '', due_on: start || today, status: 'pending' }
      : { loan_ref: '', lender: '', currency: 'KRW', balance: '', rate: '', rate_type: 'fixed', as_of: asOf || today, repricing_on: '' }
    const fields = settlement ? SETTLEMENT_FIELDS : LOAN_FIELDS
    setEntry(row ? { ...Object.fromEntries(fields.map(({ key }) => [key, row[key] ?? ''])), id: row.id } : defaults)
  }

  const perform = async (action, success) => {
    if (busy) return
    setBusy(true)
    setError('')
    setMessage('')
    try {
      await action()
      setMessage(success)
      setRefresh(value => value + 1)
    } catch (issue) {
      setError(issue.message)
    } finally {
      setBusy(false)
    }
  }

  const saveEntry = event => {
    event.preventDefault()
    const { id, ...body } = entry
    if (!settlement) body.repricing_on = body.rate_type === 'variable' && body.repricing_on ? body.repricing_on : null
    const outside = settlement ? body.due_on < start || body.due_on > end : body.as_of > asOf
    perform(async () => {
      await api(base + (id ? '/' + id : ''), { method: id ? 'PUT' : 'POST', body })
      if (settlement) setStatus(body.status)
      setEntry(null)
    }, outside ? '저장했습니다. 현재 조회 범위 밖의 날짜입니다.' : '저장했습니다.')
  }

  const remove = item => {
    if (!window.confirm((settlement ? '이 결제예정 건' : '선택한 기준일의 차입 잔액 기록') + '을 삭제할까요?')) return
    perform(async () => {
      await api(base + '/' + item.id, { method: 'DELETE' })
      if (entry?.id === item.id) setEntry(null)
    }, '삭제했습니다.')
  }

  const complete = item => perform(async () => {
    await api(base + '/' + item.id + '/complete', { method: 'PATCH' })
    if (entry?.id === item.id) setEntry(null)
  }, '결제 완료로 기록했습니다.')

  return (
    <div className="space-y-4">
      <Card className="p-4 sm:p-5">
        <SectionTitle right={canWrite && <button type="button" className={PRIMARY} disabled={busy}
          onClick={() => openEntry()}>{settlement ? '결제예정 등록' : '차입 잔액 등록'}</button>}>
          {settlement ? '외화 결제예정' : '차입금 현황'}
        </SectionTitle>
        <div className="flex flex-wrap items-end gap-3">
          {settlement ? (
            <>
              <label className="grid gap-1 text-xs font-medium text-slate-600">조회 시작일
                <input className={INPUT} type="date" value={start} disabled={busy} onChange={event => selectDate(setStart, event.target.value)} />
              </label>
              <label className="grid gap-1 text-xs font-medium text-slate-600">조회 종료일
                <input className={INPUT} type="date" value={end} min={start || undefined} disabled={busy} onChange={event => selectDate(setEnd, event.target.value)} />
              </label>
              <button type="button" className={BUTTON} disabled={busy} onClick={() => {
                selectDate(setStart, today)
                setEnd(addDays(today, 29))
              }}>향후 30일</button>
            </>
          ) : (
            <label className="grid gap-1 text-xs font-medium text-slate-600">조회 기준일
              <input className={INPUT} type="date" value={asOf} disabled={busy} onChange={event => selectDate(setAsOf, event.target.value)} />
            </label>
          )}
        </div>
        <p className="mt-3 text-xs text-slate-600">{settlement
          ? '결제 예정일이 조회 기간에 속하는 건을 표시합니다. 예정 합계에는 완료 건이 제외됩니다.'
          : '차입 식별자별로 조회 기준일과 같거나 이전에 등록된 가장 최근 잔액을 표시합니다. 잔액이 0이면 상환 완료로 볼 수 있습니다.'}</p>
      </Card>
      <ErrorBox error={error || (!path && '유효한 조회 날짜를 선택하세요.')} />
      {message && <p role="status" className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">{message}</p>}
      {canWrite && entry && (
        <RecordForm settlement={settlement} entry={entry} busy={busy}
          onChange={(key, value) => setEntry(current => ({ ...current, [key]: value }))}
          onSave={saveEntry} onCancel={() => setEntry(null)} />
      )}
      {data === null ? (path && !loadFailed && <Card><Loading /></Card>) : (
        <>
          {data.totals.length > 0 && (!settlement || status === 'pending') && (
            <Card className="overflow-hidden">
              <div className="px-4 pt-4"><SectionTitle>{settlement ? '통화별 예정 합계' : '통화별 차입 잔액'}</SectionTitle></div>
              <Table columns={settlement ? ['통화', '수취 예정', '지급 예정', '순수취 예정'] : ['통화', '잔액 합계']}>
                {data.totals.map(total => (
                  <tr key={total.currency}>
                    <td className={CELL + ' font-semibold'}>{total.currency}</td>
                    {(settlement ? ['receive', 'pay', 'net'] : ['balance']).map(key => (
                      <td key={key} className={CELL + ' tabular-nums'}>{decimal(total[key])}</td>
                    ))}
                  </tr>
                ))}
              </Table>
            </Card>
          )}
          <Card className="overflow-hidden">
            <div className="p-4">
              <SectionTitle className="mb-0" right={settlement && (
                <div className="flex gap-2" aria-label="결제 상태">
                  {Object.entries(PAYMENT_STATUSES).map(([value, label]) => (
                    <button key={value} type="button" aria-pressed={status === value} disabled={busy}
                      className={status === value ? PRIMARY : BUTTON} onClick={() => setStatus(value)}>{label}</button>
                  ))}
                </div>
              )}>{settlement ? '결제 목록' : '차입 건별 잔액'}</SectionTitle>
            </div>
            {items.length === 0 ? (
              <EmptyState title={settlement ? '조회 기간에 ' + PAYMENT_STATUSES[status] + ' 결제 건이 없습니다' : '이 기준일에 조회할 차입 잔액이 없습니다'} />
            ) : (
              <Table columns={[...(settlement ? ['결제 예정일', '거래처', '구분', '외화 원금']
                : ['차입 식별자', '대출 기관', '잔액 기준일', '차입 잔액', '연이율', '금리 유형', '다음 재산정일']),
                ...(canWrite ? ['관리'] : [])]}>
                {items.map(item => (
                  <tr key={item.id}>
                    {(settlement ? [item.due_on, item.counterparty, DIRECTIONS[item.direction], amount(item.amount, item.currency)]
                      : [item.loan_ref, item.lender, item.as_of, amount(item.balance, item.currency),
                        decimal(item.rate) + '%', RATE_TYPES[item.rate_type]]).map((value, index) => (
                      <td key={index} className={CELL}>{value}</td>
                    ))}
                    {!settlement && <td className={CELL}><Repricing item={item} /></td>}
                    {canWrite && (
                      <td className={CELL + ' space-x-3'}>
                        {settlement && item.status === 'pending' && <button type="button" disabled={busy}
                          className="text-xs font-medium text-brand-700 hover:underline" onClick={() => complete(item)}>완료 처리</button>}
                        <button type="button" disabled={busy} className="text-xs font-medium text-brand-700 hover:underline"
                          onClick={() => openEntry(item)}>수정</button>
                        <button type="button" disabled={busy} className="text-xs font-medium text-rose-700 hover:underline"
                          onClick={() => remove(item)}>삭제</button>
                      </td>
                    )}
                  </tr>
                ))}
              </Table>
            )}
          </Card>
        </>
      )}
    </div>
  )
}

function comparisonLabel({ status, difference }) {
  const label = RECONCILIATION_STATUS[status]
  return status === 'mismatch' ? label + ' · ' + Math.abs(difference).toLocaleString('ko-KR') + '원 차이' : label
}

function closingHeatmapCell(kind, item) {
  if (kind === 'reconciliation') {
    const status = item.status === 'matched' ? 'ready' : item.status === 'missing' ? 'missing' : 'review'
    return { ...HEATMAP_STATUS[status], detail: comparisonLabel(item) }
  }
  const status = !item.count ? 'missing' : item.needs_review ? 'review' : 'ready'
  const detail = item.count ? item.count.toLocaleString('ko-KR') + '건 등록' : '미등록'
  return { ...HEATMAP_STATUS[status], detail: detail + (item.needs_review ? ' · 확인 필요' : '') }
}

function ClosingHeatmap({ items, selectedMonth, onNavigate }) {
  return (
    <section className="border-b border-slate-200 px-4 pb-4 sm:px-5" aria-labelledby="closing-heatmap-title">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <h4 id="closing-heatmap-title" className="text-sm font-semibold text-slate-800">월별 상태 히트맵</h4>
        <ul aria-label="상태 범례" className="flex flex-wrap gap-1.5">
          {Object.values(HEATMAP_STATUS).map(({ mark, label, tone }) => (
            <li key={label}><Badge tone={tone}>{mark} {label}</Badge></li>
          ))}
          <li><Badge tone="purple">↻ 마감 후 변경</Badge></li>
        </ul>
      </div>
      <div role="region" aria-labelledby="closing-heatmap-title" tabIndex={0}
        className="overflow-x-auto scroll-pl-28 rounded focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-600">
        <table className="w-full border-separate border-spacing-0 text-sm">
          <thead>
            <tr>
              <th scope="col" className="sticky left-0 z-10 bg-white py-2 pr-3 text-left text-xs font-medium text-slate-600">자료</th>
              {items.map(({ month }) => (
                <th key={month} scope="col" aria-label={month} aria-current={month === selectedMonth ? 'true' : undefined}
                  className={'px-1 py-2 text-xs tabular-nums ' + (month === selectedMonth
                    ? 'font-semibold text-brand-700' : 'font-medium text-slate-600')}>
                  {month.slice(2).replace('-', '.')}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Object.entries(CHECK_LABELS).map(([kind, label]) => {
              const title = kind === 'reconciliation' ? '매출 기록 비교' : label
              return (
                <tr key={kind}>
                  <th scope="row" className="sticky left-0 z-10 whitespace-nowrap bg-white pr-3 text-left text-xs font-medium text-slate-700">
                    {title}
                  </th>
                  {items.map(({ month, checklist, changed_items: changes }) => {
                    const cell = closingHeatmapCell(kind, checklist[kind])
                    const changed = changes.includes(kind)
                    const description = month + ' ' + title + ' · ' + cell.detail + (changed ? ' · 마감 후 변경' : '')
                    return (
                      <td key={month} className="p-0.5">
                        <button type="button" aria-label={description} title={description}
                          onClick={() => onNavigate(month, kind)}
                          className={'flex h-11 w-full min-w-11 items-center justify-center gap-0.5 rounded-md font-semibold '
                            + 'focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-600 ' + cell.style}>
                          <span aria-hidden="true">{cell.mark}</span>
                          {changed && <span aria-hidden="true" className="text-violet-800">↻</span>}
                        </button>
                      </td>
                    )
                  })}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}

export function ClosingOverview({ selectedMonth, revision, onNavigate }) {
  const [items, setItems] = useState(null)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const kinds = Object.keys(CHECK_LABELS).filter(key => key !== 'reconciliation')
  const link = 'rounded text-left font-medium text-brand-700 underline underline-offset-2 hover:text-brand-900'

  useEffect(() => {
    let active = true
    setError('')
    api(BASE + '/closing')
      .then(data => { if (active) setItems(data.items) })
      .catch(issue => { if (active) setError(issue.message) })
    return () => { active = false }
  }, [revision, retry])

  return (
    <Card className="overflow-hidden">
      <div className="p-4 sm:p-5">
        <SectionTitle>최근 12개월 마감 현황</SectionTitle>
        <p className="text-sm text-slate-600">히트맵의 칸을 누르면 관련 자료를 열고, 상세 표의 기준 월을 누르면 마감 상세로 이동합니다.</p>
        <p className="mt-1 text-xs text-slate-600 md:hidden">좌우로 밀어 나머지 월을 확인하세요.</p>
        {error && (
          <div className="mt-3 space-y-2">
            <ErrorBox error={error} />
            <button type="button" className={BUTTON} onClick={() => setRetry(value => value + 1)}>다시 조회</button>
          </div>
        )}
      </div>
      {!error && items && <ClosingHeatmap items={items} selectedMonth={selectedMonth} onNavigate={onNavigate} />}
      {!error && (items === null ? <Loading /> : (
        <Table scrollLabel="최근 12개월 마감 현황" columns={[
          '기준 월', '마감 상태', ...kinds.map(kind => CHECK_LABELS[kind]), '매출 기록 비교', '마감 후 변경',
        ]}>
          {items.map(({ month, status, checklist, changed_items: changes }) => {
            const [label, tone] = CLOSE_STATUSES[status]
            const comparison = checklist.reconciliation.status
            const comparisonText = comparisonLabel(checklist.reconciliation)
            return (
              <tr key={month} className={month === selectedMonth ? 'bg-brand-50/60' : undefined}>
                <th scope="row" className={CELL}>
                  <button type="button" className={link} aria-current={month === selectedMonth ? 'true' : undefined}
                    aria-label={month + ' 마감 상세'} onClick={() => onNavigate(month, 'closing')}>{month}</button>
                </th>
                <td className={CELL}><Badge tone={tone}>{label}</Badge></td>
                {kinds.map(kind => {
                  const { count, needs_review: needsReview } = checklist[kind]
                  const issue = !count || needsReview
                  const text = !count ? '미등록' : needsReview ? '확인 필요' : count.toLocaleString('ko-KR') + '건 등록'
                  return (
                    <td key={kind} className={CELL}>
                      {issue ? (
                        <button type="button" className={link} aria-label={month + ' ' + CHECK_LABELS[kind] + ' ' + text}
                          onClick={() => onNavigate(month, kind)}>{text}</button>
                      ) : <span className="text-slate-700">{text}</span>}
                    </td>
                  )
                })}
                <td className={CELL}>
                  {comparison === 'matched' ? <Badge tone="green">{comparisonText}</Badge> : (
                    <button type="button" className={link}
                      aria-label={month + ' 매출 기록 비교 ' + comparisonText}
                      onClick={() => onNavigate(month, 'reconciliation')}>{comparisonText}</button>
                  )}
                </td>
                <td className={CELL + ' whitespace-normal'}>
                  {changes.length ? <button type="button" className={link}
                    aria-label={month + ' 마감 후 변경 확인'}
                    onClick={() => onNavigate(month, 'closing')}>{changes.map(key => CHECK_LABELS[key]).join(' · ')}</button> : '—'}
                </td>
              </tr>
            )
          })}
        </Table>
      ))}
    </Card>
  )
}

export function MonthlyClosing({ month, canWrite, onRefresh }) {
  const [state, setState] = useState(null)
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [busy, setBusy] = useState(false)
  const path = BASE + '/closing/' + encodeURIComponent(month)

  useEffect(() => {
    let active = true
    api(path).then(value => { if (active) setState(value) })
      .catch(issue => { if (active) setError(issue.message) })
    return () => { active = false }
  }, [path, refresh])

  const confirm = async event => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      setState(await api(path, { method: 'POST', body: { revision: state.revision, note } }))
      setNote('')
    } catch (issue) {
      setError(issue.message)
      setRefresh(value => value + 1)
    } finally {
      onRefresh()
      setBusy(false)
    }
  }

  if (!state) return error ? <ErrorBox error={error} /> : <Card><Loading /></Card>
  const [label, tone] = CLOSE_STATUSES[state.status]
  return (
    <div className="space-y-4">
      <Card className="overflow-hidden">
        <div className="p-4 sm:p-5">
          <SectionTitle right={
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={tone}>{label}</Badge>
              <button type="button" className={BUTTON} disabled={busy} onClick={() => {
                setError('')
                setRefresh(value => value + 1)
                onRefresh()
              }}>최신 상태 확인</button>
            </div>
          }>{month} 월별 마감</SectionTitle>
          <p className="text-sm text-slate-600">등록 현황과 매출 대사를 확인한 시점을 기록합니다. 이후 자료를 수정하면 해당 항목이 재확인 대상으로 표시됩니다.</p>
        </div>
        <Table columns={['확인 항목', '현재 상태', '마감 이후 변경']}>
          {Object.entries(CHECK_LABELS).map(([key, title]) => {
            const item = state.checklist[key]
            const result = key === 'reconciliation' ? RECONCILIATION_STATUS[item.status]
              : item.needs_review ? item.count + '건 · 확인 필요' : item.count ? item.count + '건 등록' : '미등록'
            return (
              <tr key={key}>
                <td className={CELL + ' font-medium'}>{title}</td>
                <td className={CELL}><Badge tone={state.issues.includes(key) ? 'amber' : 'green'}>{result}</Badge></td>
                <td className={CELL}>{state.changed_items.includes(key) ? <Badge tone="amber">재확인</Badge> : '—'}</td>
              </tr>
            )
          })}
        </Table>
      </Card>
      <ErrorBox error={error} />
      {state.last_confirmation && (
        <Card className="p-4 sm:p-5">
          <SectionTitle>최근 마감 기록</SectionTitle>
          <p className="text-sm text-slate-700">{state.last_confirmation.by} · {SEOUL_TIME.format(new Date(state.last_confirmation.at))}</p>
          {state.last_confirmation.note && <p className="mt-2 whitespace-pre-wrap break-words text-sm text-slate-600">{state.last_confirmation.note}</p>}
        </Card>
      )}
      {canWrite && state.status !== 'closed' && (
        <Card className="p-4 sm:p-5">
          <SectionTitle>{state.status === 'review' ? '마감 재확인' : '마감 확인'}</SectionTitle>
          {state.can_confirm ? (
            <form onSubmit={confirm} className="space-y-3">
              <label className="grid gap-1 text-xs font-medium text-slate-600">
                확인 메모 {state.issues.length ? '(확인 필요 항목이 있어 필수)' : '(선택)'}
                <textarea className={INPUT} rows={2} maxLength={500} required={state.issues.length > 0}
                  value={note} disabled={busy} onChange={event => setNote(event.target.value)} />
              </label>
              <button className={PRIMARY} type="submit" disabled={busy || (state.issues.length > 0 && !note.trim())}>
                {busy ? '저장 중…' : state.status === 'review' ? '재확인 기록' : '마감 기록'}
              </button>
            </form>
          ) : <p className="text-sm text-slate-600">선택한 월의 월별 재무 데이터가 한 건일 때 마감을 기록할 수 있습니다.</p>}
        </Card>
      )}
    </div>
  )
}
