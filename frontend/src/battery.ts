import type { Device } from './devices'
// @ts-expect-error TS5097: node --test needs the .ts extension
import { t } from './i18n/index.ts'

const batteryStates: Readonly<Record<number, string>> = {
  0: 'battery.discharging',
  1: 'battery.charging',
  2: 'battery.almostFull',
  3: 'battery.full',
  4: 'battery.slowCharging',
  5: 'battery.error',
  6: 'battery.temperatureError'
}

export function batteryReading(device: Device | undefined, status: string, serviceUnavailable: boolean) {
  if (device?.status !== 'ready' || serviceUnavailable) {
    return { percent: null, charging: false, tone: 'unknown', state: status }
  }

  const level = device.fields.find(field => field.key === 'battery')?.numeric_value
  const code = device.fields.find(field => field.key === 'battery_state')?.numeric_value
  const percent = typeof level === 'number' && Number.isInteger(level) && level >= 0 && level <= 100 ? level : null
  const stateKey = typeof code === 'number' ? batteryStates[code] : undefined
  const tone = percent === null ? 'unknown' : percent <= 20 ? 'low' : percent < 50 ? 'medium' : 'good'

  return {
    percent,
    charging: code === 1 || code === 2 || code === 4,
    tone,
    state: [percent === null && t('battery.levelUnknown'), t(stateKey ?? 'battery.stateUnknown')].filter(Boolean).join(' · ')
  }
}
