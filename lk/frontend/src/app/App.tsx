import { LiveClient, type Snapshot } from '../shared/api/LiveClient'
import { notify } from '../shared/api/http'
import type { Permission } from '../shared/api/types'
import { useState, useEffect, useSyncExternalStore } from 'react'
import {
  Activity,
  ArrowLeft,
  ChartNoAxesColumn,
  ChevronRight,
  ChevronsUpDown,
  Fingerprint,
  KeyRound,
  LogOut,
  Menu,
  PanelLeft,
  ScrollText,
  Search,
  ShieldCheck,
  ShieldUser,
  Users,
  X,
} from 'lucide-react'
import { SignIn } from '../pages/SignIn'
import { type AccessData, createAccessData } from '../features/admin/access/accessData'
import { previewPermissions } from '../features/admin/access/permissions'
import { AccessPanel } from '../features/admin/access/AccessPanel'
import { ReportsPanel } from '../features/admin/reports/ReportsPanel'
import { otherChats } from '../features/admin/reports/reportData'
import { ChatList } from '../features/chat/ChatList'
import { ChatMenu, EditDialog, SearchDialog, type ChatAction } from '../features/chat/ChatDialogs'
import { Composer } from '../features/chat/Composer'
import { Messages } from '../features/chat/Messages'
import { PendingPoller } from '../features/chat/PendingPoller'
import { models, type Thread } from '../shared/api/examples'
import type { AuditEntry, AuditReason, User } from '../shared/api/types'
import { DemoClient } from '../shared/api/demoClient'
import { Popover } from '../shared/ui/Popover'
import './layout.css'
import '../features/chat/chat.css'

type Section = 'users' | 'roles' | 'overrides' | 'usage' | 'alerts' | 'audit'
type AuditRecord = AuditEntry & { reason?: AuditReason }
type SessionProps = {
  client: DemoClient | LiveClient
  commit?: (next: AccessData, target: string, password?: string) => void
  user: User
  data: AccessData
  setData: (data: AccessData) => void
  audit: AuditRecord[]
  record: (entry: AuditRecord) => void
  logout: () => void
  changePassword: () => void
}

export function App() {
  const [data, setData] = useState(createAccessData)
  const [session, setSession] = useState<{ userId: string; client: DemoClient } | null>(() => ({
    userId: 'u1',
    client: new DemoClient('u1'),
  }))
  const [password, setPassword] = useState(false)
  const [audit, setAudit] = useState<AuditRecord[]>([])
  const user = data.users.find((u) => u.user_id === session?.userId)
  function logout() {
    setSession(null)
    setPassword(false)
  }
  if (!session || !user || user.must_change_password || password) {
    return (
      <SignIn
        key={user?.user_id ?? 'signed-out'}
        user={user}
        onLogin={(name) => {
          const match = data.users.find(
            (u) =>
              u.active && (u.username.toLowerCase() === name.toLowerCase() || u.user_id === name),
          )
          if (match) setSession({ userId: match.user_id, client: new DemoClient(match.user_id) })
          return Boolean(match)
        }}
        onChangePassword={() => {
          setData({
            ...data,
            users: data.users.map((u) => (u === user ? { ...u, must_change_password: false } : u)),
          })
          logout()
        }}
        onLogout={user && !user.must_change_password ? () => setPassword(false) : logout}
      />
    )
  }
  return (
    <Workspace
      key={user.user_id}
      client={session.client}
      data={data}
      setData={setData}
      user={user}
      audit={audit}
      record={(entry) => setAudit((prev) => [entry, ...prev])}
      logout={logout}
      changePassword={() => setPassword(true)}
    />
  )
}

