import { ref } from 'vue'
// @ts-expect-error TS5097: node --test needs the .ts extension
import uk from './uk.ts'
// @ts-expect-error TS5097: node --test needs the .ts extension
import en from './en.ts'

export type Language = 'uk' | 'en'
export type Preference = 'auto' | Language
export type MessageKey = keyof typeof uk

export const catalogs: Record<Language, Record<string, string>> = { uk, en }

export function detect(tag: string | undefined | null): Language {
  return (tag ?? '').toLowerCase().startsWith('uk') ? 'uk' : 'en'
}

const browserTag = typeof navigator === 'undefined' ? '' : navigator.language

export const language = ref<Language>(detect(browserTag))
export const preference = ref<Preference>('auto')

export function t(key: MessageKey | (string & {}), params?: Record<string, string | number>): string {
  let text = catalogs[language.value][key] ?? catalogs.en[key] ?? key
  for (const [name, value] of Object.entries(params ?? {})) {
    text = text.split(`{${name}}`).join(String(value))
  }
  return text
}

function apply() {
  if (typeof document === 'undefined') return
  document.documentElement.lang = language.value
  document.title = t('app.title')
}

export function setLanguage(lang: Language) {
  language.value = lang
  apply()
}

apply()

export async function loadLanguage() {
  try {
    const { api } = await import('../devices')
    const { data } = await api.get<{ preference: Preference, language: Language }>('language')
    preference.value = data.preference
    setLanguage(data.language)
  } catch {
    // Keep the language derived from navigator.language.
  }
}

export async function savePreference(value: Preference) {
  const before = { language: language.value, preference: preference.value }
  try {
    const { api } = await import('../devices')
    const { data } = await api.put<{ preference: Preference, language: Language }>(
      'language', { preference: value }, { headers: { 'X-Logi-Request': '1' } }
    )
    preference.value = data.preference
    setLanguage(data.language)
  } catch (error) {
    preference.value = before.preference
    setLanguage(before.language)
    throw error
  }
}
