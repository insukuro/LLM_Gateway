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
  users: User[]
  onReadHistory: (chatId: string, reason: AuditReason) => void
  onClose: () => void
}

export function HistoryDialog({ users, onReadHistory, onClose }: HistoryDialogProps) {
  const [chatId, setChatId] = useState('')
  const [reason, setReason] = useState<AuditReason | ''>('')
  const [history, setHistory] = useState<[string, string]>()
  const [error, setError] = useState(false)
  const [pending, setPending] = useState(false)
  const chat = otherChats.find((item) => item.chat_id === chatId)
  const userName = (id: string) => users.find((user) => user.user_id === id)?.username ?? id

  async function openHistory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending || !chat || !reason) return
    setPending(true)
    setError(false)
    try {
      await onReadHistory(chat.chat_id, reason)
      setHistory(readSampleHistory(chat.chat_id))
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
          <div>
            <strong>{userName(chat.user_id)}</strong>
            <p>{history[0]}</p>
          </div>
          <div>
            <strong>Ассистент</strong>
            <p>{history[1]}</p>
          </div>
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
            {otherChats.map((item) => (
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
