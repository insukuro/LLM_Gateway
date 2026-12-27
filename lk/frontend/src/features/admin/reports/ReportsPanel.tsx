import { useState } from 'react'
import { Ban, ScanEye, RotateCcw } from 'lucide-react'
import type { Alert, AuditEntry, AuditReason, User } from '../../../shared/api/types'
import { HistoryDialog } from './HistoryDialog'
import { groupUsage, initialAudit, samples, type GroupBy, type ReportChat } from './reportData'
import './reports.css'

type ReportsProps = {
  section: 'usage' | 'alerts' | 'audit'
  users: User[]
  chats: ReportChat[]
  audit: AuditEntry[]
  onReadHistory?: (chatId: string, reason: AuditReason) => void
}

const dateFormat = new Intl.DateTimeFormat('ru-RU', {
  dateStyle: 'short',
  timeStyle: 'short',
})
const count = new Intl.NumberFormat('ru-RU')
const emptyFilters = { user: '', chat: '', from: '', to: '' }
const findings: Record<string, string> = {
  PHONE: 'Телефон',
  EMAIL: 'Почта',
  PASSPORT: 'Паспорт',
  CARD: 'Карта',
}

function Time({ value }: { value: string }) {
  return <time dateTime={value}>{dateFormat.format(new Date(value))}</time>
}

