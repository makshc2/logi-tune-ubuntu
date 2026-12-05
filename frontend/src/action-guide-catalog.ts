import type { Action, Device } from './control-catalog'
// @ts-expect-error TS5097: node --experimental-strip-types потребує розширення .ts
import { mediaNames } from './control-catalog.ts'
// @ts-expect-error TS5097: node --experimental-strip-types потребує розширення .ts
import { evdevCodes } from './evdev-codes.ts'

interface ActionCard {
  title: string
  short: string
  result: string
  useCase: string
  example: string
  caution: string
}

export const actionCards: Record<Action['kind'], ActionCard> = {
  default: {
    title: 'Стандартна дія',
    short: 'Повертає штатну поведінку кнопки.',
    result: 'Кнопка знову виконує свою стандартну дію.',
    useCase: 'Коли власне призначення більше не потрібне.',
    example: 'На миші натискання коліщатка знову виконує середній клік.',
    caution: 'Повернення стандартної дії замінює поточне власне призначення.'
  },
  keys: {
    title: 'Комбінація клавіш',
    short: 'Вводить одну клавішу або комбінацію з кількох клавіш.',
    result: 'Один натиск вводить акорд із 1–4 різних кодів клавіш.',
    useCase: 'Для часто вживаного скорочення в програмі чи на робочому столі.',
    example: 'Ctrl+W закриває поточну вкладку в браузері.',
    caution: 'Результат залежить від активної програми та прив’язок GNOME.'
  },
  media: {
    title: 'Медіаклавіша',
    short: 'Надсилає одну медіаклавішу для керування звуком або відтворенням.',
    result: 'Доступні медіаклавіші — ' + [165, 164, 163, 113, 114, 115].map(code => mediaNames[code]).join(', ') + '.',
    useCase: 'Для керування гучністю або програвачем під час роботи.',
    example: '«Гучніше» збільшує гучність.',
    caution: 'Активна сесія має підтримувати вибрану дію. На результат впливають програма й прив’язки GNOME.'
  },
  desktop: {
    title: 'Файл стільниці',
    short: 'Запускає встановлений застосунок за ID запису стільниці.',
    result: 'Система відкриває застосунок, якому належить указаний ID.',
    useCase: 'Щоб відкривати програму, яку зазвичай вибираєте в меню застосунків.',
    example: 'firefox.desktop запускає Firefox.',
    caution: 'У системі має бути встановлений запис стільниці з таким ID.'
  },
  command: {
    title: 'Команда',
    short: 'Запускає виконуваний файл за абсолютним шляхом з окремими аргументами.',
    result: 'Система запускає вказаний файл і передає йому кожен аргумент окремо.',
    useCase: 'Щоб викликати утиліту з наперед заданими параметрами.',
    example: 'Шлях /usr/bin/notify-send і один аргумент «Готово» показують сповіщення.',
    caution: 'Файл має існувати й мати дозвіл на виконання. Аргументи передаються без розбору оболонкою, тому символ | не створює конвеєр.'
  }
}

export interface GuideRecipe {
  title: string
  description: string
  action: Action
  note?: string
}

export const modelNames: Record<Device, string> = { mouse: 'MX Master 3S', keyboard: 'MX Keys S' }
export const modelNotes: Record<Device, string> = {
  mouse: 'Кнопка 00C4 перемикає вільний та покроковий режими коліщатка. Напрямки обертання коліс не мають кнопкових CID. Результат комбінацій залежить від активної програми й прив’язок GNOME.',
  keyboard: 'Результат комбінацій залежить від активної програми й прив’язок GNOME.'
}

function keys(...names: string[]): Action {
  return { kind: 'keys', codes: names.map(name => {
    const code = evdevCodes[name]
    if (code === undefined) throw new Error('Невідомий код клавіші ' + name)
    return code
  }) }
}

function desktop(id: string): Action {
  return { kind: 'desktop', id }
}

