import type {
  Attachment,
  Chat,
  ChatMessage,
  Model,
  ModelCatalog,
  Result,
  SendMessage,
} from './types'
import type { Thread, Message } from './examples'
import { ApiError, Http, notify } from './http'

type Job = { chatId: string; requestId: string }
export type Snapshot = { threads: Thread[]; jobs: Job[] }
const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

export class LiveClient {
  private state: Snapshot = { threads: [], jobs: [] }
  private listeners = new Set<() => void>()
  private retry = new Map<string, SendMessage>()
  models: Model[] = []
  constructor(public http: Http) {}
  getSnapshot = () => this.state
  subscribe = (fn: () => void) => {
    this.listeners.add(fn)
    return () => {
      this.listeners.delete(fn)
    }
  }
  private update(threads: Thread[], jobs = this.state.jobs) {
    this.state = { threads, jobs }
    this.listeners.forEach((fn) => fn())
  }
  async init() {
    const catalog = await this.http.request<ModelCatalog>('/models').catch((e) => {
      notify(e)
      return { models: [] }
    })
    this.models = catalog.models
    const chats = await this.http.list<Chat>('/chats')
    const threads: Thread[] = []
    const jobs: Job[] = []
    for (const chat of chats) {
      const messages = await this.http.list<ChatMessage>('/chats/' + chat.chat_id + '/messages')
      threads.push({ ...chat, messages })
      const replies = new Set(
        messages.filter((m) => m.role === 'assistant').map((m) => m.request_id),
      )
      for (const m of messages)
        if (m.request_id && !replies.has(m.request_id))
          jobs.push({ chatId: chat.chat_id, requestId: m.request_id })
    }
    const last = sessionStorage.getItem('lk.activeChat')
    threads.sort((a, b) => Number(b.chat_id === last) - Number(a.chat_id === last))
    this.update(threads, jobs)
  }
  async create() {
    const chat = await this.http.request<Chat>('/chats', 'POST', { title: 'Новый чат' })
    this.update([{ ...chat, messages: [] }, ...this.state.threads])
    return chat.chat_id
  }
  async rename(id: string, title: string) {
    await this.http.request('/chats/' + id, 'PATCH', { title })
    this.update(this.state.threads.map((t) => (t.chat_id === id ? { ...t, title } : t)))
  }
  async remove(id: string) {
    await this.http.request('/chats/' + id, 'DELETE')
    this.update(this.state.threads.filter((t) => t.chat_id !== id))
  }
  async send(id: string, payload: SendMessage, files: string[]) {
    const prev = this.retry.get(id)
    if (
      prev &&
      JSON.stringify({ ...payload, request_id: prev.request_id }) === JSON.stringify(prev)
    )
      payload = prev
    this.retry.set(id, payload)
    const requestId = payload.request_id
    await this.http.request<Result>('/chats/' + id + '/requests', 'POST', payload)
    this.retry.delete(id)
    const thread = this.state.threads.find((t) => t.chat_id === id)!
    const sent: Message = {
      message_id: requestId,
      request_id: requestId,
      role: 'user',
      content: payload.text,
      files,
      created_at: new Date().toISOString(),
    }
    this.update(
      [
        { ...thread, messages: [...thread.messages, sent] },
        ...this.state.threads.filter((t) => t !== thread),
      ],
      [...this.state.jobs, { chatId: id, requestId }],
    )
    if (thread.title === 'Новый чат' && !thread.messages.length) {
      const title = Array.from(payload.text.trim().replace(/\s+/g, ' ') || files[0] || thread.title)
        .slice(0, 52)
        .join('')
      void this.rename(id, title).catch(notify)
    }
    return undefined
  }
  async poll(requestId: string) {
    const job = this.state.jobs.find((j) => j.requestId === requestId)
    if (!job) return true
    let result: Result | undefined
    let issue: Message['issue']
    try {
      result = await this.http.request<Result>('/requests/' + encodeURIComponent(requestId))
      if (result.status === 'pending') return false
      if (result.status === 'failed') issue = { status: 'failed', code: result.error.code }
      if (result.status === 'blocked') issue = { status: 'blocked', code: result.reason_code }
    } catch (e) {
      if (!(e instanceof ApiError) || e.status >= 500 || e.status === 429) return false
      if (e.status === 410) issue = { status: 'expired', code: 'RESULT_EXPIRED' }
      else {
        notify(e)
        issue = { status: 'failed', code: e.code }
      }
    }
    if (!this.state.jobs.includes(job)) return true
    const threads = this.state.threads.map((t) => {
      if (t.chat_id !== job.chatId) return t
      const messages = t.messages.map((m) => (m.request_id === requestId ? { ...m, issue } : m))
      if (result?.status === 'done') {
        const model = this.models.find((m) => m.model_id === result.model_id)
        messages.push({
          message_id: requestId + '-answer',
          request_id: requestId,
          role: 'assistant',
          content: result.answer,
          model: model?.display_name ?? result.model_id,
          created_at: new Date().toISOString(),
          issue: undefined,
        })
      }
      return { ...t, messages }
    })
    this.update(
      threads,
      this.state.jobs.filter((j) => j !== job),
    )
    return true
  }
  async upload(id: string, file: File, update: (a: Attachment) => void) {
    const data = new FormData()
    data.append('file', file)
    const url = '/chats/' + id + '/attachments'
    let item = await this.http.request<Attachment>(url, 'POST', data)
    update(item)
    while (item.status === 'pending') {
      await pause(1200)
      item = await this.http.request<Attachment>(url + '/' + item.attachment_id)
      update(item)
    }
  }
  async discard(id: string, fileId: string) {
    await this.http.request('/chats/' + id + '/attachments/' + fileId, 'DELETE')
  }
}
