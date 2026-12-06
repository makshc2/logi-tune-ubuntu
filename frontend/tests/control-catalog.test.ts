import { test } from 'node:test'
import assert from 'node:assert/strict'
import { actionCards, modelNames, modelNotes, recipeCatalog } from '../src/action-guide-catalog.ts'
import { chordLabel, evdevCodes } from '../src/evdev-codes.ts'
import {
  actionSummary, buttonCountLabel, confidence, explain, located, side, viewFor
} from '../src/control-catalog.ts'
import { setLanguage } from '../src/i18n/index.ts'

setLanguage('uk')

test('test_mouse_explanations', () => {
  assert.equal(explain('mouse', '0052'),
    'Натискання коліщатка: середній клік (відкриття посилання у новій вкладці, автопрокручування).')
  assert.equal(explain('mouse', '0053'), 'Крок назад у браузері або документі.')
  assert.equal(explain('mouse', '0056'), 'Крок вперед у браузері або документі.')
  assert.equal(explain('mouse', '00C3'),
    'Кнопка жестів під великим пальцем: утримуйте й рухайте мишею для жестів; у цій панелі це звичайна кнопка.')
  assert.equal(explain('mouse', '00C4'), 'Перемикає режим коліщатка: вільний/покроковий.')
  for (const cid of ['0053', '0056', '00C3']) assert.doesNotMatch(explain('mouse', cid), /підтвердж/)
})

test('test_keyboard_explanations', () => {
  const expected: Record<string, string> = {
    '00C7': 'Зменшує яскравість екрана.', '00C8': 'Збільшує яскравість екрана.',
    '00E2': 'Зменшує підсвічування клавіш.', '00E3': 'Збільшує підсвічування клавіш.',
    '0103': 'Запускає диктування голосом.', '0108': 'Відкриває вибір емодзі.',
    '011C': 'Вмикає/вимикає мікрофон.', '00E4': 'Попередня композиція.',
    '00E5': 'Відтворення або пауза.', '00E6': 'Наступна композиція.', '00E7': 'Вимикає звук.',
    '00E8': 'Зменшує гучність.', '00E9': 'Збільшує гучність.', '000A': 'Відкриває калькулятор.',
    '010A': 'Створює знімок екрана.', '00EA': 'Відкриває контекстне меню (як правий клік).',
    '006F': 'Блокує екран.'
  }
  for (const [cid, text] of Object.entries(expected)) {
    assert.equal(explain('keyboard', cid), text, cid)
    assert.equal(viewFor('keyboard', cid), 'top', cid)
    assert.equal(located('keyboard', cid), true, cid)
    assert.equal(side('keyboard', cid), false, cid)
  }
  assert.doesNotMatch(explain('keyboard', '011C'), /підтвердж/)
})

test('test_unknown_and_00d7', () => {
  assert.equal(explain('mouse', '00D7'), 'Службова кнопка 00D7: фізичне розташування не підтверджено.')
  assert.equal(viewFor('mouse', '00D7'), 'none')
  assert.equal(located('mouse', '00D7'), false)
  assert.equal(confidence('mouse', '00D7'), 'low')
  for (const device of ['mouse', 'keyboard'] as const) {
    for (const cid of ['FFFF', '', null, 'toString']) {
      assert.equal(explain(device, cid), 'Фізичне розташування не підтверджено.')
      assert.equal(located(device, cid), false)
      assert.equal(viewFor(device, cid), 'none')
      assert.equal(confidence(device, cid), 'low')
      assert.equal(side(device, cid), false)
    }
  }
  assert.equal(located('keyboard', '0052'), false)
})

test('test_confidence_stays_medium', () => {
  assert.equal(confidence('keyboard', '011C'), 'medium')
  for (const cid of ['0053', '0056', '00C3']) assert.equal(confidence('mouse', cid), 'medium')
  for (const cid of ['0052', '00C4']) assert.equal(confidence('mouse', cid), 'high')
  assert.equal(confidence('keyboard', '00E9'), 'high')
})

test('test_views_and_side', () => {
  assert.equal(viewFor('mouse', '0052'), 'top')
  assert.equal(viewFor('mouse', '00C4'), 'top')
  for (const cid of ['0053', '0056', '00C3']) {
    assert.equal(viewFor('mouse', cid), 'left')
    assert.equal(side('mouse', cid), true)
    assert.equal(located('mouse', cid), true)
  }
  assert.equal(side('mouse', '0052'), false)
  assert.equal(side('mouse', '00D7'), false)
})

test('test_button_count_labels', () => {
  assert.equal(buttonCountLabel(1), '1 кнопка')
  assert.equal(buttonCountLabel(4), '4 кнопки')
  assert.equal(buttonCountLabel(5), '5 кнопок')
  assert.equal(buttonCountLabel(11), '11 кнопок')
  assert.equal(buttonCountLabel(6), '6 кнопок')
  assert.equal(buttonCountLabel(17), '17 кнопок')
  assert.equal(buttonCountLabel(21), '21 кнопка')
  assert.equal(buttonCountLabel(0), '0 кнопок')
})