function AuditLog({
  audit,
  onReadHistory,
  users,
}: Pick<ReportsProps, 'audit' | 'onReadHistory' | 'users'>) {
  const [open, setOpen] = useState(false)
  const name = (id: string) => users.find((user) => user.user_id === id)?.username ?? id

  return (
    <>
      <div className="page-heading">
        <h1>Аудит</h1>
        {onReadHistory && (
          <button className="button primary" onClick={() => setOpen(true)}>
            <ScanEye size={16} />
            Открыть историю
          </button>
        )}
      </div>
      <div className="table-wrap report-table">
        <table aria-label="Журнал аудита">
          <thead>
            <tr>
              <th>Дата и время</th>
              <th>Кто</th>
              <th>Действие</th>
              <th>Объект</th>
              <th>Результат</th>
            </tr>
          </thead>
          <tbody>
            {[...audit, ...initialAudit].map((entry) => (
              <tr key={entry.audit_id}>
                <td data-label="Дата и время">
                  <Time value={entry.occurred_at} />
                </td>
                <td data-label="Кто">{name(entry.actor_id)}</td>
                <td data-label="Действие">{entry.action}</td>
                <td data-label="Объект">{name(entry.target_id)}</td>
                <td data-label="Результат">
                  {entry.outcome === 'denied' ? (
                    <span className="report-verdict">
                      <Ban size={14} /> Отказано
                    </span>
                  ) : (
                    'Разрешено'
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {open && onReadHistory && (
        <HistoryDialog users={users} onClose={() => setOpen(false)} onReadHistory={onReadHistory} />
      )}
    </>
  )
}

function IncidentRows({ alerts, users }: { alerts: Alert[]; users: User[] }) {
  return (
    <table aria-label="Инциденты">
      <thead>
        <tr>
          <th>Дата и время</th>
          <th>Пользователь</th>
          <th>Чат</th>
          <th>Решение</th>
          <th>Найдено</th>
          <th>Правило</th>
        </tr>
      </thead>
      <tbody>
        {alerts.map((item) => (
          <tr key={item.event_id}>
            <td data-label="Дата и время">
              <Time value={item.occurred_at} />
            </td>
            <td data-label="Пользователь">
              {users.find((user) => user.user_id === item.user_id)?.username ?? item.user_id}
            </td>
            <td data-label="Чат">{item.chat_id}</td>
            <td data-label="Решение">
              {item.verdict === 'block' ? (
                <span className="report-verdict">
                  <Ban size={14} /> Блокировка
                </span>
              ) : (
                'Маскировка'
              )}
            </td>
            <td data-label="Найдено">
              <div>
                {Object.entries(item.entity_counts).map(([key, value]) => (
                  <div key={key}>
                    {findings[key] ?? key} × {value}
                  </div>
                ))}
              </div>
            </td>
            <td data-label="Правило">{item.policy_ids.join(', ')}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function UsageRows({
  rows,
  group,
  users,
}: {
  rows: typeof samples
  group: GroupBy
  users: User[]
}) {
  const groupLabel = { user: 'Пользователь', chat: 'Чат', none: 'Итого' }[group]
  return (
    <table className="report-usage" aria-label="Расход">
      <thead>
        <tr>
          <th>{groupLabel}</th>
          <th>Запросы</th>
          <th>Входные токены</th>
          <th>Выходные токены</th>
          <th>Запросы с неизвестным расходом</th>
          <th>Инциденты</th>
        </tr>
      </thead>
      <tbody>
        {groupUsage(rows, group).map(({ group_id: id, summary: item }) => (
          <tr key={id}>
            <td data-label={groupLabel}>
              {users.find((user) => user.user_id === id)?.username ?? id ?? 'Всего'}
            </td>
            <td data-label="Запросы">{count.format(item.requests)}</td>
            <td data-label="Входные токены">{count.format(item.input_tokens_known)}</td>
            <td data-label="Выходные токены">{count.format(item.output_tokens_known)}</td>
            <td data-label="Запросы с неизвестным расходом">
              {count.format(item.unknown_usage_requests)}
            </td>
            <td data-label="Инциденты">{count.format(item.alerts)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export function ReportsPanel({ section, users, chats, audit, onReadHistory }: ReportsProps) {
  const [group, setGroup] = useState<GroupBy>('user')
  const [filters, setFilters] = useState(emptyFilters)
  if (section === 'audit') {
    return <AuditLog audit={audit} users={users} onReadHistory={onReadHistory} />
  }

  const isUsage = section === 'usage'
  const from = filters.from && new Date(`${filters.from}T00:00:00`)
  const to = filters.to && new Date(`${filters.to}T23:59:59.999`)
  const rows = samples.filter(
    (item) =>
      (!filters.user || filters.user === item.user_id) &&
      (!filters.chat || filters.chat === item.chat_id) &&
      (!from || new Date(item.occurred_at) >= from) &&
      (!to || new Date(item.occurred_at) <= to),
  )
  const alerts = rows.flatMap((item) => item.alert ?? [])
  const hasData = isUsage ? rows.length > 0 : alerts.length > 0

  return (
    <>
      <div className="page-heading">
        <h1>{isUsage ? 'Расход' : 'Инциденты'}</h1>
        {isUsage && (
          <select
            className="report-group"
            value={group}
            onChange={(event) => setGroup(event.target.value as GroupBy)}
            aria-label="Группировка"
          >
            <option value="user">По пользователям</option>
            <option value="chat">По чатам</option>
            <option value="none">Без группировки</option>
          </select>
        )}
      </div>
      <div className="report-filters">
        <label className="field">
          Пользователь
          <select
            value={filters.user}
            onChange={(event) => setFilters({ ...filters, user: event.target.value, chat: '' })}
          >
            <option value="">Все пользователи</option>
            {users.map((user) => (
              <option key={user.user_id} value={user.user_id}>
                {user.username}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          Чат
          <select
            value={filters.chat}
            onChange={(event) => setFilters({ ...filters, chat: event.target.value })}
          >
            <option value="">Все чаты</option>
            {chats
              .filter((chat) => !filters.user || chat.user_id === filters.user)
              .map((chat) => (
                <option key={chat.chat_id} value={chat.chat_id}>
                  {chat.chat_id}
                </option>
              ))}
          </select>
        </label>
        <label className="field">
          Начало периода
          <input
            type="date"
            value={filters.from}
            max={filters.to}
            onChange={(event) => setFilters({ ...filters, from: event.target.value })}
          />
        </label>
        <label className="field">
          Конец периода
          <input
            type="date"
            value={filters.to}
            min={filters.from}
            onChange={(event) => setFilters({ ...filters, to: event.target.value })}
          />
        </label>
        <button
          className="button"
          aria-label="Сбросить фильтры"
          title="Сбросить фильтры"
          disabled={!Object.values(filters).some(Boolean)}
          onClick={() => setFilters(emptyFilters)}
        >
          <RotateCcw size={15} />
          <span>Сбросить фильтры</span>
        </button>
      </div>
      <div className="table-wrap report-table">
        {from && to && from > to ? (
          <p className="report-empty" role="alert">
            Конец периода не может быть раньше начала.
          </p>
        ) : !hasData ? (
          <p className="report-empty" role="status">
            По этим фильтрам нет данных.
          </p>
        ) : isUsage ? (
          <UsageRows rows={rows} group={group} users={users} />
        ) : (
          <IncidentRows alerts={alerts} users={users} />
        )}
      </div>
    </>
  )
}
