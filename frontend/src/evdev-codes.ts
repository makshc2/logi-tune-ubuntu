export const evdevCodes: Readonly<Record<string, number | undefined>> = {
  KeyA: 30, KeyB: 48, KeyC: 46, KeyD: 32, KeyE: 18, KeyF: 33, KeyG: 34,
  KeyH: 35, KeyI: 23, KeyJ: 36, KeyK: 37, KeyL: 38, KeyM: 50, KeyN: 49,
  KeyO: 24, KeyP: 25, KeyQ: 16, KeyR: 19, KeyS: 31, KeyT: 20, KeyU: 22,
  KeyV: 47, KeyW: 17, KeyX: 45, KeyY: 21, KeyZ: 44,
  Digit1: 2, Digit2: 3, Digit3: 4, Digit4: 5, Digit5: 6, Digit6: 7,
  Digit7: 8, Digit8: 9, Digit9: 10, Digit0: 11,
  ControlLeft: 29, ControlRight: 97, ShiftLeft: 42, ShiftRight: 54,
  AltLeft: 56, AltRight: 100, MetaLeft: 125, MetaRight: 126,
  Space: 57, Enter: 28, Tab: 15, Escape: 1, Backspace: 14, Delete: 111,
  ArrowLeft: 105, ArrowRight: 106, ArrowUp: 103, ArrowDown: 108,
  Home: 102, End: 107, PageUp: 104, PageDown: 109,
  F1: 59, F2: 60, F3: 61, F4: 62, F5: 63, F6: 64, F7: 65, F8: 66,
  F9: 67, F10: 68, F11: 87, F12: 88,
  PrintScreen: 99
}

const names = new Map(Object.entries(evdevCodes).map(([name, code]) => [code, name]))
export function chordLabel(codes: number[]) {
  return codes.map(code => names.get(code)?.replace(/^(Key|Digit)/, '') ?? String(code)).join(' + ')
}
