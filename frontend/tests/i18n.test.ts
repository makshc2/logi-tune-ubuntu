import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { catalogs, detect, setLanguage, t } from '../src/i18n/index.ts'
import { localizeScheme } from '../src/scheme-i18n.ts'
import { CAMERA_HINT_IDS, closeHintState, hintKey, openHintState } from '../src/camera-hints.ts'

const CYRILLIC = /[А-Яа-яІіЇїЄєҐґ]/
const PLACEHOLDER = /\{(\w+)\}/g
const MIGRATED_FILES: string[] = [
  'camera-hints.ts',
  'scheme-i18n.ts',
  'App.vue', 'devices.ts', 'battery.ts', 'calendar.ts', 'CalendarPanel.vue', 'CameraPreview.vue',
  'useButtonAssignments.ts', 'button-draft.ts',
  'action-guide-catalog.ts', 'control-catalog.ts', 'ActionGuide.vue', 'key-names.ts', 'KeyboardMap.vue',
  'ControlScheme.vue', 'ButtonLocator.vue',
  'ButtonsPanel.vue', 'SettingsPanel.vue', 'EqSlider.vue', 'UiSelect.vue'
]

const placeholders = (text: string) => [...text.matchAll(PLACEHOLDER)].map(m => m[1]).sort()

test('uk and en catalogs have equal keys and placeholders', () => {
  const uk = Object.keys(catalogs.uk).sort()
  assert.deepEqual(Object.keys(catalogs.en).sort(), uk)
  for (const key of uk) {
    assert.deepEqual(placeholders(catalogs.en[key]), placeholders(catalogs.uk[key]), key)
  }
})

test('en values contain no Cyrillic except the language name', () => {
  const bad = Object.entries(catalogs.en)
    .filter(([key, value]) => key !== 'language.uk' && CYRILLIC.test(value))
  assert.deepEqual(bad, [])
})

test('t falls back to en, then to the key, and substitutes params', () => {
  catalogs.en['test.onlyEn'] = 'Only {name}'
  try {
    setLanguage('uk')
    assert.equal(t('test.onlyEn', { name: 'x' }), 'Only x')
    assert.equal(t('test.onlyEn'), 'Only {name}')
    assert.equal(t('test.nowhere'), 'test.nowhere')
  } finally {
    delete catalogs.en['test.onlyEn']
  }
})

test('detect maps uk* to uk and everything else to en', () => {
  assert.equal(detect('uk-UA'), 'uk')
  assert.equal(detect('en-US'), 'en')
  assert.equal(detect(''), 'en')
})

test('setLanguage updates document.title and lang', () => {
  const fake = { title: '', documentElement: { lang: '' } }
  Object.assign(globalThis, { document: fake })
  try {
    setLanguage('en')
    assert.equal(fake.title, catalogs.en['app.title'])
    assert.equal(fake.documentElement.lang, 'en')
  } finally {
    delete (globalThis as { document?: unknown }).document
    setLanguage('uk')
  }
})

test('no hardcoded text in migrated files', () => {
  for (const file of MIGRATED_FILES) {
    const source = readFileSync(new URL(`../src/${file}`, import.meta.url), 'utf8')
      .replace(/<!--[\s\S]*?-->/g, '')
      .replace(/\/\*[\s\S]*?\*\//g, '')
      .replace(/(^|[^:])\/\/.*$/gm, '$1')
    assert.doesNotMatch(source, CYRILLIC, file)
  }
})

const SCHEMES = ['mx-master-3s-top.svg', 'mx-master-3s-left.svg', 'mx-keys-s-top.svg']
const scheme = (file: string) => readFileSync(new URL(`../src/assets/schemes/${file}`, import.meta.url), 'utf8')

test('scheme SVG files are language-neutral and every marker has a catalog key', () => {
  for (const file of SCHEMES) {
    const svg = scheme(file)
    assert.doesNotMatch(svg, CYRILLIC, file)
    const keys = [...svg.matchAll(/data-i18n(?:-aria-label)?="([^"]+)"/g)].map(m => m[1])
    assert.ok(keys.length > 0, file)
    for (const key of keys) {
      assert.ok(key in catalogs.uk && key in catalogs.en, `${file}: ${key}`)
    }
  }
})

test('localizeScheme follows the active language', () => {
  const svg = scheme('mx-master-3s-left.svg')
  try {
    setLanguage('en')
    const en = localizeScheme(svg)
    assert.match(en, /data-cid="0056"[^>]*aria-label="Forward \(front side button\)"/)
    assert.doesNotMatch(en, CYRILLIC)
    assert.doesNotMatch(en, /data-i18n/)
    setLanguage('uk')
    assert.match(localizeScheme(svg), /Вперед/)
  } finally {
    setLanguage('uk')
  }
})

test('every camera control has a short hint in both catalogs', () => {
  assert.equal(CAMERA_HINT_IDS.length, 17)
  for (const id of CAMERA_HINT_IDS) {
    const key = hintKey('v4l2_' + id)
    assert.equal(key, `camera.hint.${id}`)
    assert.ok(key! in catalogs.uk && key! in catalogs.en, id)
    assert.doesNotMatch(catalogs.en[key!], CYRILLIC, id)
    assert.ok(catalogs.en[key!].length < 90, id)
  }
  assert.equal(hintKey('dpi'), null)
  assert.equal(hintKey('v4l2_00000000'), null)
})

test('hint state: click after mouseenter/focus keeps the tip open', () => {
  assert.equal(openHintState('', 'a'), 'a')
  assert.equal(openHintState('a', 'a'), 'a')
  assert.equal(openHintState('a', 'b'), 'b')
  assert.equal(closeHintState('a', 'a'), '')
  assert.equal(closeHintState('b', 'a'), 'b')
})
