// @ts-expect-error TS5097: node --test needs the .ts extension
import { t } from './i18n/index.ts'

const escapeText = (text: string) => text
  .replace(/&/g, '&amp;')
  .replace(/</g, '&lt;')
  .replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;')

// The scheme SVG files are language-neutral: translatable nodes carry data-i18n markers
// that are replaced with catalog text at read time.
export function localizeScheme(svg: string, translate: (key: string) => string = t): string {
  return svg
    .replace(/data-i18n-aria-label="([^"]+)"/g, (_all, key: string) => `aria-label="${escapeText(translate(key))}"`)
    .replace(
      /<(title|desc|text)([^>]*?) data-i18n="([^"]+)"([^>]*)><\/\1>/g,
      (_all, tag: string, before: string, key: string, after: string) =>
        `<${tag}${before}${after}>${escapeText(translate(key))}</${tag}>`
    )
}
