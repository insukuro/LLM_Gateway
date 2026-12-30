import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { vi } from 'vitest'
import { ReportsPanel } from './ReportsPanel'
import { otherChats } from './reportData'

const props = {
  users: [
    {
      user_id: 'u2',
      username: 'Анна Смирнова',
      role_ids: [],
      active: true,
      must_change_password: false,
    },
    {
      user_id: 'u3',
      username: 'Михаил Орлов',
      role_ids: [],
      active: true,
      must_change_password: false,
    },
  ],
  chats: otherChats,
  audit: [],
}

test('при смене группировки расход без данных остаётся в отдельной колонке', async () => {
  const user = userEvent.setup()
  render(<ReportsPanel section="usage" {...props} />)
  await user.selectOptions(screen.getByRole('combobox', { name: 'Пользователь' }), 'u2')
  const row = screen.getByRole('row', { name: /Анна Смирнова/ })
  expect(within(row).getAllByRole('cell')[1]).toHaveTextContent('23')
  expect(screen.getByRole('columnheader', { name: /неизвестным расходом/ })).toBeVisible()
  expect(within(row).getAllByRole('cell')[4]).toHaveTextContent('1')
  const group = screen.getByRole('combobox', { name: 'Группировка' })
  await user.selectOptions(group, 'chat')
  expect(screen.getByRole('row', { name: /chat-0142/ })).toBeVisible()
  expect(screen.getByRole('row', { name: /chat-0136/ })).toBeVisible()
  await user.selectOptions(group, 'none')
  expect(screen.getByRole('row', { name: /Всего 23/ })).toBeVisible()
})

test('инциденты фильтруются по чату и времени без раскрытия переписки', async () => {
  const user = userEvent.setup()
  render(<ReportsPanel section="alerts" {...props} />)
  await user.selectOptions(screen.getByRole('combobox', { name: 'Чат' }), 'chat-0142')
  expect(screen.getByText('Телефон × 2')).toBeVisible()
  expect(screen.getByText('Маскировка')).toBeVisible()
  expect(screen.queryByText('План встречи')).not.toBeInTheDocument()
  expect(screen.queryByText('Блокировка')).not.toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('Конец периода'), { target: { value: '2001-01-01' } })
  expect(screen.getByRole('status')).toHaveTextContent('нет данных')
  await user.click(screen.getByRole('button', { name: 'Сбросить фильтры' }))
  expect(screen.getAllByText('Блокировка').length).toBeGreaterThan(0)
})

test('история доступна только с правом, причиной и после записи в аудит', async () => {
  const user = userEvent.setup()
  const onReadHistory = vi.fn().mockRejectedValueOnce(new Error('503')).mockResolvedValue(undefined)
  const { rerender } = render(<ReportsPanel section="audit" {...props} />)
  expect(screen.queryByRole('button', { name: 'Открыть историю' })).not.toBeInTheDocument()
  rerender(<ReportsPanel section="audit" {...props} onReadHistory={onReadHistory} />)
  await user.click(screen.getByRole('button', { name: 'Открыть историю' }))
  await user.selectOptions(screen.getByRole('combobox', { name: 'Чат' }), 'chat-0142')
  const submit = screen.getByRole('button', { name: 'Открыть' })
  expect(submit).toBeDisabled()
  await user.selectOptions(
    screen.getByRole('combobox', { name: 'Причина просмотра' }),
    'SECURITY_REVIEW',
  )
  await user.click(submit)
  expect(onReadHistory).toHaveBeenCalledWith('chat-0142', 'SECURITY_REVIEW')
  expect(await screen.findByRole('alert')).toHaveTextContent('Доступ к истории закрыт')
  expect(screen.queryByText(/Составь повестку/)).not.toBeInTheDocument()
  await user.click(submit)
  expect(await screen.findByText(/Составь повестку/)).toBeVisible()
})
