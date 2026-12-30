import type { LiveClient } from '../../shared/api/LiveClient'
import { useEffect } from 'react'
import type { DemoClient } from '../../shared/api/demoClient'

export function PendingPoller({ client, id }: { client: DemoClient | LiveClient; id: string }) {
  useEffect(() => {
    let delay = 350
    let timer: number
    let stopped = false
    let running = false
    async function poll() {
      if (stopped || running) return
      running = true
      window.clearTimeout(timer)
      const done = client.poll(id)
      const finished = typeof done === 'boolean' ? done : await done
      running = false
      if (!finished && !stopped) {
        timer = window.setTimeout(poll, delay)
        delay = Math.min(delay * 2, 5000)
      }
    }
    timer = window.setTimeout(poll, delay)
    window.addEventListener('online', poll)
    return () => {
      stopped = true
      window.clearTimeout(timer)
      window.removeEventListener('online', poll)
    }
  }, [client, id])
  return null
}
