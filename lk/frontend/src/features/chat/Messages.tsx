import { useLayoutEffect, useRef, useState } from 'react'
import {
  Ban,
  Check,
  CircleAlert,
  Clock3,
  Copy,
  Download,
  FileText,
  LoaderCircle,
  ShieldCheck,
} from 'lucide-react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { Message } from '../../shared/api/examples'

const placeholder = /<[A-Z][A-Z_]*_\d+>/g

export function Answer({ text }: { text: string }) {
  const hasMask = Boolean(text.match(placeholder))
  return (
    <div className="answer">
      <Markdown
        skipHtml
        remarkPlugins={[remarkGfm]}
        allowedElements={[
          'p',
          'br',
          'hr',
          'strong',
          'em',
          'del',
          'a',
          'ul',
          'ol',
          'li',
          'blockquote',
          'pre',
          'code',
          'h1',
          'h2',
          'h3',
          'h4',
          'h5',
          'h6',
          'table',
          'thead',
          'tbody',
          'tr',
          'th',
          'td',
        ]}
        components={{
          table: ({ children }) => (
            <div className="table-wrap">
              <table>{children}</table>
            </div>
          ),
          a: ({ href, children }) =>
            href && /^https?:\/\//i.test(href) ? (
              <a href={href} target="_blank" rel="noreferrer noopener">
                {children}
              </a>
            ) : (
              <>{children}</>
            ),
        }}
      >
        {text.replace(placeholder, (match) => '`' + match + '`')}
      </Markdown>
      {hasMask && (
        <div className="note">
          <ShieldCheck size={15} />В угловых скобках указаны замены для скрытых данных.
        </div>
      )}
    </div>
  )
}

const date = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit' })

function MessageActions({ message }: { message: Message }) {
  const [status, setStatus] = useState<'idle' | 'done' | 'error'>('idle')
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(message.content)
      setStatus('done')
    } catch {
      setStatus('error')
    }
    window.setTimeout(() => setStatus('idle'), 1800)
  }
  const save = () => {
    const file = URL.createObjectURL(
      new Blob([message.content], { type: 'text/markdown;charset=utf-8' }),
    )
    const link = document.createElement('a')
    link.href = file
    link.download = 'answer.md'
    link.click()
    setTimeout(() => URL.revokeObjectURL(file), 1000)
  }
  return (
    <div className="message-actions">
      {message.content && (
        <button
          type="button"
          className="icon-button"
          title="Скопировать"
          aria-label={status === 'done' ? 'Скопировано' : 'Скопировать'}
          onClick={copy}
        >
          {status === 'done' ? <Check size={16} /> : <Copy size={16} />}
        </button>
      )}
      {message.role === 'assistant' && (
        <button
          type="button"
          className="icon-button"
          title="Скачать в Markdown"
          aria-label="Скачать в Markdown"
          onClick={save}
        >
          <Download size={17} />
        </button>
      )}
      {status === 'error' && <span role="alert">Не удалось скопировать</span>}
    </div>
  )
}

const errorDescriptions: Record<string, string> = {
  NOT_FOUND: 'Чат не найден.',
  BUSY: 'Дождитесь ответа на предыдущее сообщение.',
  DLP_POLICY: 'Запрос остановлен правилами безопасности.',
  CONTEXT_UNSAFE: 'Историю чата нельзя безопасно отправить. Начните новый чат.',
  BUDGET_EXCEEDED: 'Закончился бюджет на внешние модели.',
  UNKNOWN_OUTCOME: 'Неизвестно, получила ли модель запрос. Автоматически мы его не повторяем.',
  RESULT_EXPIRED: 'Ответ не удалось получить вовремя.',
  DEMO_LIMIT_EXCEEDED: 'Превышен лимит символов в демо-режиме. Сообщение не отправлено.',
  TOO_LARGE:
    'Запрос с историей и файлами превышает 64 КиБ. Сократите сообщение или начните новый чат.',
}
export function describeError(code: string) {
  if (code.startsWith('DLP_') && code !== 'DLP_POLICY')
    return 'Не удалось проверить текст, он не отправлен модели. Попробуйте позже.'
  if (code.startsWith('MODEL_') || code === 'UNSUPPORTED_CAPABILITY')
    return 'Модель недоступна или не подходит. Выберите другую.'
  if (code.startsWith('PROVIDER_')) return 'Ошибка на стороне модели.'
  return errorDescriptions[code] ?? 'Внутренняя ошибка.'
}

function Issue({ issue }: { issue: NonNullable<Message['issue']> }) {
  const { status, code } = issue
  return (
    <div className={'issue ' + status} role="alert">
      {status === 'blocked' ? (
        <Ban size={18} />
      ) : status === 'expired' ? (
        <Clock3 size={18} />
      ) : (
        <CircleAlert size={18} />
      )}
      <div>
        <strong>
          {
            {
              blocked: 'Запрос заблокирован',
              failed: 'Сбой при отправке',
              expired: 'Время ожидания истекло',
            }[status]
          }
        </strong>
        <p>{describeError(code)}</p>
      </div>
    </div>
  )
}

export function Messages({ messages, pending }: { messages: Message[]; pending: boolean }) {
  const view = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const container = view.current!
    // A single exchange opens at the question, even on a narrow phone.
    container.scrollTop = messages.length <= 2 && !pending ? 0 : container.scrollHeight
  }, [messages, pending])

  return (
    <div className="chat-scroll" ref={view} role="log" aria-label="Сообщения">
      <div className="thread content-width">
        {messages.map((m) =>
          m.role === 'user' ? (
            <div className="question" key={m.message_id} id={m.message_id}>
              <div className="question-body">
                {m.files?.map((name, i) => (
                  <div className="file-label" key={i}>
                    <FileText size={16} />
                    {name}
                  </div>
                ))}
                {m.content}
              </div>
              <div className="question-meta">
                <MessageActions message={m} />
                <time dateTime={m.created_at}>{date.format(new Date(m.created_at))}</time>
              </div>
              {m.issue && <Issue issue={m.issue} />}
            </div>
          ) : (
            <article className="reply" key={m.message_id} id={m.message_id}>
              <header className="message-heading">
                <img src="/gateway.svg" width="25" height="25" alt="" />
                <strong>{m.model ?? 'LLM Gateway'}</strong>
                <time dateTime={m.created_at}>{date.format(new Date(m.created_at))}</time>
              </header>
              <Answer text={m.content} />
              <MessageActions message={m} />
            </article>
          ),
        )}
        {pending && (
          <div className="pending-response">
            <LoaderCircle size={18} className="spin" />
            Ожидание ответа…
          </div>
        )}
      </div>
    </div>
  )
}
