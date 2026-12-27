import type { Override, Permission, Role, User } from '../../../shared/api/types'

export const permissionLabels = {
  'chat.create': 'Создание чатов',
  'chat.read_own': 'Чтение своих чатов',
  'chat.send': 'Отправка сообщений',
  'chat.delete': 'Удаление чатов',
  'chat.read_any': 'Чтение чужих чатов с указанием причины',
  'attachment.upload': 'Загрузка файлов',
  'attachment.delete': 'Удаление файлов',
  'model.use': 'Использование модели',
  'model.auto': 'Автоматический выбор',
  'admin.access': 'Вход в панель',
  'admin.users.read': 'Просмотр пользователей',
  'admin.users.manage': 'Управление пользователями',
  'admin.roles.read': 'Просмотр ролей',
  'admin.roles.manage': 'Управление ролями',
  'admin.overrides.manage': 'Изменение исключений',
  'admin.usage.read': 'Просмотр расхода',
  'admin.alerts.read': 'Просмотр инцидентов',
  'admin.audit.read': 'Просмотр аудита',
} satisfies Record<Permission, string>

export const groups = {
  chat: 'Чаты',
  attachment: 'Файлы',
  model: 'Модели',
  admin: 'Администрирование',
}

export const permissions = Object.keys(permissionLabels) as Permission[]
export const resourcePermissions: Record<'chat' | 'model', Permission[]> = {
  chat: ['chat.read_own', 'chat.send', 'chat.delete', 'attachment.upload', 'attachment.delete'],
  model: ['model.use'],
}

export function assignedRoles(user: User, roles: Role[]) {
  return roles.filter((role) => role.position === 0 || user.role_ids.includes(role.role_id))
}

// Используется только для предварительного просмотра в макете.
export function previewPermissions(user: User, roles: Role[], overrides: Override[] = []) {
  const granted = new Set<Permission>()
  if (!user.active) return granted

  const assigned = assignedRoles(user, roles)
  const everyone = assigned.find((role) => role.position === 0)
  const base = overrides.find(
    (o) => o.subject_type === 'role' && o.subject_id === everyone?.role_id,
  )
  const members = overrides.filter(
    (o) => o.subject_type === 'role' && o !== base && user.role_ids.includes(o.subject_id),
  )
  const individual = overrides.find(
    (o) => o.subject_type === 'user' && o.subject_id === user.user_id,
  )

  for (const key of permissions) {
    const effects = assigned.map((role) => role.permissions[key])
    let allowed = effects.includes('allow') && !effects.includes('deny')
    const defaultEffect = base?.permissions[key]
    if (defaultEffect && defaultEffect !== 'inherit') allowed = defaultEffect === 'allow'
    const roleEffects = members.map((o) => o.permissions[key])
    if (roleEffects.includes('deny')) allowed = false
    if (roleEffects.includes('allow')) allowed = true
    const effect = individual?.permissions[key]
    if (effect && effect !== 'inherit') allowed = effect === 'allow'
    if (allowed) granted.add(key)
  }

  if (!granted.has('chat.read_own')) granted.delete('chat.send')
  if (!granted.has('chat.send')) granted.delete('attachment.upload')
  if (!granted.has('admin.access')) {
    granted.delete('chat.read_any')
    for (const key of granted) if (key.startsWith('admin.')) granted.delete(key)
  }
  return granted
}
