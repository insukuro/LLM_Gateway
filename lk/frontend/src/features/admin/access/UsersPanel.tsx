import { useState } from 'react'
import { KeyRound, Pencil, Plus, Search } from 'lucide-react'
import type { User } from '../../../shared/api/types'
import { Modal } from '../../../shared/ui/Modal'
import { accessControls, type AccessProps } from './accessData'
import { permissions } from './permissions'

type Editor = { mode: 'create' } | { mode: 'edit' | 'reset'; user: User }

function UserDialog({
  editor,
  onClose,
  ...props
}: AccessProps & { editor: Editor; onClose: () => void }) {
  const { data, onChange } = props
  const { allowed, canEditRole, canEditUser } = accessControls(props)
  const user = editor.mode === 'create' ? undefined : editor.user
  const [name, setName] = useState(user?.username ?? '')
  const [roleIds, setRoleIds] = useState(user?.role_ids ?? [])
  const [active, setActive] = useState(user?.active ?? true)
  const [error, setError] = useState('')
  const reset = editor.mode === 'reset'
  const title = reset ? 'Сброс пароля' : user ? 'Настройки пользователя' : 'Новый пользователь'

  function save(password?: string) {
    if (!allowed.has('admin.users.manage') || (user && !canEditUser(user))) {
      setError('Недостаточно прав для изменения пользователя.')
      return
    }
    const username = name.trim()
    if (!username) {
      setError('Введите имя пользователя.')
      return
    }
    if (
      !user &&
      data.users.some((item) => item.username.toLowerCase() === username.toLowerCase())
    ) {
      setError('Это имя уже занято.')
      return
    }
    const updated: User = {
      user_id: user?.user_id ?? crypto.randomUUID(),
      username,
      active,
      role_ids: roleIds,
      must_change_password: reset || !user || user.must_change_password,
    }
    const users = user
      ? data.users.map((item) => (item.user_id === user.user_id ? updated : item))
      : [updated, ...data.users]
    const action = reset
      ? 'Сброс пароля'
      : !user
        ? 'Создание пользователя'
        : active === user.active
          ? 'Изменение ролей пользователя'
          : active
            ? 'Включение пользователя'
            : 'Отключение пользователя'
    onChange({ ...data, users }, action, updated.user_id, password)
    onClose()
  }

  return (
    <Modal
      title={title}
      onClose={onClose}
      footer={
        <>
          <button className="button" onClick={onClose}>
            Отмена
          </button>
          <button className="button primary" form="access-user" type="submit">
            {reset ? 'Сбросить пароль' : user ? 'Сохранить' : 'Создать'}
          </button>
        </>
      }
    >
      <form
        id="access-user"
        className="access-form"
        onSubmit={(event) => {
          event.preventDefault()
          save(new FormData(event.currentTarget).get('temporary_password')?.toString())
        }}
      >
        {user ? (
          <strong>{name}</strong>
        ) : (
          <label className="field">
            Имя пользователя
            <input
              data-focus
              required
              autoComplete="off"
              value={name}
              onChange={(event) => {
                setName(event.target.value)
                setError('')
              }}
            />
          </label>
        )}
        {editor.mode !== 'edit' && (
          <label className="field">
            Временный пароль
            <input
              data-focus
              required
              name="temporary_password"
              type="password"
              autoComplete="new-password"
            />
          </label>
        )}
        {!reset && (
          <fieldset className="access-checks">
            <legend>Роли</legend>
            {data.roles.filter(canEditRole).map((role) => (
              <label key={role.role_id}>
                <input
                  type="checkbox"
                  checked={roleIds.includes(role.role_id)}
                  disabled={
                    !roleIds.includes(role.role_id) &&
                    permissions.some(
                      (key) => role.permissions[key] === 'allow' && !allowed.has(key),
                    )
                  }
                  onChange={(event) =>
                    setRoleIds(
                      event.target.checked
                        ? [...roleIds, role.role_id]
                        : roleIds.filter((id) => id !== role.role_id),
                    )
                  }
                />
                {role.name}
              </label>
            ))}
          </fieldset>
        )}
        {editor.mode === 'edit' && (
          <label className="access-active">
            <input
              type="checkbox"
              checked={active}
              onChange={(event) => setActive(event.target.checked)}
            />
            Учётная запись активна
          </label>
        )}
        {error && <div role="alert">{error}</div>}
      </form>
    </Modal>
  )
}

export function UsersPanel(props: AccessProps) {
  const { data, currentUserId } = props
  const { allowed, canEditUser } = accessControls(props)
  const manage = allowed.has('admin.users.manage')
  const [editor, setEditor] = useState<Editor>()
  const [query, setQuery] = useState('')
  const users = data.users.filter((u) =>
    u.username.toLowerCase().includes(query.trim().toLowerCase()),
  )

  return (
    <>
      <div className="page-heading">
        <h1>Пользователи</h1>
        {manage && (
          <button className="button primary" onClick={() => setEditor({ mode: 'create' })}>
            <Plus size={16} />
            Добавить
          </button>
        )}
      </div>
      <div className="access-search">
        <Search size={16} aria-hidden />
        <input
          type="search"
          aria-label="Поиск пользователей"
          placeholder="Поиск по имени"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </div>
      <div className="table-wrap">
        <table className="access-users">
          <thead>
            <tr>
              <th>Пользователь</th>
              <th>Роли</th>
              <th>Статус</th>
              {manage && (
                <th>
                  <span className="sr-only">Действия</span>
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {users.map((user) => {
              const roles = data.roles.filter((role) => user.role_ids.includes(role.role_id))
              return (
                <tr key={user.user_id}>
                  <td>
                    <strong>{user.username}</strong>
                    {currentUserId === user.user_id && <span className="muted"> (вы)</span>}
                  </td>
                  <td>{roles.map((role) => role.name).join(', ') || '@everyone'}</td>
                  <td>
                    {!user.active ? (
                      <span className="muted">Отключён</span>
                    ) : user.must_change_password ? (
                      'Временный пароль'
                    ) : (
                      'Активен'
                    )}
                  </td>
                  {manage && (
                    <td className="access-actions">
                      {canEditUser(user) && (
                        <div>
                          <button
                            className="icon-button"
                            title="Сбросить пароль"
                            aria-label={'Сбросить пароль для ' + user.username}
                            onClick={() => setEditor({ mode: 'reset', user })}
                          >
                            <KeyRound size={16} />
                          </button>
                          <button
                            className="icon-button"
                            title="Изменить пользователя"
                            aria-label={'Изменить пользователя ' + user.username}
                            onClick={() => setEditor({ mode: 'edit', user })}
                          >
                            <Pencil size={16} />
                          </button>
                        </div>
                      )}
                    </td>
                  )}
                </tr>
              )
            })}
            {!users.length && (
              <tr>
                <td colSpan={manage ? 4 : 3}>Пользователи не найдены</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {editor && (
        <UserDialog
          {...props}
          editor={editor}
          onClose={() => setEditor(undefined)}
          onChange={(data, action, id, password) => {
            if (editor.mode === 'create') setQuery('')
            props.onChange(data, action, id, password)
          }}
        />
      )}
    </>
  )
}
