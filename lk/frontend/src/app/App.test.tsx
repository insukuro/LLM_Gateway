import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { vi } from 'vitest'
import { App } from './App'
import { DemoClient } from '../shared/api/demoClient'
import { Answer } from '../features/chat/Messages'

const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }))
const write = (text: string) =>
  fireEvent.change(screen.getByLabelText('Сообщение'), { target: { value: text } })
const send = (text: string) => {
  write(text)
  click('Отправить')
}
const advance = () =>
  act(() => {
    vi.advanceTimersByTime(3100)
  })

beforeEach(() => {
  sessionStorage.clear()
  vi.useFakeTimers()
})
afterEach(() => {
  vi.useRealTimers()
  sessionStorage.clear()
})

test('k35 — после обновления и восстановления связи получаем один ответ без повтора отправки', () => {
  const sent = vi.spyOn(DemoClient.prototype, 'send')
  const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
  const page = render(<App />)
  click('Новый чат')
  click('Выбрать модель, Авто')
  click('Claude Sonnet 4')
  send('Привет, это проверка восстановления!')
  expect(screen.getByRole('button', { name: 'Отправить' })).toBeDisabled()
  const stored = sessionStorage.getItem('lk.pending.u1')
  expect(stored).toContain(sent.mock.calls[0][1].request_id)
  expect(stored).not.toContain('проверка')
  expect(localStorage.length).toBe(0)
  page.unmount()
  render(<App />)
  advance()
  expect(screen.getByText('Ожидание ответа…')).toBeVisible()
  online.mockReturnValue(true)
  fireEvent(window, new Event('online'))
  expect(sent).toHaveBeenCalledTimes(1)
  const log = within(screen.getByRole('log'))
  expect(log.getByText('Claude Sonnet 4')).toBeVisible()
  expect(log.getAllByText('Здравствуйте! Какую задачу обсудим?')).toHaveLength(1)
  expect(sessionStorage.getItem('lk.pending.u1')).toBeNull()
})

test('k36 — Markdown выводит разметку текста, исключает HTML, скрипты, опасные ссылки и изображения', () => {
  const { container } = render(
    <Answer
      text={
        '**Итог** [опасно](javascript:alert(1)) ![внешняя картинка](https://example.org/file)\n\n<script>alert(1)</script>\n\n<img src="https://example.org/x" />'
      }
    />,
  )
  expect(container.querySelector('strong')).toHaveTextContent('Итог')
  expect(container.querySelector('img,script,a,iframe,object')).toBeNull()
})

test('возможность удалить чат возвращается после ответа, отказ и сбой различимы', () => {
  render(<App />)
  send('/blocked')
  fireEvent.click(
    within(screen.getByRole('main')).getByRole('button', { name: /Действия с чатом/ }),
  )
  expect(screen.getByRole('button', { name: 'Удалить чат' })).toBeDisabled()
  advance()
  expect(screen.getByText('Запрос заблокирован')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Удалить чат' })).toBeEnabled()
  fireEvent.keyDown(document, { key: 'Escape' })
  send('/failed')
  advance()
  expect(screen.getByText('Ошибка на стороне модели.')).toBeVisible()
  send('/expired')
  advance()
  expect(screen.getByText('Ответ не удалось получить вовремя.')).toBeVisible()
  send('/limit')
  expect(screen.getByLabelText('Сообщение')).toHaveValue('/limit')
  expect(screen.getByText(/Превышен лимит символов/)).toBeVisible()
})

test('файл можно убрать и заменить, до завершения подготовки отправка недоступна', () => {
  render(<App />)
  const input = screen.getByLabelText('Выбрать файлы')
  const button = screen.getByRole('button', { name: 'Отправить' })
  fireEvent.change(input, { target: { files: [new File(['test'], 'data.zip')] } })
  expect(screen.getByText('Нужен TXT, DOCX, PDF, PNG или JPEG')).toBeVisible()
  click('Убрать data.zip')
  fireEvent.change(input, { target: { files: [new File(['test'], 'data.txt')] } })
  expect(button).toBeDisabled()
  expect(screen.getByText(/При распознавании/)).toBeVisible()
  advance()
  expect(button).toBeEnabled()
  fireEvent.click(button)
  expect(screen.getByText('data.txt')).toBeVisible()
  expect(screen.queryByText('Готово')).not.toBeInTheDocument()
})

test('для входа с временным паролем нужно пройти смену пароля, у сотрудника нет админки', () => {
  render(<App />)
  click('Меню профиля')
  click('Выйти')
  const login = () => {
    fireEvent.change(screen.getByLabelText('Имя пользователя'), { target: { value: 'u5' } })
    fireEvent.change(screen.getByLabelText('Пароль'), { target: { value: 'demo' } })
    click('Войти')
  }
  login()
  expect(screen.queryByRole('log')).toBeNull()
  fireEvent.change(screen.getByLabelText('Временный пароль'), { target: { value: 'test' } })
  fireEvent.change(screen.getByLabelText('Новый пароль'), { target: { value: 'demo' } })
  fireEvent.change(screen.getByLabelText('Повторите новый пароль'), { target: { value: 'demo' } })
  click('Сменить пароль')
  login()
  expect(screen.getByRole('button', { name: 'Новый чат' })).toBeVisible()
  expect(screen.queryByText('Администрирование')).toBeNull()
})
