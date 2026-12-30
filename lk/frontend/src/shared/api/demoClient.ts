import { exampleThreads, models, type Message, type Thread } from './examples'
import type { SendMessage } from './types'

const responses = {
  plan: 'Для первой недели я бы предложил такой порядок работы.\n\n1. В понедельник выбрать основной сценарий и критерий успеха.\n2. Во вторник подготовить макеты и согласовать формат данных.\n3. В среду собрать кликабельный прототип.\n4. В четверг провести пять коротких тестов.\n5. В пятницу разобрать результаты и зафиксировать объём разработки.',
  summary:
    '**План на месяц**\n\n- Определить ключевой сценарий и проверить прототип.\n- Реализовать основную функцию и подключить API.\n- Проверить интеграцию, исправить ошибки и открыть пилот.',
  file: 'Вложение добавлено к сообщению. В локальном макете содержимое файла не обрабатывается.',
  mask: 'Для подтверждения встречи свяжитесь с участником по номеру <PHONE_1>.',
  hello: 'Здравствуйте! Какую задачу обсудим?',
  sample:
    'Это пример ответа в локальной версии чата. Сообщение останется на этой странице до её обновления.',
}
const failures = {
  blocked: 'DLP_POLICY',
  failed: 'PROVIDER_ERROR',
  expired: 'RESULT_EXPIRED',
} as const

type Scenario = keyof typeof responses | keyof typeof failures
type Job = { chatId: string; requestId: string; start: number; modelId: string; scenario: Scenario }
export type ChatState = { threads: Thread[]; jobs: Job[] }

function scenario({ text, attachment_ids }: SendMessage): Scenario {
  const command = text.trim().toLowerCase()
  if (
    command === '/blocked' ||
    command === '/failed' ||
    command === '/expired' ||
    command === '/mask'
  )
    return command.slice(1) as Scenario
  if (attachment_ids.length) return 'file'
  if (/привет|здравствуй/.test(command)) return 'hello'
  if (/кратк|сократ|выжимк|короче|резюм/.test(command)) return 'summary'
  if (/недел|план|задач|подробн|этап/.test(command)) return 'plan'
  return 'sample'
}

// Only opaque IDs, timing and the fixture selector survive a reload. No message content.
function readJobs(key: string): Job[] {
  try {
    const list: unknown = JSON.parse(sessionStorage.getItem(key) ?? '[]')
    if (!Array.isArray(list)) return []
    return list.filter(
      (job): job is Job =>
        job &&
        typeof job.chatId === 'string' &&
        typeof job.requestId === 'string' &&
        typeof job.start === 'number' &&
        Number.isFinite(new Date(job.start).getTime()) &&
        typeof job.modelId === 'string' &&
        (Object.hasOwn(responses, job.scenario) || Object.hasOwn(failures, job.scenario)),
    )
  } catch {
    return []
  }
}

function newThread(id: string): Thread {
  return { chat_id: id, created_at: new Date().toISOString(), title: 'Новый чат', messages: [] }
}

export class DemoClient {
  private key: string
  private state: ChatState
  private listeners = new Set<() => void>()

  constructor(userId: string) {
    this.key = 'lk.pending.' + userId
    const threads = userId === 'u1' ? exampleThreads() : []
    const jobs = readJobs(this.key)
    for (const job of jobs) {
      let thread = threads.find((t) => t.chat_id === job.chatId)
      if (!thread) {
        thread = newThread(job.chatId)
        threads.unshift(thread)
      }
      thread.messages.push({
        message_id: job.requestId,
        request_id: job.requestId,
        created_at: new Date(job.start).toISOString(),
        role: 'user',
        content: 'Сообщение отправлено до обновления страницы',
      })
    }
    this.state = { threads, jobs }
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }
  getSnapshot = () => this.state

  private update(threads: Thread[], jobs = this.state.jobs) {
    this.state = { threads, jobs }
    try {
      if (jobs.length) sessionStorage.setItem(this.key, JSON.stringify(jobs))
      else sessionStorage.removeItem(this.key)
    } catch {
      /* The preview also works with browser storage disabled. */
    }
    this.listeners.forEach((notify) => notify())
  }

  create() {
    const id = crypto.randomUUID()
    this.update([newThread(id), ...this.state.threads])
    return id
  }
  rename(id: string, title: string) {
    if (title.trim())
      this.update(
        this.state.threads.map((t) => (t.chat_id === id ? { ...t, title: title.trim() } : t)),
      )
  }
  remove(id: string) {
    if (!this.state.jobs.some((j) => j.chatId === id))
      this.update(this.state.threads.filter((t) => t.chat_id !== id))
  }

  send(chatId: string, payload: SendMessage, files: string[]): string | undefined {
    const { text, request_id, model_preference } = payload
    const { threads, jobs } = this.state
    const thread = threads.find((t) => t.chat_id === chatId)
    if (!thread) return 'NOT_FOUND'
    if (thread.messages.some((m) => m.request_id === request_id)) return
    if (jobs.some((job) => job.chatId === chatId)) return 'BUSY'
    if (text.trim() === '/limit') return 'DEMO_LIMIT_EXCEEDED'
    const history = thread.messages
      .filter((m) => !m.issue)
      .slice(-20)
      .map((m) => m.content)
      .join('')
    if (new TextEncoder().encode(history + text).length > 65536) return 'TOO_LARGE'
    const modelId =
      model_preference.mode === 'required' ? model_preference.model_id : models[0].model_id
    const job: Job = {
      chatId,
      requestId: request_id,
      modelId,
      scenario: scenario(payload),
      start: Date.now(),
    }
    const message: Message = {
      message_id: request_id,
      role: 'user',
      content: text,
      files,
      request_id,
      created_at: new Date().toISOString(),
    }
    const initialTitle = text.trim().replace(/\s+/g, ' ') || files[0] || thread.title
    const title =
      thread.messages.length || thread.title !== 'Новый чат'
        ? thread.title
        : Array.from(initialTitle).slice(0, 52).join('')
    this.update(
      [
        { ...thread, title, messages: [...thread.messages, message] },
        ...threads.filter((t) => t !== thread),
      ],
      [...jobs, job],
    )
  }

  poll(requestId: string) {
    const { threads, jobs } = this.state
    const job = jobs.find((j) => j.requestId === requestId)
    if (!job) return true
    if (!navigator.onLine || Date.now() - job.start < 1550) return false
    const { scenario, modelId } = job
    const next = threads.map((thread) => {
      if (thread.chat_id !== job.chatId) return thread
      if (scenario === 'blocked' || scenario === 'failed' || scenario === 'expired') {
        return {
          ...thread,
          messages: thread.messages.map((m) =>
            m.request_id !== requestId
              ? m
              : { ...m, issue: { status: scenario, code: failures[scenario] } },
          ),
        }
      }
      const reply: Message = {
        message_id: requestId + '-answer',
        request_id: requestId,
        role: 'assistant',
        content: responses[scenario],
        created_at: new Date().toISOString(),
        model: models.find((m) => m.model_id === modelId)?.display_name,
      }
      return { ...thread, messages: [...thread.messages, reply] }
    })
    this.update(
      next,
      jobs.filter((j) => j !== job),
    )
    return true
  }
}
