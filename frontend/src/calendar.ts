import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api } from './devices'
// @ts-expect-error TS5097: node --test needs the .ts extension
import { t } from './i18n/index.ts'

export interface CalendarMeeting {
  id: string
  title: string
  start: string
  end: string
  joinable: boolean
}

export interface CalendarState {
  configured: boolean
  connected: boolean
  pending: boolean
  source: '' | 'ical' | 'oauth' | 'system'
  account: string
  meetings: CalendarMeeting[]
  unavailable: string | null
}

interface ActionResult {
  unavailable: string | null
  message?: string
}

export const useCalendar = defineStore('calendar', () => {
  const state = ref<CalendarState | null>(null)
  const message = ref('')
  const failure = ref('')
  const busy = ref(false)

  async function load(signal: AbortSignal) {
    try {
      const { data } = await api.get<CalendarState>('calendar', { signal })
      state.value = data
    } catch {
      if (!signal.aborted) failure.value = t('calendar.error.load')
    }
  }

  async function act(request: () => Promise<{ data: ActionResult }>, signal: AbortSignal) {
    if (busy.value) return
    busy.value = true
    message.value = ''
    failure.value = ''
    try {
      const { data } = await request()
      if (data.unavailable) failure.value = data.unavailable
      else message.value = data.message ?? ''
    } catch {
      if (!signal.aborted) failure.value = t('calendar.error.command')
    } finally {
      busy.value = false
    }
    await load(signal)
  }

  const connect = (signal: AbortSignal) => act(() => api.post<ActionResult>('calendar/connect', {}, { signal }), signal)
  const connectFeed = (url: string, signal: AbortSignal) => act(() => api.post<ActionResult>('calendar/ical', { url }, { signal }), signal)
  const sources = ref<{ uid: string; name: string }[]>([])
  async function listSystem(signal: AbortSignal) {
    try {
      const { data } = await api.get('calendar/system', { signal })
      sources.value = data.calendars ?? []
      failure.value = data.unavailable || (sources.value.length ? '' : t('calendar.error.noSystem'))
    } catch {
      if (!signal.aborted) failure.value = t('calendar.error.listSystem')
    }
  }
  async function connectSystem(uid: string, signal: AbortSignal) {
    await act(() => api.post<ActionResult>('calendar/system', { uid }, { signal }), signal)
    sources.value = sources.value.filter((source) => source.uid !== uid)
  }
  const disconnect = (signal: AbortSignal) => act(() => api.post<ActionResult>('calendar/disconnect', {}, { signal }), signal)
  const join = (id: string, signal: AbortSignal) => act(() => api.post<ActionResult>('calendar/join', { id }, { signal }), signal)

  return { state, message, failure, busy, load, sources, listSystem, connectSystem, connect, connectFeed, disconnect, join }
})
