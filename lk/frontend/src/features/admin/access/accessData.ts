import type { Model, Override, Permission, Role, User } from '../../../shared/api/types'
import { assignedRoles, permissions, previewPermissions } from './permissions'

export type AccessData = {
  users: User[]
  roles: Role[]
  overrides: Record<string, Override[]>
  etag?: string
  revision: number
}

export type AccessProps = {
  data: AccessData
  currentUserId: string
  onChange: (data: AccessData, action: string, targetId: string, password?: string) => void
  chats: { chat_id: string; title: string; user_id: string }[]
  models: Model[]
}

function allow(keys: Permission[]): Role['permissions'] {
  return Object.fromEntries(keys.map((key) => [key, 'allow']))
}

export function createAccessData(): AccessData {
  const employee = 'employee'
  const analyst = 'analyst'
  const developer = 'developer'
  const admin = 'admin'
  return {
    revision: 1,
    users: [
      {
        user_id: 'u1',
        username: 'Александр Волков',
        active: true,
        role_ids: [admin],
        must_change_password: false,
      },
      {
        user_id: 'u2',
        username: 'Анна Смирнова',
        active: true,
        role_ids: [analyst, employee],
        must_change_password: false,
      },
      {
        user_id: 'u3',
        username: 'Михаил Орлов',
        active: true,
        role_ids: [developer, employee],
        must_change_password: false,
      },
      {
        user_id: 'u4',
        username: 'Елена Белова',
        active: true,
        role_ids: [employee],
        must_change_password: false,
      },
      {
        user_id: 'u5',
        username: 'Иван Соколов',
        active: true,
        role_ids: [employee],
        must_change_password: true,
      },
      {
        user_id: 'u6',
        username: 'Мария Кузнецова',
        active: false,
        role_ids: [employee],
        must_change_password: false,
      },
    ],
    roles: [
      { role_id: admin, name: 'Администратор', position: 4, permissions: allow(permissions) },
      {
        role_id: analyst,
        name: 'Аналитик',
        position: 3,
        permissions: allow(['admin.access', 'admin.usage.read', 'admin.alerts.read']),
      },
      {
        role_id: developer,
        name: 'Разработчик',
        position: 2,
        permissions: allow(['attachment.upload', 'attachment.delete']),
      },
      {
        role_id: employee,
        name: 'Сотрудник',
        position: 1,
        permissions: allow([
          'chat.create',
          'chat.read_own',
          'chat.send',
          'chat.delete',
          'model.auto',
          'model.use',
        ]),
      },
      { role_id: 'everyone', name: '@everyone', position: 0, permissions: {} },
    ],
    overrides: {
      'model:claude-sonnet-4': [
        { subject_type: 'user', subject_id: 'u4', permissions: { 'model.use': 'deny' } },
      ],
    },
  }
}

export function accessControls({ data, currentUserId }: AccessProps) {
  const current = data.users.find((user) => user.user_id === currentUserId)
  const allowed = current ? previewPermissions(current, data.roles) : new Set<Permission>()
  const position = (user: User) =>
    Math.max(0, ...assignedRoles(user, data.roles).map((role) => role.position))
  const top = current ? position(current) : 0
  const canEditRole = (role: Role) => role.position > 0 && role.position < top
  const canEditUser = (user: User) => user.user_id !== currentUserId && position(user) < top
  return { top, allowed, canEditRole, canEditUser }
}