function command(...argv: string[]): Action {
  return { kind: 'command', argv }
}

const unverified = 'не перевірено на пристрої'
const middleClick = 'Коліщатко втратить звичайний середній клік.'
const mouse: Record<string, GuideRecipe[]> = {
  '0053': [
    { title: 'Alt+←', description: 'Повернутися на попередню сторінку в браузері.',
      action: keys('AltLeft', 'ArrowLeft'), note: unverified },
    { title: 'Ctrl+Shift+Tab', description: 'Перейти до попередньої вкладки.',
      action: keys('ControlLeft', 'ShiftLeft', 'Tab'), note: unverified },
    { title: 'Ctrl+Z', description: 'Скасувати останню дію.', action: keys('ControlLeft', 'KeyZ'), note: unverified },
    { title: 'Super+←', description: 'Закріпити вікно в лівій половині екрана.',
      action: keys('MetaLeft', 'ArrowLeft'), note: unverified }
  ],
  '0056': [
    { title: 'Alt+→', description: 'Перейти вперед в історії браузера.',
      action: keys('AltLeft', 'ArrowRight'), note: unverified },
    { title: 'Ctrl+Tab', description: 'Перейти до наступної вкладки.', action: keys('ControlLeft', 'Tab'), note: unverified },
    { title: 'Ctrl+Shift+Z', description: 'Повторити скасовану дію.',
      action: keys('ControlLeft', 'ShiftLeft', 'KeyZ'), note: unverified },
    { title: 'Super+→', description: 'Закріпити вікно в правій половині екрана.',
      action: keys('MetaLeft', 'ArrowRight'), note: unverified }
  ],
  '00C3': [
    { title: 'Super', description: 'Натискання кнопки жестів вводить одиночну клавішу Super для огляду GNOME.',
      action: keys('MetaLeft'), note: unverified },
    { title: 'Alt+Tab', description: 'Перемкнутися на попереднє вікно.', action: keys('AltLeft', 'Tab'), note: unverified },
    { title: 'Shift+Super+S', description: 'Зробити знімок екрана.',
      action: keys('ShiftLeft', 'MetaLeft', 'KeyS'), note: unverified },
    { title: 'Файли', description: 'Відкрити файловий менеджер.', action: desktop('org.gnome.Nautilus.desktop'), note: unverified }
  ],
  '0052': [
    { title: 'Ctrl+W', description: 'Закрити вкладку браузера. ' + middleClick, action: keys('ControlLeft', 'KeyW') },
    { title: mediaNames[115], description: 'Збільшити гучність. ' + middleClick, action: { kind: 'media', code: 115 } },
    { title: 'Super+PageUp', description: 'Перейти до попереднього робочого простору. ' + middleClick, action: keys('MetaLeft', 'PageUp') },
    { title: 'Super+PageDown', description: 'Перейти до наступного робочого простору. ' + middleClick, action: keys('MetaLeft', 'PageDown') },
    { title: 'Ctrl+T', description: 'Відкрити нову вкладку. ' + middleClick, action: keys('ControlLeft', 'KeyT') },
    { title: 'Ctrl+Shift+T', description: 'Відновити закриту вкладку. ' + middleClick, action: keys('ControlLeft', 'ShiftLeft', 'KeyT') },
    { title: 'Alt+Tab', description: 'Перемкнутися на попереднє вікно. ' + middleClick, action: keys('AltLeft', 'Tab') },
    { title: mediaNames[164], description: 'Почати або призупинити відтворення. ' + middleClick, action: { kind: 'media', code: 164 } },
    { title: mediaNames[163], description: 'Перейти до наступного треку. ' + middleClick, action: { kind: 'media', code: 163 } },
    { title: mediaNames[113], description: 'Вимкнути або ввімкнути звук. ' + middleClick, action: { kind: 'media', code: 113 } }
  ]
}

