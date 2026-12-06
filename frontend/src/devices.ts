import axios from 'axios'
import { defineStore } from 'pinia'
import { computed, ref, shallowRef } from 'vue'
// @ts-expect-error TS5097: node --test needs the .ts extension
import { t } from './i18n/index.ts'

export const deviceIds = ['dock', 'mouse', 'keyboard', 'camera'] as const
export type DeviceId = typeof deviceIds[number]

export interface Reading {
  label: string
  value: string
  group: string
  key: string | null
  numeric_value: number | null
}

export interface Device {
  id: DeviceId
  name: string
  unavailable: string | null
  status: 'ready' | 'offline' | 'busy' | 'denied' | 'error' | 'reading'
  fields: Reading[]
}

export const api = axios.create({
  baseURL: new URL('/api/', window.location.origin).href,
  timeout: 30000,
  headers: { Accept: 'application/json', 'X-Logi-Request': '1' }
})

function deviceStore(id: DeviceId) {
  return defineStore(id, () => {
    const device = shallowRef<Device | null>(null)
    return { device }
  })
}

export const useMouse = deviceStore('mouse')
export const useKeyboard = deviceStore('keyboard')
export const useDock = deviceStore('dock')
export const useCamera = deviceStore('camera')

export const useDevices = defineStore('devices', () => {
  const stores = { dock: useDock(), mouse: useMouse(), keyboard: useKeyboard(), camera: useCamera() }
  const devices = computed(() => deviceIds.flatMap(id => stores[id].device ?? []))
  const loading = ref(false)
  const error = ref('')
  const updated = ref<Date | null>(null)

  async function refresh(signal: AbortSignal) {
    if (loading.value || signal.aborted) return
    loading.value = true
    try {
      const { data } = await api.get<{ devices: Device[] }>('devices', { signal })
      for (const id of deviceIds) {
        stores[id].device = data.devices.find(device => device.id === id) ?? null
      }
      updated.value = new Date()
      error.value = ''
    } catch {
      if (!signal.aborted) error.value = t('devices.error.offline')
    } finally {
      loading.value = false
    }
  }

  async function repairPcm(signal: AbortSignal) {
    const { data } = await api.post<Device & { message: string }>('dock/repair-pcm', {}, {
      signal, headers: { 'X-Logi-Request': '1' }
    })
    stores.dock.device = data
    return data.message
  }

  return { devices, loading, error, updated, refresh, repairPcm }
})
