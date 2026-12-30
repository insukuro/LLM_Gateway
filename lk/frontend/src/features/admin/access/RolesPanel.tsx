import { useState } from 'react'
import {
  ArrowDown,
  ArrowUp,
  Eye,
  GripVertical,
  ListChecks,
  LockKeyhole,
  Pencil,
  Plus,
  Trash2,
} from 'lucide-react'
import type { Role } from '../../../shared/api/types'
import { Modal } from '../../../shared/ui/Modal'
import { accessControls, type AccessProps } from './accessData'
import { PermissionList } from './PermissionList'
import { PreviewDialog } from './PreviewDialog'

type Edit = { role?: Role; revision: number }

function order(roles: Role[]) {
  return roles.map((role, index) => ({ ...role, position: roles.length - index - 1 }))
}

function RoleDialog({
  edit,
  onClose,
  ...props
}: AccessProps & { edit: Edit; onClose: () => void }) {
  const { data, onChange } = props
  const { role } = edit
  const { allowed, canEditRole } = accessControls(props)
  const editable = allowed.has('admin.roles.manage') && (!role || canEditRole(role))
  const [name, setName] = useState(role?.name ?? '')
  const [value, setValue] = useState<Role['permissions']>(role?.permissions ?? {})
  const [removing, setRemoving] = useState(false)
  const [error, setError] = useState('')

  if (data.revision !== edit.revision) {
    return <ConflictDialog onClose={onClose} />
  }

  function save() {
    const trimmed = name.trim()
    if (!trimmed) {
      setError('Введите название роли.')
      return
    }
    if (
      data.roles.some(
        (item) =>
          item.role_id !== role?.role_id && item.name.toLowerCase() === trimmed.toLowerCase(),
      )
    ) {
      setError('Роль с таким названием уже существует.')
      return
    }
    const updated: Role = {
      name: trimmed,
      permissions: value,
      role_id: role?.role_id ?? crypto.randomUUID(),
      position: role?.position ?? 1,
    }
    const roles = data.roles.map((item) => (item.role_id === updated.role_id ? updated : item))
    if (!role) roles.splice(roles.length - 1, 0, updated)
    onChange(
      { ...data, revision: data.revision + 1, roles: order(roles) },
      role ? 'Изменение роли' : 'Создание роли',
      updated.role_id,
    )
    onClose()
  }

  function remove(id: string) {
    const roles = order(data.roles.filter((item) => item.role_id !== id))
    const users = data.users.map((user) => ({
      ...user,
      role_ids: user.role_ids.filter((key) => key !== id),
    }))
    const overrides = Object.fromEntries(
      Object.entries(data.overrides).map(([key, rules]) => [
        key,
        rules.filter((rule) => rule.subject_type !== 'role' || rule.subject_id !== id),
      ]),
    )
    onChange({ ...data, revision: data.revision + 1, roles, users, overrides }, 'Удаление роли', id)
    onClose()
  }

  if (removing && role)
    return (
      <Modal
        title="Удалить роль?"
        onClose={onClose}
        footer={
          <>
            <button className="button" onClick={() => setRemoving(false)}>
              Отмена
            </button>
            <button className="button primary" onClick={() => remove(role.role_id)}>
              Удалить
            </button>
          </>
        }
      >
        Роль «{role.name}» будет снята со всех пользователей. Её исключения тоже удалятся.
      </Modal>
    )

  return (
    <Modal
      title={!role ? 'Новая роль' : editable ? 'Изменение роли' : role.name}
      wide
      onClose={onClose}
      footer={
        editable ? (
          <>
            {role && (
              <button
                className="icon-button access-remove"
                aria-label="Удалить роль"
                title="Удалить роль"
                onClick={() => setRemoving(true)}
              >
                <Trash2 size={16} />
              </button>
            )}
            <button className="button" onClick={onClose}>
              Отмена
            </button>
            <button className="button primary" type="submit" form="access-role">
              {role ? 'Сохранить' : 'Создать'}
            </button>
          </>
        ) : undefined
      }
    >
      <form
        className="access-form"
        id="access-role"
        onSubmit={(event) => {
          event.preventDefault()
          if (editable) save()
        }}
      >
        {editable && (
          <label className="field">
            Название роли
            <input
              data-focus
              required
              value={name}
              onChange={(event) => {
                setName(event.target.value)
                setError('')
              }}
            />
            {error && <span role="alert">{error}</span>}
          </label>
        )}
        <PermissionList
          value={value}
          allowed={allowed}
          onChange={editable ? setValue : undefined}
        />
      </form>
    </Modal>
  )
}

