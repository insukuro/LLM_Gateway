import { accessControls, type AccessProps } from './accessData'
import { OverridesPanel } from './OverridesPanel'
import { RolesPanel } from './RolesPanel'
import { UsersPanel } from './UsersPanel'
import './access.css'

export function AccessPanel({
  section,
  ...props
}: AccessProps & { section: 'users' | 'roles' | 'overrides' }) {
  const { allowed } = accessControls(props)
  if (
    section === 'users' &&
    (allowed.has('admin.users.read') || allowed.has('admin.users.manage'))
  ) {
    return <UsersPanel {...props} />
  }
  if (
    section === 'roles' &&
    (allowed.has('admin.roles.read') || allowed.has('admin.roles.manage'))
  ) {
    return <RolesPanel {...props} />
  }
  if (section === 'overrides' && allowed.has('admin.overrides.manage')) {
    return <OverridesPanel {...props} />
  }
  return <p role="alert">Нет доступа к этому разделу.</p>
}
