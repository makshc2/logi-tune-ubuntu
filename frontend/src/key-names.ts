// @ts-expect-error TS5097: node --experimental-strip-types потребує розширення .ts
import { evdevCodes } from './evdev-codes.ts'
// @ts-expect-error TS5097: node --test needs the .ts extension
import { t } from './i18n/index.ts'

const names: Record<string, string> = {
  MetaLeft: 'keys.name.MetaLeft', MetaRight: 'keys.name.MetaRight',
  ControlLeft: 'keys.name.ControlLeft', ControlRight: 'keys.name.ControlRight',
  ShiftLeft: 'keys.name.ShiftLeft', ShiftRight: 'keys.name.ShiftRight',
  AltLeft: 'keys.name.AltLeft', AltRight: 'keys.name.AltRight',
  Space: 'keys.name.Space', Enter: 'Enter', Tab: 'Tab', Escape: 'Esc', Backspace: 'Backspace', Delete: 'Delete',
  ArrowLeft: 'keys.name.ArrowLeft', ArrowRight: 'keys.name.ArrowRight',
  ArrowUp: 'keys.name.ArrowUp', ArrowDown: 'keys.name.ArrowDown',
  Home: 'Home', End: 'End', PageUp: 'Page Up', PageDown: 'Page Down', PrintScreen: 'Print Screen'
}

const hints: Record<string, string> = {
  MetaLeft: 'keys.hint.MetaLeft',
  MetaRight: 'keys.hint.MetaRight'
}

const byCode = new Map(Object.entries(evdevCodes).map(([name, code]) => [code, name]))

export function keyId(code: number) {
  return byCode.get(code)
}

export function keyName(id: string) {
  const name = names[id]
  if (name === undefined) return id.replace(/^(Key|Digit)/, '')
  return name.startsWith('keys.name.') ? t(name) : name
}

export function keyHint(id: string) {
  const hint = hints[id]
  return hint === undefined ? undefined : t(hint)
}
