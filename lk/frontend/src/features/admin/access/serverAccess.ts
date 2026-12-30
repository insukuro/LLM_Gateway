import type { LiveClient } from '../../../shared/api/LiveClient'
import { ApiError } from '../../../shared/api/http'
import type { Role, User, OverrideList } from '../../../shared/api/types'
import type { AccessData } from './accessData'
import { previewPermissions } from './permissions'

const resourcePath = (key: string) =>
  '/admin/' +
  (key.startsWith('chat:') ? 'chats/' : 'models/') +
  encodeURIComponent(key.slice(key.indexOf(':') + 1)) +
  '/overrides'

export async function loadAccess(client: LiveClient, user: User): Promise<AccessData> {
  const { http } = client
  let etag: string | undefined
  let roles: Role[] = []
  let users = [user]
  const overrides: AccessData['overrides'] = {}
  try {
    roles = await http.list<Role>('/admin/roles', {}, {}, (headers) => {
      const value = headers.get('etag') ?? undefined
      if (etag && value !== etag) throw new ApiError(412, 'STALE', '')
      etag = value
    })
  } catch (e) {
    if (!(e instanceof ApiError && e.status === 403)) throw e
  }
  roles.sort((a, b) => b.position - a.position)
  const rights = previewPermissions(user, roles)
  if (rights.has('admin.users.read') || rights.has('admin.users.manage'))
    users = await http.list<User>('/admin/users')
  if (rights.has('admin.overrides.manage')) {
    const keys = [
      ...client.models.map((m) => 'model:' + m.model_id),
      ...client.getSnapshot().threads.map((t) => 'chat:' + t.chat_id),
    ]
    for (const key of keys)
      overrides[key] = (await http.request<OverrideList>(resourcePath(key))).items
  }
  return { roles, users, overrides, etag, revision: Number(etag?.replaceAll('"', '') ?? 0) }
}

export async function saveAccess(
  client: LiveClient,
  before: AccessData,
  next: AccessData,
  id: string,
  password?: string,
) {
  const { http } = client
  const resource = Object.keys(next.overrides).find(
    (k) => next.overrides[k] !== before.overrides[k],
  )
  if (next.roles !== before.roles) {
    const old = before.roles.find((r) => r.role_id === id)
    const role = next.roles.find((r) => r.role_id === id)
    if (!role) return http.request('/admin/roles/' + id, 'DELETE')
    const { name, permissions } = role
    if (!old) {
      let position = 1
      while (before.roles.some((r) => r.position === position)) position++
      return http.request('/admin/roles', 'POST', { position, name, permissions })
    }
    const slot = next.roles.indexOf(role)
    const position = before.roles[slot].position
    return http.request(
      '/admin/roles/' + id,
      'PUT',
      { position, name, permissions },
      { 'If-Match': before.etag ?? '' },
    )
  }
  if (resource) {
    const path = resourcePath(resource)
    const current = await http.request<OverrideList>(path)
    if (JSON.stringify(current.items) !== JSON.stringify(before.overrides[resource] ?? []))
      throw new ApiError(409, 'STALE', 'Исключения изменились. Обновите страницу.')
    return http.request(path, 'PUT', { items: next.overrides[resource] })
  }
  const user = next.users.find((u) => u.user_id === id)!
  const old = before.users.find((u) => u.user_id === id)
  if (!old)
    return http.request('/admin/users', 'POST', {
      username: user.username,
      role_ids: user.role_ids,
      temporary_password: password,
    })
  if (password)
    return http.request('/admin/users/' + id + '/password', 'POST', {
      temporary_password: password,
    })
  return http.request('/admin/users/' + id, 'PATCH', {
    active: user.active,
    role_ids: user.role_ids,
  })
}
