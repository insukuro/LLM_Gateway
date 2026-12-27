import { useState } from 'react'
import { Modal } from '../../../shared/ui/Modal'
import type { AccessProps } from './accessData'
import { PermissionList } from './PermissionList'
import { previewPermissions, resourcePermissions } from './permissions'
import { ResourcePicker } from './ResourcePicker'

export function PreviewDialog({
  onClose,
  resource = '',
  ...props
}: AccessProps & { onClose: () => void; resource?: string }) {
  const { currentUserId, data, chats, models } = props
  const [userId, setUserId] = useState(currentUserId)
  const [key, setKey] = useState(resource)
  const user = data.users.find((item) => item.user_id === userId) ?? data.users[0]
  const result = previewPermissions(user, data.roles, data.overrides[key])
  const chat = chats.find((item) => 'chat:' + item.chat_id === key)
  if (chat && chat.user_id !== user.user_id) result.clear()
  if (
    !key &&
    !models.some((model) =>
      previewPermissions(user, data.roles, data.overrides['model:' + model.model_id]).has(
        'model.use',
      ),
    )
  ) {
    result.delete('model.auto')
  }

  return (
    <Modal title="Предварительный просмотр прав" wide onClose={onClose}>
      <div className="access-form">
        <div className="access-pair">
          <label className="field">
            Пользователь
            <select value={user.user_id} onChange={(event) => setUserId(event.target.value)}>
              {data.users.map((item) => (
                <option key={item.user_id} value={item.user_id}>
                  {item.username}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Ресурс
            <ResourcePicker chats={chats} models={models} value={key} global onChange={setKey} />
          </label>
        </div>
        <PermissionList
          preview={result}
          keys={key ? resourcePermissions[chat ? 'chat' : 'model'] : undefined}
        />
      </div>
    </Modal>
  )
}
