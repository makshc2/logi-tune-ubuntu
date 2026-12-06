import type { Action, Device } from './control-catalog'
// @ts-expect-error TS5097: node --experimental-strip-types потребує розширення .ts
import { mediaNames } from './control-catalog.ts'
// @ts-expect-error TS5097: node --experimental-strip-types потребує розширення .ts
import { evdevCodes } from './evdev-codes.ts'
// @ts-expect-error TS5097: node --test needs the .ts extension
import { t } from './i18n/index.ts'

interface ActionCard {
  title: string
  short: string
  result: string
  useCase: string
  example: string
  caution: string
}

function card(kind: Action['kind']): ActionCard {
  const field = (name: string) => t('guide.card.' + kind + '.' + name)
  return {
    title: field('title'),
    short: field('short'),
    result: kind === 'media'
      ? t('guide.card.media.result', { names: [165, 164, 163, 113, 114, 115].map(code => mediaNames[code]).join(', ') })
      : field('result'),
    useCase: field('useCase'),
    example: field('example'),
    caution: field('caution')
  }
}

export const actionCards: Record<Action['kind'], ActionCard> = {
  get default() { return card('default') },
  get keys() { return card('keys') },
  get media() { return card('media') },
  get desktop() { return card('desktop') },
  get command() { return card('command') }
}

export interface GuideRecipe {
  title: string
  description: string
  action: Action
  note?: string
}

export const modelNames: Record<Device, string> = { mouse: 'MX Master 3S', keyboard: 'MX Keys S' }
export const modelNotes: Record<Device, string> = {
  get mouse() { return t('guide.note.mouse') },
  get keyboard() { return t('guide.note.keyboard') }
}

function keys(...names: string[]): Action {
  return { kind: 'keys', codes: names.map(name => {
    const code = evdevCodes[name]
    if (code === undefined) throw new Error(t('guide.error.unknownKey', { name }))
    return code
  }) }
}

function desktop(id: string): Action {
  return { kind: 'desktop', id }
}

function command(...argv: string[]): Action {
  return { kind: 'command', argv }
}

const unverified = () => t('guide.unverified')
const desc = (name: string, params?: Record<string, string | number>) => t('guide.desc.' + name, params)
const clickLoss = (name: string) => desc(name) + ' ' + t('guide.middleClick')

function buildMouse(): Record<string, GuideRecipe[]> {
  const note = unverified()
  return {
    '0053': [
      { title: 'Alt+←', description: desc('backPage'), action: keys('AltLeft', 'ArrowLeft'), note },
      { title: 'Ctrl+Shift+Tab', description: desc('prevTab'), action: keys('ControlLeft', 'ShiftLeft', 'Tab'), note },
      { title: 'Ctrl+Z', description: desc('undo'), action: keys('ControlLeft', 'KeyZ'), note },
      { title: 'Super+←', description: desc('snapLeft'), action: keys('MetaLeft', 'ArrowLeft'), note }
    ],
    '0056': [
      { title: 'Alt+→', description: desc('forwardPage'), action: keys('AltLeft', 'ArrowRight'), note },
      { title: 'Ctrl+Tab', description: desc('nextTab'), action: keys('ControlLeft', 'Tab'), note },
      { title: 'Ctrl+Shift+Z', description: desc('redo'), action: keys('ControlLeft', 'ShiftLeft', 'KeyZ'), note },
      { title: 'Super+→', description: desc('snapRight'), action: keys('MetaLeft', 'ArrowRight'), note }
    ],
    '00C3': [
      { title: 'Super', description: desc('superKey'), action: keys('MetaLeft'), note },
      { title: 'Alt+Tab', description: desc('prevWindow'), action: keys('AltLeft', 'Tab'), note },
      { title: 'Shift+Super+S', description: desc('screenshot'), action: keys('ShiftLeft', 'MetaLeft', 'KeyS'), note },
      { title: t('guide.title.files'), description: desc('files'), action: desktop('org.gnome.Nautilus.desktop'), note }
    ],
    '0052': [
      { title: 'Ctrl+W', description: clickLoss('closeTab'), action: keys('ControlLeft', 'KeyW') },
      { title: mediaNames[115], description: clickLoss('volumeUp'), action: { kind: 'media', code: 115 } },
      { title: 'Super+PageUp', description: clickLoss('workspacePrev'), action: keys('MetaLeft', 'PageUp') },
      { title: 'Super+PageDown', description: clickLoss('workspaceNext'), action: keys('MetaLeft', 'PageDown') },
      { title: 'Ctrl+T', description: clickLoss('newTab'), action: keys('ControlLeft', 'KeyT') },
      { title: 'Ctrl+Shift+T', description: clickLoss('reopenTab'), action: keys('ControlLeft', 'ShiftLeft', 'KeyT') },
      { title: 'Alt+Tab', description: clickLoss('prevWindow'), action: keys('AltLeft', 'Tab') },
      { title: mediaNames[164], description: clickLoss('playPause'), action: { kind: 'media', code: 164 } },
      { title: mediaNames[163], description: clickLoss('nextTrack'), action: { kind: 'media', code: 163 } },
      { title: mediaNames[113], description: clickLoss('muteToggle'), action: { kind: 'media', code: 113 } }
    ]
  }
}

