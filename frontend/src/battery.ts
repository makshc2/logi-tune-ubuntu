import type { Device } from './devices'

const batteryStates: Readonly<Record<number, string>> = {
  0: 'розряджається',
  1: 'заряджається',
  2: 'майже заряджено',
  3: 'заряджено',
  4: 'повільно заряджається',
  5: 'помилка батареї',
  6: 'температурна помилка'
}

export function batteryReading(device: Device | undefined, status: string, serviceUnavailable: boolean) {
  if (device?.status !== 'ready' || serviceUnavailable) {
    return { percent: null, charging: false, tone: 'unknown', state: status }
  }

  const level = device.fields.find(field => field.key === 'battery')?.numeric_value
  const code = device.fields.find(field => field.key === 'battery_state')?.numeric_value
  const percent = typeof level === 'number' && Number.isInteger(level) && level >= 0 && level <= 100 ? level : null
  const state = typeof code === 'number' ? batteryStates[code] : undefined
  const tone = percent === null ? 'unknown' : percent <= 20 ? 'low' : percent < 50 ? 'medium' : 'good'

  return {
    percent,
    charging: code === 1 || code === 2 || code === 4,
    tone,
    state: [percent === null && 'заряд невідомий', state ?? 'стан невідомий'].filter(Boolean).join(' · ')
  }
}
