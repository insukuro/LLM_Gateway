import { useEffect, useState } from 'react'
import { Workspace } from './App'
import { SignIn } from '../pages/SignIn'
import { Http, message, notify } from '../shared/api/http'
import { LiveClient } from '../shared/api/LiveClient'
import type { User } from '../shared/api/types'
import { loadAccess, saveAccess } from '../features/admin/access/serverAccess'
import type { AccessData } from '../features/admin/access/accessData'

type Session = { user: User; client: LiveClient; data: AccessData }

async function connect(http: Http, user: User): Promise<Session> {
  const client = new LiveClient(http)
  if (user.must_change_password)
    return { user, client, data: { users: [user], roles: [], overrides: {}, revision: 0 } }
  await client.init()
  return { user, client, data: await loadAccess(client, user) }
}

export function LiveApp() {
  const [session, setSession] = useState<Session | null>()
  const [changing, setChanging] = useState(false)
  const [error, setError] = useState('')
  const [http] = useState(
    () =>
      new Http(() => {
        setSession(null)
        setChanging(false)
      }),
  )
  useEffect(() => {
    let current = true
    http
      .request<User>('/auth/me')
      .then((user) => (current ? connect(http, user) : null))
      .then((s) => {
        if (current) setSession(s)
      })
      .catch((e) => {
        if (current) {
          if (e.status !== 401) setError(message(e))
          setSession(null)
        }
      })
    return () => {
      current = false
    }
  }, [http])
  if (session === undefined) return null
  async function logout() {
    try {
      await http.request('/auth/logout', 'POST')
      setSession(null)
      setChanging(false)
    } catch (e) {
      notify(e)
    }
  }
  if (!session || changing || session.user.must_change_password)
    return (
      <SignIn
        live
        key={session?.user.user_id ?? 'login'}
        user={session?.user}
        initialError={error}
        onLogin={async (username, password) => {
          const user = await http.request<User>('/auth/login', 'POST', { username, password })
          setSession(await connect(http, user))
          setError('')
          return true
        }}
        onLogout={changing ? () => setChanging(false) : logout}
        onChangePassword={async (old_password, new_password) => {
          await http.request('/auth/password', 'POST', { old_password, new_password })
          setChanging(false)
          setSession(null)
        }}
      />
    )
  const { client, user, data } = session
  return (
    <Workspace
      user={user}
      data={data}
      client={client}
      logout={logout}
      changePassword={() => setChanging(true)}
      audit={[]}
      record={() => {}}
      setData={() => {}}
      commit={async (next, target, password) => {
        try {
          await saveAccess(client, data, next, target, password)
          const fresh = await loadAccess(client, user)
          setSession((prev) => (prev === session ? { ...session, data: fresh } : prev))
        } catch (e) {
          notify(e)
        }
      }}
    />
  )
}
