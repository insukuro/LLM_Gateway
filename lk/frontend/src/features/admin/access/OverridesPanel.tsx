import { useState } from 'react'
import { ListChecks, Pencil, Plus } from 'lucide-react'
import type { Override } from '../../../shared/api/types'
import { Modal } from '../../../shared/ui/Modal'
import { accessControls, type AccessProps } from './accessData'
import { PermissionList } from './PermissionList'
import { resourcePermissions, permissionLabels } from './permissions'
import { PreviewDialog } from './PreviewDialog'
import { ResourcePicker } from './ResourcePicker'

type Edit = { resource: string; rule?: Override }

function subjectKey(rule: Override) {
  return rule.subject_type + ':' + rule.subject_id
}

function OverrideDialog({
  edit,
  onClose,
  ...props
}: AccessProps & { edit: Edit; onClose: () => void }) {
  const { data, onChange, chats, models } = props
  const { allowed, canEditRole, canEditUser } = accessControls(props)
  const [resource, setResource] = useState(edit.resource)
  const [subject, setSubject] = useState(edit.rule ? subjectKey(edit.rule) : '')
  const [value, setValue] = useState<Override['permissions']>(edit.rule?.permissions ?? {})
  const isChat = resource.startsWith('chat:')
  const rules = data.overrides[resource] ?? []
  const keys = resourcePermissions[isChat ? 'chat' : 'model']
  const empty = !Object.keys(value).length
  const duplicate = !edit.rule && rules.some((rule) => subjectKey(rule) === subject)

  function save() {
    if (!subject || duplicate || !resource) return
    const items = rules.filter((item) => subjectKey(item) !== subject)
    if (!empty)
      items.push({
        subject_type: subject.startsWith('role:') ? 'role' : 'user',
        subject_id: subject.slice(subject.indexOf(':') + 1),
        permissions: value,
      })
    const overrides = { ...data.overrides, [resource]: items }
    onChange(
      { ...data, overrides },
      empty ? 'Удаление исключения' : 'Сохранение исключения',
      resource.slice(resource.indexOf(':') + 1),
    )
    onClose()
  }

  return (
    <Modal
      title={edit.rule ? 'Изменение исключения' : 'Новое исключение'}
      wide
      onClose={onClose}
      footer={
        <>
          <button className="button" onClick={onClose}>
            Отмена
          </button>
          <button
            className="button primary"
            disabled={!subject || duplicate || (empty && !edit.rule)}
            onClick={save}
          >
            {empty && edit.rule ? 'Удалить исключение' : 'Сохранить'}
          </button>
        </>
      }
    >
      <div className="access-form">
        <div className="access-pair">
          <label className="field">
            Ресурс
            <ResourcePicker
              chats={chats}
              models={models}
              value={resource}
              disabled={!!edit.rule}
              onChange={(key) => {
                setResource(key)
                setValue({})
              }}
            />
          </label>
          <label className="field">
            Роль или пользователь
            <select
              value={subject}
              disabled={!!edit.rule}
              onChange={(event) => setSubject(event.target.value)}
            >
              <option value="">Выберите из списка</option>
              <optgroup label="Роли">
                {data.roles
                  .filter((role) => !role.position || canEditRole(role))
                  .map((role) => (
                    <option key={role.role_id} value={'role:' + role.role_id}>
                      {role.name}
                    </option>
                  ))}
              </optgroup>
              <optgroup label="Пользователи">
                {data.users.filter(canEditUser).map((user) => (
                  <option key={user.user_id} value={'user:' + user.user_id}>
                    {user.username}
                  </option>
                ))}
              </optgroup>
            </select>
          </label>
        </div>
        {duplicate && <span role="alert">Такое исключение уже есть. Измените его в списке.</span>}
        <PermissionList keys={keys} allowed={allowed} value={value} onChange={setValue} />
      </div>
    </Modal>
  )
}

export function OverridesPanel(props: AccessProps) {
  const { data, models, chats } = props
  const [edit, setEdit] = useState<Edit>()
  const [preview, setPreview] = useState(false)
  const resources = [
    ...models.map((model) => ({
      key: 'model:' + model.model_id,
      title: model.display_name,
      type: 'model' as const,
    })),
    ...chats.map((chat) => ({
      key: 'chat:' + chat.chat_id,
      title: chat.title,
      type: 'chat' as const,
    })),
  ]
  const rows = resources.flatMap((resource) =>
    (data.overrides[resource.key] ?? []).map((rule) => ({ resource, rule })),
  )
  return (
    <>
      <div className="page-heading">
        <h1>Исключения</h1>
        <div className="access-tools">
          <button className="button" onClick={() => setPreview(true)}>
            <ListChecks size={16} />
            Итоговые права
          </button>
          <button
            className="button primary"
            disabled={!resources.length}
            onClick={() => setEdit({ resource: resources[0].key })}
          >
            <Plus size={16} />
            Добавить
          </button>
        </div>
      </div>
      <div className="table-wrap">
        <table className="access-overrides">
          <thead>
            <tr>
              <th>Ресурс</th>
              <th>Роль или пользователь</th>
              <th>Права</th>
              <th>
                <span className="sr-only">Действия</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ resource, rule }) => {
              const name =
                rule.subject_type === 'role'
                  ? data.roles.find((role) => role.role_id === rule.subject_id)?.name
                  : data.users.find((user) => user.user_id === rule.subject_id)?.username
              return (
                <tr key={JSON.stringify([resource.key, subjectKey(rule)])}>
                  <td>
                    <strong>{resource.title}</strong>
                    <div className="muted">{resource.type === 'chat' ? 'Чат' : 'Модель'}</div>
                  </td>
                  <td>{name}</td>
                  <td>
                    {resourcePermissions[resource.type]
                      .filter((key) => rule.permissions[key])
                      .map((key) => (
                        <div key={key}>
                          {permissionLabels[key]} —{' '}
                          {rule.permissions[key] === 'allow' ? 'разрешено' : 'запрещено'}
                        </div>
                      ))}
                  </td>
                  <td className="access-actions">
                    <div>
                      <button
                        className="icon-button"
                        title="Изменить исключение"
                        aria-label={'Изменить исключение для ' + name}
                        onClick={() => setEdit({ resource: resource.key, rule })}
                      >
                        <Pencil size={16} />
                      </button>
                    </div>
                  </td>
                </tr>
              )
            })}
            {!rows.length && (
              <tr>
                <td colSpan={4}>Исключений пока нет</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {edit && <OverrideDialog {...props} edit={edit} onClose={() => setEdit(undefined)} />}
      {preview && <PreviewDialog {...props} onClose={() => setPreview(false)} />}
    </>
  )
}
