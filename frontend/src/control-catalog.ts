// @ts-expect-error TS5097: node --experimental-strip-types потребує розширення .ts, Vite його теж приймає
import { chordLabel } from './evdev-codes.ts'
// @ts-expect-error TS5097: node --test needs the .ts extension
import { language, t } from './i18n/index.ts'

export type Action = { kind: 'default' } | { kind: 'keys'; codes: number[] } | { kind: 'media'; code: number }
  | { kind: 'desktop'; id: string } | { kind: 'command'; argv: string[] }
export type Device = 'mouse' | 'keyboard'
export type View = 'top' | 'left' | 'none'
export type Confidence = 'high' | 'medium' | 'low'

interface Entry {
  view: View
  side: boolean
  confidence: Confidence
  text: string
}

const mouse: Readonly<Record<string, Entry>> = {
  '0052': { view: 'top', side: false, confidence: 'high',
    text: 'control.explain.mouse.0052' },
  '0053': { view: 'left', side: true, confidence: 'medium', text: 'control.explain.mouse.0053' },
  '0056': { view: 'left', side: true, confidence: 'medium', text: 'control.explain.mouse.0056' },
  '00C3': { view: 'left', side: true, confidence: 'medium',
    text: 'control.explain.mouse.00C3' },
  '00C4': { view: 'top', side: false, confidence: 'high', text: 'control.explain.mouse.00C4' },
  '00D7': { view: 'none', side: false, confidence: 'low',
    text: 'control.explain.mouse.00D7' }
}

const key = (text: string, confidence: Confidence = 'high'): Entry => ({ view: 'top', side: false, confidence, text })
const keyboard: Readonly<Record<string, Entry>> = {
  '00C7': key('control.explain.keyboard.00C7'),
  '00C8': key('control.explain.keyboard.00C8'),
  '00E2': key('control.explain.keyboard.00E2'),
  '00E3': key('control.explain.keyboard.00E3'),
  '0103': key('control.explain.keyboard.0103'),
  '0108': key('control.explain.keyboard.0108'),
  '011C': key('control.explain.keyboard.011C', 'medium'),
  '00E4': key('control.explain.keyboard.00E4'),
  '00E5': key('control.explain.keyboard.00E5'),
  '00E6': key('control.explain.keyboard.00E6'),
  '00E7': key('control.explain.keyboard.00E7'),
  '00E8': key('control.explain.keyboard.00E8'),
  '00E9': key('control.explain.keyboard.00E9'),
  '000A': key('control.explain.keyboard.000A'),
  '010A': key('control.explain.keyboard.010A'),
  '00EA': key('control.explain.keyboard.00EA'),
  '006F': key('control.explain.keyboard.006F')
}

const unknown: Entry = { view: 'none', side: false, confidence: 'low', text: 'control.explain.unknown' }

function entry(device: Device, cid: string | null | undefined): Entry {
  const table = device === 'mouse' ? mouse : keyboard
  return (cid && Object.hasOwn(table, cid) ? table[cid] : undefined) ?? unknown
}

export const explain = (device: Device, cid: string | null | undefined) => t(entry(device, cid).text)
export const viewFor = (device: Device, cid: string | null | undefined) => entry(device, cid).view
export const located = (device: Device, cid: string | null | undefined) => entry(device, cid).view !== 'none'
export const side = (device: Device, cid: string | null | undefined) => entry(device, cid).side
export const confidence = (device: Device, cid: string | null | undefined) => entry(device, cid).confidence

function plural(count: number) {
  if (language.value !== 'uk') return count === 1 ? 'one' : 'many'
  const tens = count % 100
  const units = count % 10
  if (tens >= 11 && tens <= 14) return 'many'
  if (units === 1) return 'one'
  if (units >= 2 && units <= 4) return 'few'
  return 'many'
}

export const buttonCountLabel = (count: number) => t('control.buttons.' + plural(count), { count })

export const mediaNames: Readonly<Record<number, string>> = {
  get 113() { return t('control.media.113') },
  get 114() { return t('control.media.114') },
  get 115() { return t('control.media.115') },
  get 163() { return t('control.media.163') },
  get 164() { return t('control.media.164') },
  get 165() { return t('control.media.165') }
}

export function actionSummary(action: Action) {
  switch (action.kind) {
    case 'default': return t('control.action.default')
    case 'keys': return chordLabel(action.codes)
    case 'media': return mediaNames[action.code] ?? String(action.code)
    case 'desktop': return action.id
    case 'command': {
      const [path = '', ...args] = action.argv
      return args.length ? `${path} · ${t('control.args.' + plural(args.length), { count: args.length })}` : path
    }
  }
}
