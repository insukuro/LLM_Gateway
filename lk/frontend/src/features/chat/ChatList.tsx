import { Plus, Search } from 'lucide-react'
import type { Thread } from '../../shared/api/examples'
import { ChatMenu, type MenuProps } from './ChatDialogs'

function period(iso: string) {
  const today = new Date()
  const date = new Date(iso)
  const days = Math.round((today.setHours(0, 0, 0, 0) - date.setHours(0, 0, 0, 0)) / 86400000)
  return days === 0 ? 'Сегодня' : days === 1 ? 'Вчера' : days < 7 ? 'Последние 7 дней' : 'Ранее'
}

interface ChatListProps {
  threads: Thread[]
  currentId?: string
  create?: () => void
  search: () => void
  select: (id: string) => void
  getMenu: (thread: Thread) => MenuProps
}

export function ChatList({ threads, currentId, create, search, select, getMenu }: ChatListProps) {
  const groups = new Map<string, Thread[]>()
  threads.forEach((t) => {
    const key = period(t.messages.at(-1)?.created_at ?? t.created_at)
    const group = groups.get(key) ?? []
    group.push(t)
    groups.set(key, group)
  })
  return (
    <>
      <div className="sidebar-tools">
        {create && (
          <button className="button primary new-chat" onClick={create}>
            <Plus size={19} />
            Новый чат
          </button>
        )}
        <button className="nav-link sidebar-search" onClick={search}>
          <Search size={17} />
          Поиск по чатам<kbd>Ctrl K</kbd>
        </button>
      </div>
      <nav className="chat-list" aria-label="Чаты">
        {[...groups].map(([label, items]) => (
          <div key={label} className="chat-group">
            <h2>{label}</h2>
            {items.map((t) => (
              <div
                key={t.chat_id}
                className={'chat-row' + (t.chat_id === currentId ? ' active' : '')}
              >
                <button
                  onClick={() => select(t.chat_id)}
                  className="chat-name ellipsis"
                  aria-current={t.chat_id === currentId ? 'page' : undefined}
                >
                  {t.title}
                </button>
                <ChatMenu {...getMenu(t)} />
              </div>
            ))}
          </div>
        ))}
      </nav>
    </>
  )
}