const keyboard: Record<string, GuideRecipe[]> = {}
const functionCids = ['00C7', '00C8', '00E2', '00E3', '0103', '0108', '011C', '00E4', '00E5', '00E6', '00E7', '00E8']
functionCids.forEach((cid, index) => {
  const title = 'F' + (index + 1)
  const recipe: GuideRecipe = { title, description: 'Ввести функціональну клавішу ' + title + '.', action: keys(title) }
  if (cid === '011C') recipe.note = unverified
  keyboard[cid] = [recipe]
})
const mediaControls = { '00E4': 165, '00E5': 164, '00E6': 163, '00E7': 113, '00E8': 114, '00E9': 115 }
for (const [cid, code] of Object.entries(mediaControls)) {
  const title = mediaNames[code]
  const variants = keyboard[cid] ??= []
  variants.push({ title, description: 'Ввести медіаклавішу «' + title + '».', action: { kind: 'media', code } })
}
keyboard['010A'] = [{ title: 'Shift+Super+S', description: 'Зробити знімок екрана.', action: keys('ShiftLeft', 'MetaLeft', 'KeyS') }]
keyboard['006F'] = [{ title: 'Super+L', description: 'Заблокувати екран.', action: keys('MetaLeft', 'KeyL') }]

const shortcuts: Record<string, GuideRecipe[]> = {
  '00C7': [{ title: 'Ctrl+Z', description: 'Скасувати останню дію.', action: keys('ControlLeft', 'KeyZ') }],
  '00C8': [{ title: 'Ctrl+Shift+Z', description: 'Повторити скасовану дію.', action: keys('ControlLeft', 'ShiftLeft', 'KeyZ') }],
  '00E2': [{ title: 'Ctrl+C', description: 'Скопіювати виділене.', action: keys('ControlLeft', 'KeyC') }],
  '00E3': [{ title: 'Ctrl+V', description: 'Вставити з буфера обміну.', action: keys('ControlLeft', 'KeyV') }],
  '0103': [{ title: 'Файли', description: 'Відкрити файловий менеджер.', action: desktop('org.gnome.Nautilus.desktop') }],
  '0108': [{ title: 'Super+↑', description: 'Розгорнути вікно на весь екран.', action: keys('MetaLeft', 'ArrowUp') }],
  '011C': [{ title: 'Ctrl+Shift+M', description: 'Вимкнути мікрофон у відеодзвінку.',
    action: keys('ControlLeft', 'ShiftLeft', 'KeyM'), note: unverified }],
  '00E4': [{ title: 'Super+PageUp', description: 'Перейти до попереднього робочого простору.', action: keys('MetaLeft', 'PageUp') }],
  '00E5': [{ title: 'Ctrl+T', description: 'Відкрити нову вкладку.', action: keys('ControlLeft', 'KeyT') }],
  '00E6': [{ title: 'Super+PageDown', description: 'Перейти до наступного робочого простору.', action: keys('MetaLeft', 'PageDown') }],
  '000A': [{ title: 'Калькулятор', description: 'Відкрити калькулятор.', action: desktop('org.gnome.Calculator.desktop') }],
  '010A': [
    { title: 'PrintScreen', description: 'Відкрити інструмент знімка екрана.', action: keys('PrintScreen') },
    { title: 'Alt+PrintScreen', description: 'Зробити знімок активного вікна.', action: keys('AltLeft', 'PrintScreen') }
  ],
  '006F': [
    { title: 'Ctrl+Alt+L', description: 'Заблокувати екран.', action: keys('ControlLeft', 'AltLeft', 'KeyL') },
    { title: 'Заблокувати екран командою', description: 'Заблокувати сесію через loginctl.',
      action: command('/usr/bin/loginctl', 'lock-session') }
  ]
}
for (const [cid, recipes] of Object.entries(shortcuts)) (keyboard[cid] ??= []).push(...recipes)

export const recipeCatalog: Record<Device, Record<string, GuideRecipe[]>> = { mouse, keyboard }
