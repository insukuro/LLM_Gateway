import { LiveClient } from '../../shared/api/LiveClient'
import { ApiError, message } from '../../shared/api/http'
import { useLayoutEffect, useRef, useState, type DragEvent } from 'react'
import {
  ArrowUp,
  Check,
  ChevronDown,
  CircleAlert,
  FileText,
  LoaderCircle,
  Paperclip,
  X,
  Box,
} from 'lucide-react'
import type { Attachment, Model, Permission, SendMessage } from '../../shared/api/types'
import type { DemoClient } from '../../shared/api/demoClient'
import { Popover } from '../../shared/ui/Popover'
import { describeError } from './Messages'

interface ComposerProps {
  client: DemoClient | LiveClient
  chatId: string
  pending: boolean
  longHistory: boolean
  models: Model[]
  rights: Set<Permission>
}

const formats = ['.txt', '.docx', '.pdf', '.png', '.jpg', '.jpeg']
function validate(file: File) {
  if (file.size > 10 * 1024 * 1024) return 'Файл больше 10 МБ'
  if (!file.size) return 'Файл пуст'
  if (!formats.some((ext) => file.name.toLowerCase().endsWith(ext)))
    return 'Нужен TXT, DOCX, PDF, PNG или JPEG'
}

export function Composer({ client, chatId, pending, longHistory, models, rights }: ComposerProps) {
  const [text, setText] = useState('')
  const [files, setFiles] = useState<Attachment[]>([])
  const [error, setError] = useState('')
  const [drag, setDrag] = useState(false)
  const [selected, setSelected] = useState<string>()
  const canUpload = rights.has('attachment.upload')
  const input = useRef<HTMLInputElement>(null)
  const editor = useRef<HTMLTextAreaElement>(null)
  const choices = [
    ...(rights.has('model.auto')
      ? [{ model_id: 'auto', display_name: 'Авто', available: true }]
      : []),
    ...models,
  ]
  const model = choices.find((m) => m.model_id === selected) ?? choices[0]
  const [sending, setSending] = useState(false)
  const uploaded = useRef(new Set<string>())
  const disabled =
    sending ||
    pending ||
    !models.length ||
    (!text.trim() && !files.length) ||
    files.some((file) => file.status !== 'ready')

  useLayoutEffect(() => {
    if (!editor.current) return
    editor.current.style.height = 'auto'
    editor.current.style.height = editor.current.scrollHeight + 'px'
  }, [text])

  function addFiles(list: FileList | null) {
    if (sending || !list?.length || !canUpload) return
    if (list.length + files.length > 4) {
      setError('К сообщению можно приложить до четырёх файлов.')
      return
    }
    setError('')
    const additions = Array.from(list)
    const items = additions.map((file): Attachment => {
      const problem = validate(file)
      return {
        chat_id: chatId,
        attachment_id: crypto.randomUUID(),
        filename: file.name,
        status: problem ? 'failed' : 'pending',
        error: problem ? { code: 'FILE_ERROR', message: problem } : null,
      }
    })
    setFiles((prev) => [...prev, ...items])
    if (client instanceof LiveClient) {
      items.forEach((item, i) => {
        if (item.status === 'failed') return
        let id = item.attachment_id
        function update(next: Attachment) {
          const previous = id
          id = next.attachment_id
          uploaded.current.add(id)
          setFiles((prev) => prev.map((f) => (f.attachment_id === previous ? next : f)))
        }
        void client.upload(chatId, additions[i], update).catch((e) =>
          update({
            ...item,
            attachment_id: id,
            status: 'failed',
            error: { code: 'UPLOAD', message: message(e) },
          }),
        )
      })
      return
    }
    window.setTimeout(() => {
      setFiles((prev) =>
        prev.map((file) =>
          items.includes(file) && file.status === 'pending' ? { ...file, status: 'ready' } : file,
        ),
      )
    }, 1000)
  }

  async function send() {
    if (disabled) return
    const payload: SendMessage = {
      request_id: crypto.randomUUID(),
      text,
      attachment_ids: files.map((f) => f.attachment_id),
      model_preference:
        model.model_id === 'auto'
          ? { mode: 'auto' }
          : { mode: 'required', model_id: model.model_id },
    }
    try {
      const response = client.send(
        chatId,
        payload,
        files.map((file) => file.filename),
      )
      if (response instanceof Promise) setSending(true)
      const problem = response instanceof Promise ? await response : response
      if (problem) {
        setError(describeError(problem))
        return
      }
      setText('')
      setFiles([])
      setError('')
      editor.current?.focus()
    } catch (e) {
      setError(
        e instanceof ApiError && e.code === 'DEMO_LIMIT_EXCEEDED'
          ? describeError(e.code)
          : message(e),
      )
    } finally {
      setSending(false)
    }
  }

  function drop(e: DragEvent) {
    e.preventDefault()
    setDrag(false)
    addFiles(e.dataTransfer.files)
  }

  if (!rights.has('chat.send'))
    return <div className="note">Отправка сообщений в этом чате недоступна.</div>
  return (
    <div className="composer-area content-width">
      {longHistory && (
        <div className="note">Модель видит только последние 20 сообщений этого чата.</div>
      )}
      {!models.length && <div className="note">Нет доступных моделей.</div>}
      {error && (
        <div className="note" role="alert">
          <CircleAlert size={16} />
          {error}
        </div>
      )}
      <form
        className={'composer' + (drag ? ' dragging' : '')}
        onSubmit={(e) => {
          e.preventDefault()
          send()
        }}
        onDragOver={(e) => {
          e.preventDefault()
          if (canUpload) setDrag(true)
        }}
        onDragLeave={(e) => {
          if (!(e.relatedTarget instanceof Node) || !e.currentTarget.contains(e.relatedTarget))
            setDrag(false)
        }}
        onDrop={drop}
      >
        {files.length > 0 && (
          <>
            <div className="file-list">
              {files.map((file) => (
                <div className="upload" key={file.attachment_id}>
                  <FileText size={19} />
                  <div className="file-info">
                    <div className="ellipsis">{file.filename}</div>
                    <span role="status">
                      {file.status === 'failed' ? (
                        file.error?.message
                      ) : file.status === 'ready' ? (
                        'Готово'
                      ) : (
                        <>
                          <LoaderCircle className="spin" size={12} />
                          Обработка…
                        </>
                      )}
                    </span>
                  </div>
                  <button
                    className="icon-button"
                    type="button"
                    aria-label={'Убрать ' + file.filename}
                    disabled={
                      sending || (client instanceof LiveClient && file.status === 'pending')
                    }
                    onClick={async () => {
                      if (
                        client instanceof LiveClient &&
                        uploaded.current.has(file.attachment_id)
                      ) {
                        try {
                          await client.discard(chatId, file.attachment_id)
                        } catch (e) {
                          setError(message(e))
                          return
                        }
                      }
                      setFiles((prev) => prev.filter((f) => f !== file))
                      setError('')
                    }}
                  >
                    <X size={15} />
                  </button>
                </div>
              ))}
            </div>
            <p className="file-note">
              Модель получит только текст. При распознавании возможны ошибки. Для следующего вопроса
              приложите файл ещё раз.
            </p>
          </>
        )}
        <textarea
          ref={editor}
          readOnly={sending}
          placeholder={drag ? 'Отпустите файлы здесь' : 'Напишите сообщение…'}
          aria-label="Сообщение"
          rows={1}
          value={text}
          onChange={(e) => {
            setText(e.target.value)
            setError('')
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              send()
            }
          }}
        />
        <div className="composer-tools">
          {canUpload && (
            <>
              <input
                type="file"
                accept={formats.join(',')}
                multiple
                hidden
                aria-label="Выбрать файлы"
                ref={input}
                onChange={(e) => {
                  addFiles(e.target.files)
                  e.target.value = ''
                }}
              />
              <button
                type="button"
                className="icon-button attach"
                onClick={() => input.current?.click()}
                title="Прикрепить файлы"
                aria-label="Прикрепить файлы"
              >
                <Paperclip size={20} />
              </button>
              <span className="divider" />
            </>
          )}
          {model && models.length > 0 && (
            <Popover
              label={'Выбрать модель, ' + model.display_name}
              className="models"
              trigger={
                <>
                  <Box size={17} />
                  <span className="ellipsis">{model.display_name}</span>
                  <ChevronDown size={15} />
                </>
              }
            >
              {choices.map((m) => (
                <button
                  type="button"
                  key={m.model_id}
                  disabled={!m.available}
                  onClick={() => setSelected(m.model_id)}
                  aria-pressed={model.model_id === m.model_id}
                >
                  {m.display_name}
                  {model.model_id === m.model_id && <Check size={16} />}
                </button>
              ))}
            </Popover>
          )}
          <button
            type="submit"
            className="send"
            aria-label="Отправить"
            title="Отправить"
            disabled={disabled}
          >
            {pending ? (
              <LoaderCircle size={19} className="spin" />
            ) : (
              <ArrowUp size={21} strokeWidth={2} />
            )}
          </button>
        </div>
      </form>
    </div>
  )
}
