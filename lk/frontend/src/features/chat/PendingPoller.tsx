import { useEffect } from 'react'
import type { DemoClient } from '../../shared/api/demoClient'

export function PendingPoller({ client, id }: { client: DemoClient; id: string }) {
  useEffect(() => {
    let delay = 350
    let timer: number
    function poll() {
      window.clearTimeout(timer)
      if (!client.poll(id)) {
        timer = window.setTimeout(poll, delay)
        delay = Math.min(delay * 2, 5000)
      }
    }
    timer = window.setTimeout(poll, delay)
    window.addEventListener('online', poll)
    return () => {
      window.clearTimeout(timer)
      window.removeEventListener('online', poll)
    }
  }, [client, id])
  return null
}
