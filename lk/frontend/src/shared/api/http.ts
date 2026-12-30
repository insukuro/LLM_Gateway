export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message)
  }
}
export function message(e: unknown) {
  if (e instanceof ApiError) {
    if (e.status === 412)
      return 'Порядок ролей изменился. Обновите страницу перед повторной правкой.'
    if (e.status === 403) return 'Доступ запрещён. Проверьте права или войдите заново.'
    if (e.status === 401) return 'Неверное имя пользователя или пароль.'
    return e.message
  }
  return 'Сервис недоступен. Проверьте соединение и повторите попытку.'
}
export const notify = (e: unknown) => window.alert(message(e))

export class Http {
  constructor(private expired: () => void) {}
  async request<T>(
    path: string,
    method = 'GET',
    body?: unknown,
    headers: Record<string, string> = {},
    capture?: (headers: Headers) => void,
  ): Promise<T> {
    const h = new Headers(headers)
    if (method !== 'GET' && path !== '/auth/login') {
      const csrf = await this.request<{ csrf_token: string }>('/auth/csrf')
      h.set('X-CSRF-Token', csrf.csrf_token)
    }
    if (body !== undefined && !(body instanceof FormData)) h.set('Content-Type', 'application/json')
    const res = await fetch('/api/v1' + path, {
      method,
      headers: h,
      credentials: 'same-origin',
      cache: 'no-store',
      redirect: 'error',
      body: body instanceof FormData ? body : JSON.stringify(body),
    })
    if (!res.ok) {
      if (res.status === 401 && path !== '/auth/login') this.expired()
      const data = await res.json().catch(() => null)
      throw new ApiError(
        res.status,
        data?.error?.code ?? 'HTTP_ERROR',
        data?.error?.message ?? 'Сервис недоступен.',
      )
    }
    capture?.(res.headers)
    return res.status === 204 ? (undefined as T) : await res.json()
  }
  async list<T>(
    path: string,
    filters: Record<string, string> = {},
    headers: Record<string, string> = {},
    capture?: (headers: Headers) => void,
  ) {
    const q = new URLSearchParams({ ...filters, limit: '100' })
    const result: T[] = []
    do {
      const page = await this.request<{ items: T[]; next_cursor: string | null }>(
        path + '?' + q,
        'GET',
        undefined,
        headers,
        capture,
      )
      result.push(...page.items)
      if (!page.next_cursor) break
      q.set('cursor', page.next_cursor)
    } while (q.has('cursor'))
    return result
  }
}
