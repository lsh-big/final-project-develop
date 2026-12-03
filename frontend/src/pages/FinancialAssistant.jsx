import React, { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { Badge, Card, ErrorBox } from '../components/ui'
import RevenueComparison from './RevenueComparison'

const QUESTIONS = {
  reconciliation: '총매출과 거래처별 매출 합계가 왜 달라?',
  changes: '이번 달에 무엇이 바뀌었어?',
}
const SOURCES = {
  financial_monthly: '월별 재무 보기',
  customer_monthly: '거래처별 실적 보기',
  changes: '변경 이력 보기',
}
const ACTIONS = { created: '등록', updated: '수정', deleted: '삭제', restored: '복원' }
const KST = new Intl.DateTimeFormat('ko-KR', {
  timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit',
})
const WON = new Intl.NumberFormat('ko-KR')
const BUTTON = 'rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50'

function changeValue(value, type) {
  if (value == null || value === '') return '—'
  if (type === 'money') return WON.format(value) + '원'
  if (type === 'number') return WON.format(value) + '원/USD'
  return String(value)
}

export default function FinancialAssistant({ month, kinds, fieldLabel, onClose, onViewSource, onRegisterMissing, registrationBusy }) {
  const [question, setQuestion] = useState('')
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const firstAction = useRef(null)
  const pending = useRef(false)

  useEffect(() => { firstAction.current?.focus() }, [])

  async function ask(value) {
    const trimmed = value.trim()
    if (pending.current || !trimmed) return
    pending.current = true
    setResult(null)
    setError('')
    setLoading(true)
    try {
      setResult(await api('/api/financial/assistant', { method: 'POST', body: { month, question: trimmed } }))
    } catch (failure) {
      setError(failure.message)
    } finally {
      pending.current = false
      setLoading(false)
    }
  }

  return (
    <Card id="financial-assistant" role="region" aria-labelledby="financial-assistant-heading" className="overflow-hidden border-brand-200">
      <div className="p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 id="financial-assistant-heading" className="text-base font-semibold text-slate-900">재무 분석 도우미</h2>
            <p className="mt-1 text-sm text-slate-600">선택한 월 {month}</p>
          </div>
          <button type="button" className={BUTTON} onClick={onClose}>닫기</button>
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <button type="button" ref={firstAction}
            className="rounded-lg bg-brand-600 px-3 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-50"
            disabled={loading} onClick={() => ask(QUESTIONS.reconciliation)}>매출 차이 확인</button>
          <button type="button" className={BUTTON} disabled={loading} onClick={() => ask(QUESTIONS.changes)}>최근 바뀐 내용</button>
        </div>
        <details className="mt-3">
          <summary className="w-fit cursor-pointer rounded text-sm font-medium text-brand-700">직접 질문하기</summary>
          <form className="mt-2" onSubmit={event => { event.preventDefault(); ask(question) }}>
            <label htmlFor="financial-question" className="sr-only">확인할 질문</label>
            <div className="flex flex-wrap items-end gap-2">
              <textarea id="financial-question" rows={2} maxLength={300} required disabled={loading}
                value={question} onChange={event => setQuestion(event.target.value)}
                placeholder="예: 10월에 매출 기록이 어떻게 바뀌었어?"
                className="min-w-0 grow basis-64 rounded-lg border border-slate-300 p-2.5 text-sm text-slate-900" />
              <button type="submit" disabled={loading || !question.trim()} className={BUTTON}>질문하기</button>
            </div>
          </form>
        </details>
        {loading && <p role="status" className="mt-3 text-sm text-slate-600">기준 월의 자료를 확인하고 있습니다.</p>}
        {error && <div role="alert"><ErrorBox error={error} /></div>}
      </div>
      {result && (
        <div className="border-t border-brand-200 bg-brand-50/40 p-4 sm:p-5">
          <div role="status">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-semibold text-slate-900">{result.month} 확인 결과</h3>
              <Badge tone={result.mode === 'llm' ? 'blue' : 'slate'}>
                {result.mode === 'llm' ? 'LLM 질문 해석' : '규칙 기반 분석'}
              </Badge>
            </div>
            {result.reconciliation ? (
              <div className="mt-3">
                <RevenueComparison data={result.reconciliation} nextStep={result.mode === 'llm' ? result.next_step : undefined}
                  onRegisterMissing={onRegisterMissing ? kind => onRegisterMissing(kind, result.month) : undefined}
                  registrationBusy={registrationBusy} />
              </div>
            ) : <p className="mt-2 text-sm text-slate-800">{result.answer}</p>}
          </div>
          {result.changes.length > 0 && (
            <div className="mt-4">
              <h4 className="text-sm font-semibold text-slate-900">최근 바뀐 기록</h4>
              <ul className="mt-2 divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
                {result.changes.map(change => {
                  const kind = kinds[change.data_kind]
                  const fields = Object.entries(change.fields || {})
                  return (
                    <li key={change.id} className="break-words px-3 py-2 text-sm text-slate-800">
                      {(change.name || kind?.label || change.data_kind)} · {ACTIONS[change.action] || change.action}
                      <p className="text-xs text-slate-600">{KST.format(new Date(change.created_at))} · {change.changed_by || '등록자 기록 없음'}</p>
                      {fields.length > 0 && (
                        <ul className="mt-1 space-y-0.5 text-xs text-slate-700">
                          {fields.slice(0, 3).map(([field, values]) => {
                            const type = kind?.fields.find(([key]) => key === field)?.[2]
                            return <li key={field}>{kind ? fieldLabel(change.data_kind, field) : field} {changeValue(values.before, type)} → {changeValue(values.after, type)}</li>
                          })}
                          {fields.length > 3 && <li>외 {fields.length - 3}개 항목</li>}
                        </ul>
                      )}
                    </li>
                  )
                })}
              </ul>
            </div>
          )}
          {!result.reconciliation && result.next_step && <p className="mt-3 text-sm text-slate-700">{result.next_step}</p>}
          {result.sources.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-2">
              {result.sources.map(source => (
                <button type="button" key={source} className={BUTTON} onClick={() => onViewSource(result.month, source)}>{SOURCES[source]}</button>
              ))}
            </div>
          )}
        </div>
      )}
    </Card>
  )
}
