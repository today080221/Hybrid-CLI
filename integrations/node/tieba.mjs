// Dedicated read-only adapter. Upstream's CLI has a different retry policy.
import { Tieba, emojiTable } from './node_modules/dsh-plugin-tieba/lib/core.mjs'
import { fileURLToPath } from 'node:url'
import { readFileSync } from 'node:fs'

const input = JSON.parse(readFileSync(0, 'utf8'))
if (!/^[1-9][0-9]{0,18}$/.test(input.id)) throw new Error('Invalid thread')
emojiTable(fileURLToPath(new URL('./node_modules/dsh-plugin-tieba/lib/', import.meta.url)))
const tb = new Tieba({
  retries: 1,
  egress: [input.proxy || 'direct'],
  sampleMode: input.full ? 'all' : 'fixed',
  sampleFixed: input.limit,
  maxTextChars: input.full ? 0 : 3000,
  imageQuality: input.images ? 'both' : 'thumb',
})
try {
  const result = await tb.read(input.id, {refresh: input.refresh, maxPages: input.full ? 100 : 30})
  process.stdout.write(JSON.stringify(result))
} catch (err) {
  console.error(/被拦截|验证码|captcha/i.test(String(err)) ? 'captcha' : 'unavailable')
  process.exitCode = 1
} finally {
  await tb.close()
}