test('test_action_summary', () => {
  assert.equal(actionSummary({ kind: 'default' }), 'Стандартна дія')
  assert.equal(actionSummary({ kind: 'keys', codes: [29, 46] }), 'ControlLeft + C')
  const media: Record<number, string> = {
    113: 'Вимкнути звук', 114: 'Тихіше', 115: 'Гучніше',
    163: 'Наступний трек', 164: 'Відтворення / пауза', 165: 'Попередній трек'
  }
  for (const [code, name] of Object.entries(media)) assert.equal(actionSummary({ kind: 'media', code: Number(code) }), name)
  assert.equal(actionSummary({ kind: 'desktop', id: 'firefox.desktop' }), 'firefox.desktop')
  assert.equal(actionSummary({ kind: 'command', argv: ['/usr/bin/foo'] }), '/usr/bin/foo')
  assert.equal(actionSummary({ kind: 'command', argv: ['/usr/bin/foo', 'a'] }), '/usr/bin/foo · 1 аргумент')
  assert.equal(actionSummary({ kind: 'command', argv: ['/usr/bin/foo', 'a', 'b'] }), '/usr/bin/foo · 2 аргументи')
  assert.equal(actionSummary({ kind: 'command', argv: ['/x', ...Array(5).fill('a')] }), '/x · 5 аргументів')
  assert.equal(actionSummary({ kind: 'command', argv: ['/x', ...Array(11).fill('a')] }), '/x · 11 аргументів')
})

test('action guide describes each supported kind', () => {
  assert.deepEqual(Object.keys(actionCards).sort(), ['command', 'default', 'desktop', 'keys', 'media'])
  for (const card of Object.values(actionCards)) {
    for (const field of ['short', 'title', 'result', 'useCase', 'example', 'caution'] as const) assert.ok(card[field].trim())
  }
  assert.match(actionCards.command.example, /\/usr\/bin\/notify-send.*аргумент «Готово»/)
  assert.match(actionCards.desktop.example, /firefox\.desktop/)
})

