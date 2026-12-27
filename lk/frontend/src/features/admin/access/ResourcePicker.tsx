import type { AccessProps } from './accessData'

export function ResourcePicker({
  chats,
  models,
  value,
  onChange,
  global,
  disabled,
}: Pick<AccessProps, 'chats' | 'models'> & {
  value: string
  onChange: (key: string) => void
  global?: boolean
  disabled?: boolean
}) {
  return (
    <select
      aria-label="Ресурс"
      value={value}
      disabled={disabled}
      onChange={(event) => onChange(event.target.value)}
    >
      {global && <option value="">Общие права</option>}
      {chats.length > 0 && (
        <optgroup label="Чаты">
          {chats.map((chat) => (
            <option key={chat.chat_id} value={'chat:' + chat.chat_id}>
              {chat.title}
            </option>
          ))}
        </optgroup>
      )}
      {models.length > 0 && (
        <optgroup label="Модели">
          {models.map((model) => (
            <option key={model.model_id} value={'model:' + model.model_id}>
              {model.display_name}
            </option>
          ))}
        </optgroup>
      )}
    </select>
  )
}
