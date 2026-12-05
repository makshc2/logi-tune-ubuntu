// @ts-expect-error TS5097: node --experimental-strip-types потребує розширення .ts, Vite його теж приймає
import { chordLabel } from './evdev-codes.ts'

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
    text: 'Натискання коліщатка: середній клік (відкриття посилання у новій вкладці, автопрокручування).' },
  '0053': { view: 'left', side: true, confidence: 'medium', text: 'Крок назад у браузері або документі.' },
  '0056': { view: 'left', side: true, confidence: 'medium', text: 'Крок вперед у браузері або документі.' },
  '00C3': { view: 'left', side: true, confidence: 'medium',
    text: 'Кнопка жестів під великим пальцем: утримуйте й рухайте мишею для жестів; у цій панелі це звичайна кнопка.' },
  '00C4': { view: 'top', side: false, confidence: 'high', text: 'Перемикає режим коліщатка: вільний/покроковий.' },
  '00D7': { view: 'none', side: false, confidence: 'low',
    text: 'Службова кнопка 00D7: фізичне розташування не підтверджено.' }
}

const key = (text: string, confidence: Confidence = 'high'): Entry => ({ view: 'top', side: false, confidence, text })
const keyboard: Readonly<Record<string, Entry>> = {
  '00C7': key('Зменшує яскравість екрана.'),
  '00C8': key('Збільшує яскравість екрана.'),
  '00E2': key('Зменшує підсвічування клавіш.'),
  '00E3': key('Збільшує підсвічування клавіш.'),
  '0103': key('Запускає диктування голосом.'),
  '0108': key('Відкриває вибір емодзі.'),
  '011C': key('Вмикає/вимикає мікрофон.', 'medium'),
  '00E4': key('Попередня композиція.'),
  '00E5': key('Відтворення або пауза.'),
  '00E6': key('Наступна композиція.'),
  '00E7': key('Вимикає звук.'),
  '00E8': key('Зменшує гучність.'),
  '00E9': key('Збільшує гучність.'),
  '000A': key('Відкриває калькулятор.'),
  '010A': key('Створює знімок екрана.'),
  '00EA': key('Відкриває контекстне меню (як правий клік).'),
  '006F': key('Блокує екран.')
}

const unknown: Entry = { view: 'none', side: false, confidence: 'low', text: 'Фізичне розташування не підтверджено.' }

function entry(device: Device, cid: string | null | undefined): Entry {
  const table = device === 'mouse' ? mouse : keyboard
  return (cid && Object.hasOwn(table, cid) ? table[cid] : undefined) ?? unknown
}

export const explain = (device: Device, cid: string | null | undefined) => entry(device, cid).text
export const viewFor = (device: Device, cid: string | null | undefined) => entry(device, cid).view
export const located = (device: Device, cid: string | null | undefined) => entry(device, cid).view !== 'none'
export const side = (device: Device, cid: string | null | undefined) => entry(device, cid).side
export const confidence = (device: Device, cid: string | null | undefined) => entry(device, cid).confidence

function plural(count: number, one: string, few: string, many: string) {
  const tens = count % 100
  const units = count % 10
  if (tens >= 11 && tens <= 14) return many
  if (units === 1) return one
  if (units >= 2 && units <= 4) return few
  return many
}

export const buttonCountLabel = (count: number) => `${count} ${plural(count, 'кнопка', 'кнопки', 'кнопок')}`

export const mediaNames: Readonly<Record<number, string>> = {
  113: 'Вимкнути звук',
  114: 'Тихіше',
  115: 'Гучніше',
  163: 'Наступний трек',
  164: 'Відтворення / пауза',
  165: 'Попередній трек'
}

export function actionSummary(action: Action) {
  switch (action.kind) {
    case 'default': return 'Стандартна дія'
    case 'keys': return chordLabel(action.codes)
    case 'media': return mediaNames[action.code] ?? String(action.code)
    case 'desktop': return action.id
    case 'command': {
      const [path = '', ...args] = action.argv
      return args.length ? `${path} · ${args.length} ${plural(args.length, 'аргумент', 'аргументи', 'аргументів')}` : path
    }
  }
}
