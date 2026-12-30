import type { Http } from '../../../shared/api/http'
import type { ChatMessage } from '../../../shared/api/types'
import type { ReportChat } from './reportData'
import { useState, type FormEvent } from 'react'
import type { AuditReason, User } from '../../../shared/api/types'
import { Modal } from '../../../shared/ui/Modal'
import { otherChats, readSampleHistory } from './reportData'

const reasons: Record<AuditReason, string> = {
  SECURITY_REVIEW: 'Проверка безопасности',
  SUPPORT_CASE: 'Обращение в поддержку',
  COMPLIANCE: 'Проверка соблюдения требований',
}

type HistoryDialogProps = {
  http?: Http
  chats?: ReportChat[]
  users: User[]
  onReadHistory: (chatId: string, reason: AuditReason) => void
  onClose: () => void
}

export function HistoryDialog({ http, chats, users, onReadHistory, onClose }: HistoryDialogProps) {
  const [chatId, setChatId] = useState('')
  const [reason, setReason] = useState<AuditReason | ''>('')
  const [history, setHistory] = useState<ChatMessage[]>()
  const [error, setError] = useState(false)
  const [pending, setPending] = useState(false)
  const list = http ? (chats ?? []) : otherChats
  const chat = list.find((item) => item.chat_id === chatId)
  const userName = (id: string) => users.find((user) => user.user_id === id)?.username ?? id

  async function openHistory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending || !chat || !reason) return
    setPending(true)
    setError(false)
    try {
      const messages = http
        ? await http.list<ChatMessage>(
            '/admin/chats/' + encodeURIComponent(chatId) + '/messages',
            {},
            { 'X-Audit-Reason': reason },
          )
        : undefined
      await onReadHistory(chat.chat_id, reason)
      setHistory(
        messages ??
          readSampleHistory(chat.chat_id).map((content, i) => ({
            message_id: String(i),
            created_at: '',
            request_id: null,
            content,
            role: i ? 'assistant' : 'user',
          })),
      )
    } catch {
      setError(true)
    } finally {
      setPending(false)
    }
  }

  if (chat && history) {
    return (
      <Modal title={chat.title} onClose={onClose}>
        <div className="report-history">
          {history.map((m) => (
            <div key={m.message_id}>
              <strong>
                {m.role === 'assistant' ? 'Ассистент' : userName(chat.user_id) || 'Пользователь'}
              </strong>
              <p>{m.content}</p>
            </div>
          ))}
        </div>
      </Modal>
    )
  }

  return (
    <Modal
      title="История чата"
      onClose={onClose}
      footer={
        <>
          <button className="button" onClick={onClose}>
            Отмена
          </button>
          <button
            type="submit"
            className="button primary"
            disabled={!chat || !reason || pending}
            form="read-history"
          >
            Открыть
          </button>
        </>
      }
    >
      <form className="report-history" id="read-history" onSubmit={openHistory}>
        <label className="field">
          Чат
          <select
            data-focus
            required
            disabled={pending}
            value={chatId}
            onChange={(event) => setChatId(event.target.value)}
          >
            <option value="" disabled>
              Выберите чат
            </option>
            {list.map((item) => (
              <option key={item.chat_id} value={item.chat_id}>
                {item.chat_id} · {userName(item.user_id)}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          Причина просмотра
          <select
            required
            disabled={pending}
            value={reason}
            onChange={(event) => setReason(event.target.value as AuditReason)}
          >
            <option value="" disabled>
              Выберите причину
            </option>
            {Object.entries(reasons).map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </select>
        </label>
        {error && (
          <p role="alert">Не удалось записать действие в журнал. Доступ к истории закрыт.</p>
        )}
      </form>
    </Modal>
  )
}
