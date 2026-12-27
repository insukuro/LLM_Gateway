import { useState } from 'react'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AccessPanel } from './AccessPanel'
import { createAccessData } from './accessData'
import { previewPermissions } from './permissions'

const models = [
  {
    model_id: 'claude-sonnet-4',
    display_name: 'Claude Sonnet 4',
    provider_id: 'provider1',
    available: true,
    context_window: null,
    max_output_tokens: null,
  },
]

function Panel({ section }: { section: 'users' | 'roles' | 'overrides' }) {
  const [data, setData] = useState(createAccessData)
  return (
    <AccessPanel
      section={section}
      data={data}
      currentUserId="u1"
      chats={[]}
      models={models}
      onChange={setData}
    />
  )
}

test('Администратор меняет доступ другого пользователя, но не свой', async () => {
  const user = userEvent.setup()
  render(<Panel section="users" />)
  expect(
    screen.queryByRole('button', { name: 'Изменить пользователя Александр Волков' }),
  ).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Добавить' }))
  await user.type(screen.getByLabelText('Имя пользователя'), 'Новый сотрудник')
  await user.type(screen.getByLabelText('Временный пароль'), '1234')
  expect(screen.queryByRole('checkbox', { name: 'Администратор' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('checkbox', { name: 'Сотрудник' }))
  await user.click(screen.getByRole('button', { name: 'Создать' }))
  const row = screen.getByRole('row', { name: /Новый сотрудник/ })
  expect(row).toHaveTextContent('Временный пароль')
  await user.click(within(row).getByRole('button', { name: /Изменить пользователя/ }))
  await user.click(screen.getByRole('checkbox', { name: 'Учётная запись активна' }))
  await user.click(screen.getByRole('button', { name: 'Сохранить' }))
  expect(row).toHaveTextContent('Отключён')
})

test('Порядок ролей меняется с клавиатуры, @everyone защищена', async () => {
  const user = userEvent.setup()
  render(<Panel section="roles" />)
  screen.getByRole('button', { name: 'Поднять роль Сотрудник' }).focus()
  await user.keyboard('{Enter}')
  expect(screen.getByRole('row', { name: /Сотрудник/ })).toHaveTextContent('2')
  expect(screen.queryByRole('button', { name: 'Изменить роль @everyone' })).not.toBeInTheDocument()
})

test('При смене порядка ролей устаревший редактор предлагает обновить данные', async () => {
  const user = userEvent.setup()
  const data = createAccessData()
  const props = {
    models,
    currentUserId: 'u1',
    chats: [],
    onChange: () => {
      throw new Error('Устаревшие данные')
    },
  }
  const { rerender } = render(<AccessPanel section="roles" data={data} {...props} />)
  await user.click(screen.getByRole('button', { name: 'Изменить роль Сотрудник' }))
  rerender(
    <AccessPanel section="roles" data={{ ...data, revision: data.revision + 1 }} {...props} />,
  )
  expect(screen.queryByRole('button', { name: 'Сохранить' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Обновить список' }))
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

test('У личного исключения есть три состояния, результат доступен в предварительном просмотре', async () => {
  const user = userEvent.setup()
  render(<Panel section="overrides" />)
  await user.click(screen.getByRole('button', { name: 'Изменить исключение для Елена Белова' }))
  expect(screen.getByRole('radio', { name: 'Запретить' })).toBeChecked()
  await user.click(screen.getByRole('radio', { name: 'Наследовать' }))
  expect(screen.getByRole('button', { name: 'Удалить исключение' })).toBeEnabled()
  await user.click(screen.getByRole('radio', { name: 'Разрешить' }))
  await user.click(screen.getByRole('button', { name: 'Сохранить' }))
  await user.click(screen.getByRole('button', { name: 'Итоговые права' }))
  await user.selectOptions(screen.getByLabelText('Пользователь'), 'u4')
  await user.selectOptions(screen.getByLabelText('Ресурс'), 'model:claude-sonnet-4')
  expect(screen.getByRole('dialog')).toHaveTextContent('Разрешено')
})

test('В предварительном расчёте запрет главнее по умолчанию, при исключениях ролей главнее разрешение, а персональная настройка сильнее обеих', () => {
  const { roles, users } = createAccessData()
  const user = users[1]
  const [first, second] = user.role_ids
  roles[1].permissions['model.use'] = 'deny'
  expect(previewPermissions(user, roles).has('model.use')).toBe(false)
  const granted = previewPermissions(user, roles, [
    { subject_type: 'role', subject_id: first, permissions: { 'model.use': 'deny' } },
    { subject_type: 'role', subject_id: second, permissions: { 'model.use': 'allow' } },
  ])
  expect(granted.has('model.use')).toBe(true)
  const denied = previewPermissions(user, roles, [
    { subject_type: 'role', subject_id: 'everyone', permissions: { 'model.use': 'allow' } },
    { subject_type: 'user', subject_id: user.user_id, permissions: { 'model.use': 'deny' } },
  ])
  expect(denied.has('model.use')).toBe(false)
})
