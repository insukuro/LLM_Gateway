import type { components } from '../../../shared/api/schema'
import type { Alert, AuditEntry, UsageGroup, UsageSummary } from '../../../shared/api/types'

export type ReportChat = {
  chat_id: string
  user_id: string
  title: string
}

export const otherChats: ReportChat[] = [
  { chat_id: 'chat-0142', user_id: 'u2', title: 'План встречи' },
  { chat_id: 'chat-0141', user_id: 'u3', title: 'Инструкция для команды' },
  { chat_id: 'chat-0138', user_id: 'u4', title: 'Обратная связь' },
  { chat_id: 'chat-0136', user_id: 'u2', title: 'Письмо партнёрам' },
  { chat_id: 'chat-0131', user_id: 'u5', title: 'Архив документов' },
  { chat_id: 'chat-0128', user_id: 'u3', title: 'Заметки к докладу' },
]

export function readSampleHistory(chatId: string) {
  const examples: Record<string, [string, string]> = {
    'chat-0142': [
      'Составь повестку встречи по итогам квартала.',
      'Начните с ключевых результатов. Обсудите отклонения от плана, затем выберите три задачи на следующий квартал и назначьте ответственных.',
    ],
    'chat-0141': [
      'Что включить в инструкцию по передаче задач?',
      'Укажите цель, срок и ответственного. Приложите ссылки на материалы и опишите, как проверить результат.',
    ],
    'chat-0138': [
      'Как попросить коллег оставить отзыв о семинаре?',
      'Коллеги, что из материалов семинара вы уже применили в работе? Какие темы стоит разобрать подробнее?',
    ],
    'chat-0136': [
      'Напиши короткое приглашение на встречу.',
      'Добрый день! Предлагаю обсудить план совместной работы в четверг. Подскажите, в какое время вам удобно встретиться?',
    ],
    'chat-0131': [
      'Как называть файлы в архиве?',
      'Начинайте с даты в формате ГГГГ-ММ-ДД, далее укажите название документа и версию.',
    ],
    'chat-0128': [
      'Помоги подготовить выступление на пять минут.',
      'Отведите минуту на описание проблемы, три минуты на примеры и минуту на выводы.',
    ],
  }
  return examples[chatId]
}

const now = Date.now()
const minutesAgo = (minutes: number) => new Date(now - minutes * 60_000).toISOString()

export const initialAudit: AuditEntry[] = [
  {
    audit_id: 'a1',
    actor_id: 'u1',
    action: 'Назначение роли',
    target_id: 'u2',
    outcome: 'allowed',
    occurred_at: minutesAgo(14),
  },
  {
    audit_id: 'a2',
    actor_id: 'u1',
    action: 'Чтение истории',
    target_id: 'chat-0141',
    outcome: 'allowed',
    occurred_at: minutesAgo(68),
  },
  {
    audit_id: 'a3',
    actor_id: 'u3',
    action: 'Изменение роли',
    target_id: '@everyone',
    outcome: 'denied',
    occurred_at: minutesAgo(187),
  },
  {
    audit_id: 'a4',
    actor_id: 'u1',
    action: 'Сброс пароля',
    target_id: 'u4',
    outcome: 'allowed',
    occurred_at: minutesAgo(1554),
  },
  {
    audit_id: 'a5',
    actor_id: 'u1',
    action: 'Создание пользователя',
    target_id: 'u5',
    outcome: 'allowed',
    occurred_at: minutesAgo(20570),
  },
]

function sample(
  chatId: string,
  minutes: number,
  requests: number,
  input: number,
  output: number,
  unknown: number,
  incident?: Pick<Alert, 'verdict' | 'entity_counts' | 'policy_ids'>,
) {
  const chat = otherChats.find((item) => item.chat_id === chatId)
  if (!chat) throw new Error('Чат не найден')
  const scope = { chat_id: chatId, user_id: chat.user_id, occurred_at: minutesAgo(minutes) }
  const summary: UsageSummary = {
    requests,
    input_tokens_known: input,
    output_tokens_known: output,
    unknown_usage_requests: unknown,
    alerts: incident ? 1 : 0,
  }
  const alert: Alert | undefined = incident && {
    ...scope,
    ...incident,
    request_id: `req-${minutes}`,
    event_id: `ev-${minutes}`,
  }
  return { ...scope, summary, alert }
}

// Синтетические срезы расхода для фильтров. В API группировку выполняет сервер.
export const samples = [
  sample('chat-0142', 22, 17, 12450, 3820, 1, {
    verdict: 'mask',
    entity_counts: { PHONE: 2, EMAIL: 1 },
    policy_ids: ['PII-01'],
  }),
  sample('chat-0141', 84, 12, 8500, 5170, 0, {
    verdict: 'block',
    entity_counts: { PASSPORT: 1 },
    policy_ids: ['DOC-03'],
  }),
  sample('chat-0138', 205, 8, 5140, 1240, 0, {
    verdict: 'mask',
    entity_counts: { EMAIL: 4 },
    policy_ids: ['PII-01'],
  }),
  sample('chat-0136', 1472, 6, 3680, 1530, 0),
  sample('chat-0131', 2830, 4, 2410, 680, 2, {
    verdict: 'block',
    entity_counts: { CARD: 1 },
    policy_ids: ['FIN-02'],
  }),
  sample('chat-0128', 7260, 10, 5500, 3840, 0, {
    verdict: 'mask',
    entity_counts: { PHONE: 1 },
    policy_ids: ['PII-01'],
  }),
]

export type GroupBy = components['parameters']['GroupBy']

export function groupUsage(rows: typeof samples, groupBy: GroupBy): UsageGroup[] {
  const grouped = new Map<string | null, UsageSummary>()
  for (const { user_id, chat_id, summary } of rows) {
    const id = groupBy === 'user' ? user_id : groupBy === 'chat' ? chat_id : null
    const total = grouped.get(id)
    if (total) {
      total.requests += summary.requests
      total.input_tokens_known += summary.input_tokens_known
      total.output_tokens_known += summary.output_tokens_known
      total.unknown_usage_requests += summary.unknown_usage_requests
      total.alerts += summary.alerts
    } else {
      grouped.set(id, { ...summary })
    }
  }
  return Array.from(grouped, ([group_id, summary]) => ({ group_id, summary }))
}