function ConflictDialog({ onClose }: { onClose: () => void }) {
  return (
    <Modal
      title="Порядок ролей изменился"
      onClose={onClose}
      footer={
        <button className="button primary" onClick={onClose}>
          Обновить список
        </button>
      }
    >
      Другой администратор изменил роли. Обновите список и повторите действие.
    </Modal>
  )
}

export function RolesPanel(props: AccessProps) {
  const { data, onChange } = props
  const { roles, revision } = data
  const { allowed, canEditRole } = accessControls(props)
  const manage = allowed.has('admin.roles.manage')
  const [edit, setEdit] = useState<Edit>()
  const [preview, setPreview] = useState(false)
  const [drag, setDrag] = useState<{ index: number; revision: number }>()
  const [hover, setHover] = useState<number>()
  const [conflict, setConflict] = useState(false)
  const [notice, setNotice] = useState('')

  function move(from: number, to: number) {
    if (from === to || !roles[to] || !canEditRole(roles[to]) || !canEditRole(roles[from])) return
    const next = [...roles]
    const [moved] = next.splice(from, 1)
    next.splice(to, 0, moved)
    onChange(
      { ...data, roles: order(next), revision: revision + 1 },
      'Изменение порядка ролей',
      moved.role_id,
    )
    setNotice(moved.name + ', позиция ' + (next.length - to - 1))
  }

  function clearDrag() {
    setDrag(undefined)
    setHover(undefined)
  }

  return (
    <>
      <div className="page-heading">
        <h1>Роли</h1>
        <div className="access-tools">
          <button className="button" onClick={() => setPreview(true)}>
            <ListChecks size={16} />
            Итоговые права
          </button>
          {manage && (
            <button className="button primary" onClick={() => setEdit({ revision })}>
              <Plus size={16} />
              Добавить
            </button>
          )}
        </div>
      </div>
      <div className="table-wrap">
        <table className="access-roles">
          <thead>
            <tr>
              <th>Позиция</th>
              <th>Роль</th>
              <th>Пользователи</th>
              <th>
                <span className="sr-only">Действия</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {roles.map((role, index) => {
              const editable = manage && canEditRole(role)
              const total =
                role.position === 0
                  ? data.users.length
                  : data.users.filter((user) => user.role_ids.includes(role.role_id)).length
              const action = editable ? 'Изменить роль' : 'Посмотреть права'
              return (
                <tr
                  key={role.role_id}
                  className={hover === index ? 'access-drop' : undefined}
                  onDragOver={(event) => {
                    if (drag && editable) {
                      event.preventDefault()
                      setHover(index)
                    }
                  }}
                  onDrop={(event) => {
                    event.preventDefault()
                    if (!drag || !editable) return
                    if (drag.revision !== revision) setConflict(true)
                    else move(drag.index, index)
                    clearDrag()
                  }}
                >
                  <td>
                    <div className="access-rank">
                      {editable ? (
                        <span
                          draggable
                          className="access-grip"
                          title="Перетащите для смены позиции"
                          onDragStart={(event) => {
                            event.dataTransfer.effectAllowed = 'move'
                            event.dataTransfer.setData('text/plain', role.role_id)
                            setDrag({ index, revision })
                          }}
                          onDragEnd={clearDrag}
                        >
                          <GripVertical size={16} />
                        </span>
                      ) : (
                        <LockKeyhole size={14} />
                      )}
                      {role.position}
                    </div>
                  </td>
                  <td>
                    <strong>{role.name}</strong>
                  </td>
                  <td>{total}</td>
                  <td className="access-actions">
                    <div>
                      {editable && (
                        <>
                          <button
                            className="icon-button"
                            disabled={!roles[index - 1] || !canEditRole(roles[index - 1])}
                            aria-label={'Поднять роль ' + role.name}
                            title="Поднять"
                            onClick={() => move(index, index - 1)}
                          >
                            <ArrowUp size={16} />
                          </button>
                          <button
                            className="icon-button"
                            disabled={!roles[index + 1] || !canEditRole(roles[index + 1])}
                            aria-label={'Опустить роль ' + role.name}
                            title="Опустить"
                            onClick={() => move(index, index + 1)}
                          >
                            <ArrowDown size={16} />
                          </button>
                        </>
                      )}
                      <button
                        className="icon-button"
                        aria-label={action + ' ' + role.name}
                        title={action}
                        onClick={() => setEdit({ role, revision })}
                      >
                        {editable ? <Pencil size={16} /> : <Eye size={16} />}
                      </button>
                    </div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <div className="sr-only" role="status">
        {notice}
      </div>
      {edit && <RoleDialog {...props} edit={edit} onClose={() => setEdit(undefined)} />}
      {preview && <PreviewDialog {...props} onClose={() => setPreview(false)} />}
      {conflict && <ConflictDialog onClose={() => setConflict(false)} />}
    </>
  )
}
