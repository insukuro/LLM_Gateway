import { useState } from 'react'
import { Ellipsis, Pencil, Search, Trash2, MessageSquare } from 'lucide-react'
import type { Thread } from '../../shared/api/examples'
import { Modal } from '../../shared/ui/Modal'
import { Popover } from '../../shared/ui/Popover'

export type ChatAction = 'rename' | 'delete'
export interface MenuProps {
  thread: Thread
  canDelete: boolean
  canRename: boolean
  pending: boolean
  onAction: (action: ChatAction, thread: Thread) => void
}

export function ChatMenu({ thread, canDelete, canRename, pending, onAction }: MenuProps) {
  if (!canRename && !canDelete) return null
  return (
    <Popover
      label={'Действия с чатом «' + thread.title + '»'}
      className="chat-menu"
      trigger={<Ellipsis size={20} />}
    >
      {canRename && (
        <button onClick={() => onAction('rename', thread)}>
          <Pencil size={16} />
          Переименовать
        </button>
      )}
      {canDelete && (
        <button
          disabled={pending}
          title={pending ? 'Дождитесь ответа' : undefined}
          onClick={() => onAction('delete', thread)}
        >
          <Trash2 size={16} />
          Удалить чат
        </button>
      )}
    </Popover>
  )
}

export function EditDialog({
  thread,
  action,
  onClose,
  onConfirm,
}: {
  thread: Thread
  action: ChatAction
  onClose: () => void
  onConfirm: (value: string) => void
}) {
  const [title, setTitle] = useState(thread.title)
  const deleting = action === 'delete'
  return (
    <Modal
      title={deleting ? 'Удалить чат?' : 'Переименовать чат'}
      onClose={onClose}
      footer={
        <>
          <button className="button" onClick={onClose}>
            Отмена
          </button>
          <button
            type="submit"
            form="edit-chat"
            className="button primary"
            disabled={!title.trim()}
          >
            {deleting ? 'Удалить' : 'Сохранить'}
          </button>
        </>
      }
    >
      <form
        id="edit-chat"
        onSubmit={(e) => {
          e.preventDefault()
          onConfirm(title.trim())
        }}
      >
        {deleting ? (
          <p className="confirm-text">Чат «{title}» и все его сообщения будут удалены.</p>
        ) : (
          <label className="field">
            Название
            <input
              data-focus
              value={title}
              onFocus={(e) => e.target.select()}
              onChange={(e) => setTitle(e.target.value)}
              required
            />
          </label>
        )}
      </form>
    </Modal>
  )
}

export function SearchDialog({
  threads,
  within,
  onClose,
  onSelect,
}: {
  threads: Thread[]
  within: boolean
  onClose: () => void
  onSelect: (id: string, message?: string) => void
}) {
  const [query, setQuery] = useState('')
  const term = query.trim().toLocaleLowerCase()
  const results = threads.flatMap((t) => {
    const matches = t.messages.filter((m) =>
      [m.content, ...(m.files ?? [])].join(' ').toLocaleLowerCase().includes(term),
    )
    if (within)
      return matches.map((m) => ({
        id: t.chat_id,
        title: m.content || m.files?.join(', ') || t.title,
        message: m.message_id,
      }))
    if (matches.length === 0 && !t.title.toLocaleLowerCase().includes(term)) return []
    return [{ id: t.chat_id, title: t.title, message: matches[0]?.message_id }]
  })
  return (
    <Modal title={within ? 'Поиск в чате' : 'Поиск по чатам'} onClose={onClose}>
      <div className="search-field">
        <Search size={18} />
        <input
          data-focus
          aria-label="Поиск"
          value={query}
          placeholder={within ? 'Текст сообщения' : 'Название или текст сообщения'}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && results.length) onSelect(results[0].id, results[0].message)
          }}
        />
      </div>
      <div className="search-results">
        {results.map((r, i) => (
          <button className="nav-link" key={i} onClick={() => onSelect(r.id, r.message)}>
            <MessageSquare size={15} />
            <span className="ellipsis">{r.title}</span>
          </button>
        ))}
        {!results.length && <p className="muted">Ничего не найдено</p>}
      </div>
    </Modal>
  )
}
