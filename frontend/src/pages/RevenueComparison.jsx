import React from 'react'
import { Badge } from '../components/ui'

const WON = new Intl.NumberFormat('ko-KR')
const UNITS = [['조', 1e12], ['억', 1e8], ['만', 1e4]]
const REGISTRATION_BUTTONS = [
  ['financial_monthly', '월별 재무 등록', 'monthly_total'],
  ['customer_monthly', '거래처별 실적 등록', 'customer_total'],
]

function readableWon(amount) {
  let remaining = Math.abs(amount)
  const parts = []
  for (const [unit, size] of UNITS) {
    const count = Math.floor(remaining / size)
    if (count) parts.push(WON.format(count) + unit)
    remaining %= size
  }
  const unitOnly = !remaining && parts.length > 0
  if (!unitOnly) parts.push(WON.format(remaining))
  return (amount < 0 ? '−' : '') + parts.join(' ') + (unitOnly ? ' 원' : '원')
}

function describeComparison({ status, monthly_total, customer_total, difference }) {
  if (status === 'ambiguous') return {
    badge: '중복 확인', tone: 'amber', headline: '이달의 회사 총매출 기록이 여러 건입니다.',
    next: '월별 재무에서 같은 달의 기록을 확인하세요.',
  }
  if (status === 'missing') return {
    badge: '자료 필요', tone: 'slate',
    headline: monthly_total == null && customer_total == null ? '비교할 매출 자료가 없습니다.'
      : monthly_total == null ? '회사 총매출이 아직 등록되지 않았습니다.' : '거래처별 매출이 아직 등록되지 않았습니다.',
    next: monthly_total == null && customer_total == null ? '월별 재무와 거래처별 실적을 등록하세요.'
      : monthly_total == null ? '월별 재무에서 이달의 총매출을 등록하세요.' : '거래처별 실적에서 이달의 매출을 등록하세요.',
  }
  if (status === 'matched') return {
    badge: '일치', tone: 'green', headline: '회사 총매출과 거래처 매출 합계가 같습니다.',
  }
  const headline = difference === 0 ? '입력한 두 금액은 같습니다.'
    : '거래처 매출 합계가 회사 총매출보다 ' + readableWon(Math.abs(difference)) + (difference > 0 ? ' 적습니다.' : ' 많습니다.')
  if (status === 'unconfirmed') return {
    badge: '전체 등록 확인 전', tone: 'amber', headline,
    detail: '현재 입력된 거래처만 합산한 결과입니다.',
    next: '이달의 모든 거래처 매출이 들어갔는지 먼저 확인하세요.',
  }
  return {
    badge: '차이 확인', tone: 'amber', headline,
    detail: '금액 차이만으로 원인을 확정할 수 없습니다.',
    next: '같은 달의 거래처별 실적과 월별 재무의 입력 내역을 확인하세요.',
  }
}

export default function RevenueComparison({ data, nextStep, onRegisterMissing, registrationBusy }) {
  const { headline, badge, tone, detail, next } = describeComparison(data)
  const missing = data.status === 'missing' && onRegisterMissing
    ? REGISTRATION_BUTTONS.filter(([, , total]) => data[total] == null) : []
  return (
    <div>
      <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5 sm:p-4">
        <Badge tone={tone}>{badge}</Badge>
        <p className="mt-2 break-words text-lg font-semibold leading-snug text-slate-900">{headline}</p>
        {detail && <p className="mt-1 text-sm text-slate-600">{detail}</p>}
      </div>
      <dl className="mt-3 grid grid-cols-2 gap-2 sm:gap-3">
        {[
          ['회사 총매출', data.monthly_total],
          ['입력한 거래처 매출 합계', data.customer_total],
        ].map(([label, amount]) => {
          const exact = amount == null ? '자료 없음' : WON.format(amount) + '원'
          const readable = amount == null ? exact : readableWon(amount)
          return (
            <div key={label} className="min-w-0 rounded-lg border border-slate-200 bg-white p-3">
              <dt className="text-xs font-medium leading-snug text-slate-600">{label}</dt>
              <dd className="mt-1 break-words font-semibold tabular-nums text-slate-900 sm:text-lg">{readable}</dd>
              {exact !== readable && <dd className="mt-0.5 break-words text-xs tabular-nums text-slate-600">{exact}</dd>}
            </div>
          )
        })}
      </dl>
      {next && (
        <p className="mt-3 text-sm leading-relaxed text-slate-700">
          <strong className="mr-2 text-slate-900">다음 확인</strong>{data.status === 'mismatch' && nextStep ? nextStep : next}
        </p>
      )}
      {missing.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-2">
          {missing.map(([kind, label], index) => (
            <button key={kind} type="button" aria-controls="financial-entry-form" disabled={registrationBusy}
              onClick={() => onRegisterMissing(kind)}
              className={'rounded-lg px-3 py-2 text-sm font-medium disabled:opacity-50 '
                + (index === 0 ? 'bg-brand-600 text-white hover:bg-brand-700' : 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50')}>
              {label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