export function Workspace({
  commit,
  client,
  data,
  setData,
  user,
  audit,
  record,
  logout,
  changePassword,
}: SessionProps) {
  const { threads, jobs } = useSyncExternalStore<Snapshot>(client.subscribe, client.getSnapshot)
  const [selected, setSelected] = useState<string | undefined>(
    () => jobs[0]?.chatId ?? threads[0]?.chat_id,
  )
  const [section, setSection] = useState<Section>()
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [editing, setEditing] = useState<{ thread: Thread; action: ChatAction }>()
  const [search, setSearch] = useState<'all' | 'within'>()

  const live = client instanceof LiveClient ? client : undefined
  const catalog = live?.models ?? models
  const rightsFor = (resource?: string) =>
    live && !data.roles.length
      ? new Set<Permission>([
          'chat.create',
          'chat.read_own',
          'chat.send',
          'chat.delete',
          'attachment.upload',
          'attachment.delete',
          'model.use',
          'model.auto',
        ])
      : previewPermissions(user, data.roles, resource ? data.overrides[resource] : undefined)
  const rights = rightsFor()
  const permittedThreads = threads.filter((t) =>
    rightsFor('chat:' + t.chat_id).has('chat.read_own'),
  )
  const current = permittedThreads.find((t) => t.chat_id === selected) ?? permittedThreads[0]
  const availableModels = catalog.filter(
    (m) => m.available && rightsFor('model:' + m.model_id).has('model.use'),
  )
  const pending = jobs.some((job) => job.chatId === current?.chat_id)
  const chats = [
    ...threads.map(({ chat_id, title }) => ({ chat_id, title, user_id: user.user_id })),
    ...(live ? [] : otherChats),
  ]
  const tabs = [
    {
      key: 'users',
      label: 'Пользователи',
      icon: Users,
      show: rights.has('admin.users.read') || rights.has('admin.users.manage'),
    },
    {
      key: 'roles',
      label: 'Роли',
      icon: ShieldUser,
      show: rights.has('admin.roles.read') || rights.has('admin.roles.manage'),
    },
    {
      key: 'overrides',
      label: 'Исключения',
      icon: Fingerprint,
      show: rights.has('admin.overrides.manage'),
    },
    {
      key: 'usage',
      label: 'Расход',
      icon: ChartNoAxesColumn,
      show: rights.has('admin.usage.read'),
    },
    { key: 'alerts', label: 'Инциденты', icon: Activity, show: rights.has('admin.alerts.read') },
    { key: 'audit', label: 'Аудит', icon: ScrollText, show: rights.has('admin.audit.read') },
  ] as const
  const visibleTabs = tabs.filter((tab) => tab.show)
  const admin = visibleTabs.find((tab) => tab.key === section)?.key

  useEffect(() => {
    const desktop = window.matchMedia?.('(min-width:801px)')
    function closeDrawer() {
      setMobileOpen(false)
    }
    function shortcut(e: KeyboardEvent) {
      if (document.querySelector('dialog[open]')) return
      if (e.key === 'Escape') setMobileOpen(false)
      if ((e.ctrlKey || e.metaKey) && e.code === 'KeyK' && !admin) {
        e.preventDefault()
        setSearch('all')
      }
    }
    document.addEventListener('keydown', shortcut)
    desktop?.addEventListener('change', closeDrawer)
    return () => {
      desktop?.removeEventListener('change', closeDrawer)
      document.removeEventListener('keydown', shortcut)
    }
  }, [admin])

  function openChat(id: string, messageId?: string) {
    if (live) sessionStorage.setItem('lk.activeChat', id)
    setSelected(id)
    setMobileOpen(false)
    setSection(undefined)
    setSearch(undefined)
    if (messageId)
      requestAnimationFrame(() => {
        const el = document.getElementById(messageId)
        el?.scrollIntoView({ block: 'center' })
        el?.animate([{ opacity: 0.4 }, { opacity: 1 }], { duration: 450 })
      })
  }
  function navigate(section?: Section) {
    setSection(section)
    setMobileOpen(false)
    setCollapsed(false)
  }
  function log(action: string, target_id: string, reason?: AuditReason) {
    record({
      audit_id: crypto.randomUUID(),
      actor_id: user.user_id,
      action,
      target_id,
      occurred_at: new Date().toISOString(),
      outcome: 'allowed',
      reason,
    })
  }
  function getMenu(thread: Thread) {
    const allowed = rightsFor('chat:' + thread.chat_id)
    return {
      thread,
      canDelete: allowed.has('chat.delete'),
      canRename: allowed.has('chat.send'),
      pending: jobs.some((j) => j.chatId === thread.chat_id),
      onAction: (action: ChatAction) => setEditing({ action, thread }),
    }
  }
  const create = rights.has('chat.create')
    ? () => {
        const blank = permittedThreads.find((t) => !t.messages.length && t.title === 'Новый чат')
        const created = blank?.chat_id ?? client.create()
        if (typeof created === 'string') openChat(created)
        else void created.then((id) => openChat(id)).catch(notify)
        requestAnimationFrame(() =>
          document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus(),
        )
      }
    : undefined
  const initials = user.username
    .split(/\s+/)
    .map((part) => part[0])
    .slice(0, 2)
    .join('')
    .toUpperCase()
  return (
    <div
      className={'workspace' + (collapsed ? ' collapsed' : '') + (mobileOpen ? ' menu-open' : '')}
    >
      {jobs.map((j) => (
        <PendingPoller key={j.requestId} id={j.requestId} client={client} />
      ))}
      {mobileOpen && (
        <button
          className="scrim"
          aria-label="Закрыть навигацию"
          onClick={() => setMobileOpen(false)}
        />
      )}
      <aside className="sidebar">
        <div className="sidebar-header">
          <div className="brand">
            <img src="/gateway.svg" width="29" height="29" alt="" />
            LLM Gateway
          </div>
          <button
            className="icon-button desktop-toggle"
            aria-label="Свернуть панель"
            onClick={() => setCollapsed(true)}
          >
            <PanelLeft size={18} />
          </button>
          <button
            className="icon-button mobile-toggle"
            aria-label="Скрыть меню"
            onClick={() => setMobileOpen(false)}
          >
            <X size={19} />
          </button>
        </div>
        {admin ? (
          <nav className="admin-nav">
            <button className="nav-link back" onClick={() => navigate()}>
              <ArrowLeft size={17} />К чатам
            </button>
            <h2>Администрирование</h2>
            {visibleTabs.map(({ key, label, icon: Icon }) => (
              <button
                key={key}
                className="nav-link"
                aria-current={admin === key ? 'page' : undefined}
                onClick={() => navigate(key)}
              >
                <Icon size={17} />
                {label}
              </button>
            ))}
          </nav>
        ) : (
          <ChatList
            threads={permittedThreads}
            currentId={current?.chat_id}
            create={create}
            select={openChat}
            search={() => setSearch('all')}
            getMenu={getMenu}
          />
        )}
        <div className="sidebar-footer">
          {!admin && visibleTabs.length > 0 && (
            <button className="nav-link admin-link" onClick={() => navigate(visibleTabs[0].key)}>
              <ShieldCheck size={18} />
              Администрирование
              <ChevronRight size={16} />
            </button>
          )}
          <Popover
            className="account"
            label="Меню профиля"
            trigger={
              <>
                <span className="avatar">{initials}</span>
                <span className="ellipsis">{user.username}</span>
                <ChevronsUpDown size={16} />
              </>
            }
          >
            <button onClick={changePassword}>
              <KeyRound size={16} />
              Сменить пароль
            </button>
            <button onClick={logout}>
              <LogOut size={16} />
              Выйти
            </button>
          </Popover>
        </div>
      </aside>
      <main className="main" inert={mobileOpen}>
        <header className="topbar">
          <button
            className="icon-button mobile-toggle"
            onClick={() => setMobileOpen(true)}
            aria-label="Открыть меню"
          >
            <Menu size={21} />
          </button>
          {collapsed && (
            <button
              className="icon-button desktop-toggle"
              onClick={() => setCollapsed(false)}
              aria-label="Развернуть панель"
            >
              <PanelLeft size={19} />
            </button>
          )}
          <div className="topbar-title ellipsis">
            {admin ? 'Администрирование' : (current?.title ?? 'Чаты')}
          </div>
          {!admin && current && (
            <>
              {!!current.messages.length && (
                <button
                  className="icon-button"
                  title="Поиск в чате"
                  aria-label="Поиск в чате"
                  onClick={() => setSearch('within')}
                >
                  <Search size={18} />
                </button>
              )}
              <ChatMenu key={current.chat_id} {...getMenu(current)} />
            </>
          )}
        </header>
        {admin ? (
          <div className="admin-scroll" key={admin}>
            <div className="admin-content">
              {admin === 'users' || admin === 'roles' || admin === 'overrides' ? (
                <AccessPanel
                  section={admin}
                  data={data}
                  currentUserId={user.user_id}
                  chats={chats}
                  models={catalog}
                  onChange={(next, action, target, password) => {
                    if (commit) return commit(next, target, password)
                    setData(next)
                    log(action, target)
                  }}
                />
              ) : (
                <ReportsPanel
                  http={live?.http}
                  section={admin}
                  users={data.users}
                  chats={chats}
                  audit={audit}
                  onReadHistory={
                    rights.has('chat.read_any')
                      ? (id, reason) => log('Чтение истории', id, reason)
                      : undefined
                  }
                />
              )}
            </div>
          </div>
        ) : current ? (
          <div
            key={current.chat_id}
            className={'chat-view' + (current.messages.length ? '' : ' empty')}
          >
            {current.messages.length ? (
              <Messages messages={current.messages} pending={pending} />
            ) : (
              <div className="welcome">
                <img src="/gateway.svg" alt="" width="40" height="40" />
                <h1>Чем могу помочь?</h1>
              </div>
            )}
            <Composer
              client={client}
              chatId={current.chat_id}
              longHistory={current.messages.length > 20}
              pending={pending}
              models={availableModels}
              rights={rightsFor('chat:' + current.chat_id)}
            />
          </div>
        ) : (
          <div className="empty-state">
            {create ? (
              <button className="button primary" onClick={create}>
                Создать чат
              </button>
            ) : (
              <p>Нет доступных чатов</p>
            )}
          </div>
        )}
      </main>
      {editing && (
        <EditDialog
          {...editing}
          onClose={() => setEditing(undefined)}
          onConfirm={async (title) => {
            try {
              if (editing.action === 'delete') await client.remove(editing.thread.chat_id)
              else await client.rename(editing.thread.chat_id, title)
            } catch (e) {
              notify(e)
              return
            }
            setEditing(undefined)
            setMobileOpen(false)
          }}
        />
      )}
      {search && (
        <SearchDialog
          threads={search === 'within' && current ? [current] : permittedThreads}
          within={search === 'within'}
          onClose={() => setSearch(undefined)}
          onSelect={openChat}
        />
      )}
    </div>
  )
}
