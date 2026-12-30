import { vi } from 'vitest'
import { Http } from './http'
import { LiveClient } from './LiveClient'

afterEach(() => vi.unstubAllGlobals())

test('авторизация не требует CSRF, изменение чата использует токен и cookie', async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(Response.json({}))
    .mockResolvedValueOnce(Response.json({ csrf_token: 'test-csrf' }))
    .mockResolvedValueOnce(new Response(null, { status: 204 }))
  vi.stubGlobal('fetch', fetch)
  const api = new Http(vi.fn())
  await api.request('/auth/login', 'POST', { username: 'test', password: 'fake' })
  await api.request('/chats/abc', 'DELETE')
  expect(fetch.mock.calls.map(([url]) => url)).toEqual([
    '/api/v1/auth/login',
    '/api/v1/auth/csrf',
    '/api/v1/chats/abc',
  ])
  const init = fetch.mock.calls[2][1]
  expect(init.headers.get('X-CSRF-Token')).toBe('test-csrf')
  expect(init.credentials).toBe('same-origin')
})

test('после загрузки истории клиент восстанавливает запрос через GET и не дублирует POST', async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(Response.json({ models: [] }))
    .mockResolvedValueOnce(
      Response.json({ items: [{ chat_id: 'abc', title: 'Тест' }], next_cursor: null }),
    )
    .mockResolvedValueOnce(
      Response.json({
        items: [{ message_id: '1', role: 'user', request_id: 'r1', content: 'Тест' }],
        next_cursor: null,
      }),
    )
    .mockResolvedValueOnce(Response.json({ status: 'pending' }))
    .mockResolvedValueOnce(Response.json({ status: 'done', answer: 'Ответ', model_id: 'test' }))
  vi.stubGlobal('fetch', fetch)
  const client = new LiveClient(new Http(vi.fn()))
  await client.init()
  expect(client.getSnapshot().jobs).toEqual([{ chatId: 'abc', requestId: 'r1' }])
  expect(await client.poll('r1')).toBe(false)
  expect(await client.poll('r1')).toBe(true)
  expect(client.getSnapshot().threads[0].messages.at(-1)?.content).toBe('Ответ')
  expect(fetch.mock.calls.every(([, init]) => init.method === 'GET')).toBe(true)
})

test('переход по курсору сохраняет фильтр и причину просмотра', async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(Response.json({ items: [1], next_cursor: 'a+b' }))
    .mockResolvedValueOnce(Response.json({ items: [2], next_cursor: null }))
  vi.stubGlobal('fetch', fetch)
  const http = new Http(vi.fn())
  expect(
    await http.list('/admin/chats/abc/messages', {}, { 'X-Audit-Reason': 'SUPPORT_CASE' }),
  ).toEqual([1, 2])
  expect(fetch.mock.calls[1][0]).toContain('cursor=a%2Bb')
  expect(fetch.mock.calls[1][1].headers.get('X-Audit-Reason')).toBe('SUPPORT_CASE')
})
