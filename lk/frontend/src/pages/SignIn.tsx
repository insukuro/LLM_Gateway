import { useState } from 'react'
import { Eye, EyeOff } from 'lucide-react'
import type { User } from '../shared/api/types'

function Secret({ label, name }: { label: string; name: string }) {
  const [visible, setVisible] = useState(false)
  return (
    <label className="field">
      {label}
      <span className="password-input">
        <input
          type={visible ? 'text' : 'password'}
          name={name}
          required
          autoComplete={name === 'password' ? 'current-password' : 'new-password'}
        />
        <button
          type="button"
          className="icon-button"
          aria-label={visible ? 'Скрыть пароль' : 'Показать пароль'}
          onClick={() => setVisible(!visible)}
        >
          {visible ? <EyeOff size={18} /> : <Eye size={18} />}
        </button>
      </span>
    </label>
  )
}

export function SignIn({
  user,
  onLogin,
  onChangePassword,
  onLogout,
}: {
  user?: User
  onLogin: (name: string) => boolean
  onChangePassword: () => void
  onLogout: () => void
}) {
  const [error, setError] = useState('')
  return (
    <main className="signin">
      <form
        className="account-form"
        onSubmit={(e) => {
          e.preventDefault()
          const fields = new FormData(e.currentTarget)
          if (user) {
            if (fields.get('password') === fields.get('new'))
              setError('Новый пароль должен отличаться от текущего.')
            else if (fields.get('new') !== fields.get('repeat')) setError('Пароли не совпадают.')
            else onChangePassword()
          } else if (!onLogin(String(fields.get('username')).trim()))
            setError('Неверное имя пользователя или пароль.')
        }}
      >
        <div className="brand">
          <img width="30" height="30" alt="" src="/gateway.svg" />
          LLM Gateway
        </div>
        <h1>{user ? 'Смена пароля' : 'Вход в личный кабинет'}</h1>
        {!user ? (
          <label className="field">
            Имя пользователя
            <input name="username" autoComplete="username" required />
          </label>
        ) : null}
        <Secret
          label={
            !user ? 'Пароль' : user.must_change_password ? 'Временный пароль' : 'Текущий пароль'
          }
          name="password"
        />
        {user && (
          <>
            <Secret label="Новый пароль" name="new" />
            <Secret label="Повторите новый пароль" name="repeat" />
          </>
        )}
        {error && <div role="alert">{error}</div>}
        <button className="button primary" type="submit">
          {user ? 'Сменить пароль' : 'Войти'}
        </button>
        {user ? (
          <button type="button" className="button" onClick={onLogout}>
            {user.must_change_password ? 'Выйти' : 'Отмена'}
          </button>
        ) : (
          <button className="button" type="button" onClick={() => onLogin('Александр Волков')}>
            Войти в демо
          </button>
        )}
      </form>
    </main>
  )
}
