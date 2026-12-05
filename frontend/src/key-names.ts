// @ts-expect-error TS5097: node --experimental-strip-types потребує розширення .ts
import { evdevCodes } from './evdev-codes.ts'

const names: Record<string, string> = {
  MetaLeft: 'Super (ліва)', MetaRight: 'Super (права)',
  ControlLeft: 'Ctrl (ліва)', ControlRight: 'Ctrl (права)',
  ShiftLeft: 'Shift (ліва)', ShiftRight: 'Shift (права)',
  AltLeft: 'Alt (ліва)', AltRight: 'Alt (права)',
  Space: 'Пробіл', Enter: 'Enter', Tab: 'Tab', Escape: 'Esc', Backspace: 'Backspace', Delete: 'Delete',
  ArrowLeft: 'Стрілка ←', ArrowRight: 'Стрілка →', ArrowUp: 'Стрілка ↑', ArrowDown: 'Стрілка ↓',
  Home: 'Home', End: 'End', PageUp: 'Page Up', PageDown: 'Page Down', PrintScreen: 'Print Screen'
}

const hints: Record<string, string> = {
  MetaLeft: 'Клавіша з логотипом системи (Windows), ліворуч від пробілу.',
  MetaRight: 'Клавіша з логотипом системи (Windows), праворуч від пробілу.'
}

const byCode = new Map(Object.entries(evdevCodes).map(([name, code]) => [code, name]))

export function keyId(code: number) {
  return byCode.get(code)
}

export function keyName(id: string) {
  return names[id] ?? id.replace(/^(Key|Digit)/, '')
}

export function keyHint(id: string) {
  return hints[id]
}
