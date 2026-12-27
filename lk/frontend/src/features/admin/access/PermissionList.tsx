import { useId } from 'react'
import type { Effect, Permission, Role } from '../../../shared/api/types'
import { groups, permissions, permissionLabels } from './permissions'

const options: { value: Effect; label: string }[] = [
  { value: 'inherit', label: 'Наследовать' },
  { value: 'allow', label: 'Разрешить' },
  { value: 'deny', label: 'Запретить' },
]

type Props = { keys?: Permission[] } & (
  | { preview: Set<Permission> }
  | {
      value: Role['permissions']
      allowed: Set<Permission>
      onChange?: (value: Role['permissions']) => void
    }
)

export function PermissionList(props: Props) {
  const prefix = useId()
  function setPermission(key: Permission, effect: Effect) {
    if ('preview' in props) return
    const next = { ...props.value, [key]: effect }
    if (effect === 'inherit') delete next[key]
    props.onChange?.(next)
  }

  return (
    <div className="access-permissions">
      {Object.entries(groups).map(([group, title]) => {
        const rows = (props.keys ?? permissions).filter((key) => key.startsWith(group + '.'))
        if (!rows.length) return null
        return (
          <section key={group}>
            <h3>{title}</h3>
            {rows.map((key) => (
              <div key={key} className="access-permission">
                <span>{permissionLabels[key]}</span>
                {'preview' in props ? (
                  props.preview.has(key) ? (
                    <strong>Разрешено</strong>
                  ) : (
                    <span className="muted">Запрещено</span>
                  )
                ) : (
                  <div
                    className="access-effects"
                    role="radiogroup"
                    aria-label={permissionLabels[key]}
                  >
                    {options.map(({ value, label }) => (
                      <label key={value}>
                        <input
                          type="radio"
                          className="sr-only"
                          name={prefix + key}
                          value={value}
                          disabled={
                            !props.onChange || (value === 'allow' && !props.allowed.has(key))
                          }
                          checked={(props.value[key] ?? 'inherit') === value}
                          onChange={() => setPermission(key, value)}
                        />
                        <span>{label}</span>
                      </label>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </section>
        )
      })}
    </div>
  )
}