function buildKeyboard(): Record<string, GuideRecipe[]> {
  const keyboard: Record<string, GuideRecipe[]> = {}
  const functionCids = ['00C7', '00C8', '00E2', '00E3', '0103', '0108', '011C', '00E4', '00E5', '00E6', '00E7', '00E8']
  functionCids.forEach((cid, index) => {
    const title = 'F' + (index + 1)
    const recipe: GuideRecipe = { title, description: desc('functionKey', { key: title }), action: keys(title) }
    if (cid === '011C') recipe.note = unverified()
    keyboard[cid] = [recipe]
  })
  const mediaControls = { '00E4': 165, '00E5': 164, '00E6': 163, '00E7': 113, '00E8': 114, '00E9': 115 }
  for (const [cid, code] of Object.entries(mediaControls)) {
    const title = mediaNames[code]
    const variants = keyboard[cid] ??= []
    variants.push({ title, description: desc('mediaKey', { title }), action: { kind: 'media', code } })
  }
  keyboard['010A'] = [{ title: 'Shift+Super+S', description: desc('screenshot'), action: keys('ShiftLeft', 'MetaLeft', 'KeyS') }]
  keyboard['006F'] = [{ title: 'Super+L', description: desc('lockScreen'), action: keys('MetaLeft', 'KeyL') }]

  const shortcuts: Record<string, GuideRecipe[]> = {
    '00C7': [{ title: 'Ctrl+Z', description: desc('undo'), action: keys('ControlLeft', 'KeyZ') }],
    '00C8': [{ title: 'Ctrl+Shift+Z', description: desc('redo'), action: keys('ControlLeft', 'ShiftLeft', 'KeyZ') }],
    '00E2': [{ title: 'Ctrl+C', description: desc('copy'), action: keys('ControlLeft', 'KeyC') }],
    '00E3': [{ title: 'Ctrl+V', description: desc('paste'), action: keys('ControlLeft', 'KeyV') }],
    '0103': [{ title: t('guide.title.files'), description: desc('files'), action: desktop('org.gnome.Nautilus.desktop') }],
    '0108': [{ title: 'Super+↑', description: desc('maximize'), action: keys('MetaLeft', 'ArrowUp') }],
    '011C': [{ title: 'Ctrl+Shift+M', description: desc('micMute'),
      action: keys('ControlLeft', 'ShiftLeft', 'KeyM'), note: unverified() }],
    '00E4': [{ title: 'Super+PageUp', description: desc('workspacePrev'), action: keys('MetaLeft', 'PageUp') }],
    '00E5': [{ title: 'Ctrl+T', description: desc('newTab'), action: keys('ControlLeft', 'KeyT') }],
    '00E6': [{ title: 'Super+PageDown', description: desc('workspaceNext'), action: keys('MetaLeft', 'PageDown') }],
    '000A': [{ title: t('guide.title.calculator'), description: desc('calculator'), action: desktop('org.gnome.Calculator.desktop') }],
    '010A': [
      { title: 'PrintScreen', description: desc('printScreen'), action: keys('PrintScreen') },
      { title: 'Alt+PrintScreen', description: desc('windowShot'), action: keys('AltLeft', 'PrintScreen') }
    ],
    '006F': [
      { title: 'Ctrl+Alt+L', description: desc('lockScreen'), action: keys('ControlLeft', 'AltLeft', 'KeyL') },
      { title: t('guide.title.lockCommand'), description: desc('lockCommand'),
        action: command('/usr/bin/loginctl', 'lock-session') }
    ]
  }
  for (const [cid, recipes] of Object.entries(shortcuts)) (keyboard[cid] ??= []).push(...recipes)
  return keyboard
}

export const recipeCatalog: Record<Device, Record<string, GuideRecipe[]>> = {
  get mouse() { return buildMouse() },
  get keyboard() { return buildKeyboard() }
}