test('guide identifiers, notes and recipe parameters', () => {
  assert.deepEqual(modelNames, { mouse: 'MX Master 3S', keyboard: 'MX Keys S' })
  const unverified = new Set<string>()
  const validCodes = new Set(Object.values(evdevCodes))
  const modelCids: Record<string, string[]> = {
    mouse: ['0052', '0053', '0056', '00C3', '00C4', '00D7'],
    keyboard: ['00C7', '00C8', '00E2', '00E3', '0103', '0108', '011C', '00E4', '00E5', '00E6', '00E7',
      '00E8', '00E9', '000A', '010A', '00EA', '006F']
  }
  for (const [device, groups] of Object.entries(recipeCatalog)) {
    for (const [cid, recipes] of Object.entries(groups)) {
      assert.match(cid, /^[0-9A-F]{4}$/)
      assert.ok(modelCids[device].includes(cid), device + '/' + cid)
      assert.ok(recipes.length)
      const titles = recipes.map(r => r.title)
      assert.equal(new Set(titles).size, titles.length, device + '/' + cid)
      for (const { title, description, action, note } of recipes) {
        assert.ok(title && description)
        if (note) {
          assert.equal(note, 'не перевірено на пристрої')
          unverified.add(device + '/' + cid)
        }
        if (action.kind === 'keys') {
          assert.ok(action.codes.length >= 1 && action.codes.length <= 4)
          assert.equal(new Set(action.codes).size, action.codes.length)
          assert.ok(action.codes.every(code => validCodes.has(code)))
        } else if (action.kind === 'media') {
          assert.ok([113, 114, 115, 163, 164, 165].includes(action.code))
        } else if (action.kind === 'desktop') {
          assert.ok(action.id.trim())
          assert.match(action.id, /\.desktop$/)
        } else if (action.kind === 'command') {
          assert.match(action.argv[0], /^\//)
          assert.ok(action.argv.every(arg => typeof arg === 'string' && arg.length > 0))
        } else {
          assert.fail('Невідомий вид дії ' + action.kind)
        }
      }
    }
  }
  assert.deepEqual(unverified, new Set(['mouse/0053', 'mouse/0056', 'mouse/00C3', 'keyboard/011C']))
})

test('PrintScreen chord label', () => {
  assert.equal(chordLabel([99]), 'PrintScreen')
})

test('MX Master 3S button press recipes', () => {
  const expected = {
    '0053': [{ kind: 'keys', codes: [56, 105] }, { kind: 'keys', codes: [29, 42, 15] },
      { kind: 'keys', codes: [29, 44] }, { kind: 'keys', codes: [125, 105] }],
    '0056': [{ kind: 'keys', codes: [56, 106] }, { kind: 'keys', codes: [29, 15] },
      { kind: 'keys', codes: [29, 42, 44] }, { kind: 'keys', codes: [125, 106] }],
    '00C3': [{ kind: 'keys', codes: [125] }, { kind: 'keys', codes: [56, 15] },
      { kind: 'keys', codes: [42, 125, 31] }, { kind: 'desktop', id: 'org.gnome.Nautilus.desktop' }],
    '0052': [{ kind: 'keys', codes: [29, 17] }, { kind: 'media', code: 115 },
      { kind: 'keys', codes: [125, 104] }, { kind: 'keys', codes: [125, 109] },
      { kind: 'keys', codes: [29, 20] }, { kind: 'keys', codes: [29, 42, 20] }, { kind: 'keys', codes: [56, 15] },
      { kind: 'media', code: 164 }, { kind: 'media', code: 163 }, { kind: 'media', code: 113 }]
  }
  const mouse = recipeCatalog.mouse
  assert.deepEqual(Object.keys(mouse).sort(), Object.keys(expected).sort())
  for (const [cid, actions] of Object.entries(expected)) assert.deepEqual(mouse[cid].map(r => r.action), actions)
  for (const recipe of mouse['0052']) assert.match(recipe.description, /середній клік/)
  assert.match(modelNotes.mouse, /00C4.*режими.*обертання.*не мають кнопкових CID/)
})

test('MX Keys S function keys, media keys and shortcuts', () => {
  const keyboard = recipeCatalog.keyboard
  const cids = ['00C7', '00C8', '00E2', '00E3', '0103', '0108', '011C', '00E4', '00E5', '00E6', '00E7', '00E8']
  const codes = [59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 87, 88]
  for (const [index, cid] of cids.entries()) {
    const recipe = keyboard[cid].find(r => r.title === 'F' + (index + 1))
    assert.deepEqual(recipe?.action, { kind: 'keys', codes: [codes[index]] }, cid)
  }
  const media = { '00E4': 165, '00E5': 164, '00E6': 163, '00E7': 113, '00E8': 114, '00E9': 115 }
  for (const [cid, code] of Object.entries(media)) {
    assert.deepEqual(keyboard[cid].find(r => r.action.kind === 'media')?.action, { kind: 'media', code }, cid)
  }
  assert.deepEqual(keyboard['010A'][0].action, { kind: 'keys', codes: [42, 125, 31] })
  assert.deepEqual(keyboard['006F'][0].action, { kind: 'keys', codes: [125, 38] })
  const has = (cid: string, action: object) =>
    assert.ok(keyboard[cid]?.some(r => JSON.stringify(r.action) === JSON.stringify(action)), cid + ' ' + JSON.stringify(action))
  const shortcuts: [string, number[]][] = [
    ['00C7', [29, 44]], ['00C8', [29, 42, 44]], ['00E2', [29, 46]], ['00E3', [29, 47]], ['0108', [125, 103]],
    ['011C', [29, 42, 50]], ['00E4', [125, 104]], ['00E5', [29, 20]], ['00E6', [125, 109]],
    ['010A', [99]], ['010A', [56, 99]], ['006F', [29, 56, 38]],
    ['010A', [42, 125, 31]], ['006F', [125, 38]]
  ]
  for (const [cid, codes] of shortcuts) has(cid, { kind: 'keys', codes })
  has('0103', { kind: 'desktop', id: 'org.gnome.Nautilus.desktop' })
  has('000A', { kind: 'desktop', id: 'org.gnome.Calculator.desktop' })
  has('006F', { kind: 'command', argv: ['/usr/bin/loginctl', 'lock-session'] })
  assert.deepEqual(keyboard['00E4'].map(r => r.title), ['F8', 'Попередній трек', 'Super+PageUp'])
  const noted = Object.entries(keyboard).filter(([, recipes]) => recipes.some(r => r.note)).map(([cid]) => cid)
  assert.deepEqual(noted, ['011C'])
  assert.ok(keyboard['011C'].every(r => r.note))
})

test('test_key_names', async () => {
  const { keyId, keyName, keyHint } = await import('../src/key-names.ts')
  assert.equal(keyName(keyId(evdevCodes.MetaLeft!)!), 'Super (ліва)')
  assert.equal(keyName('KeyZ'), 'Z')
  assert.equal(keyName('Digit5'), '5')
  assert.ok(keyHint('MetaLeft'))
  for (const id of Object.keys(evdevCodes)) assert.notEqual(keyName(id), '')
})

test('english slice has no Cyrillic', async () => {
  const { keyName, keyHint } = await import('../src/key-names.ts')
  const cyrillic = /[А-Яа-яІіЇїЄєҐґ]/
  setLanguage('en')
  try {
    assert.equal(explain('mouse', '0053'), 'Step back in the browser or a document.')
    for (const card of Object.values(actionCards)) {
      for (const text of Object.values(card)) assert.doesNotMatch(text, cyrillic)
    }
    assert.doesNotMatch(keyName('MetaLeft'), cyrillic)
    assert.doesNotMatch(keyName('Space'), cyrillic)
    assert.equal(keyHint('MetaLeft'), 'The key with the system logo (Windows), to the left of the space bar.')
  } finally {
    setLanguage('uk')
  }
})
