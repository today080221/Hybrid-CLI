// Only use the application-owned profile. Sign-in happens in a separate user-controlled window.
// No cookie access, browser data export, saved password access or debug endpoint.
import { chromium } from 'playwright'
import { existsSync, readFileSync, realpathSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const input = JSON.parse(readFileSync(0, 'utf8'))
const root = fileURLToPath(new URL('../..', import.meta.url))
const allowed = new Set(['verify', 'info', 'search', 'frames'])
const home = join(root, '.codex', 'private', 'accounts', input.profile, 'youtube-chrome')
const base = 'https://www.youtube.com'
let context

function reject(code) { throw new Error(code) }

async function run() {
  if (!allowed.has(input.action) || !/^[a-z][a-z0-9_-]{0,31}$/.test(input.profile)
    || !existsSync(join(home, '.hybrid-browser')) || realpathSync(home) !== resolve(home)) reject('invalid_input')
  context = await chromium.launchPersistentContext(home, {
    timeout: 18000, headless: true, channel: 'chrome', chromiumSandbox: true, acceptDownloads: false,
    permissions: [], viewport: { width: 1280, height: 900 },
    args: ['--mute-audio', '--disable-sync', '--disable-background-mode', '--autoplay-policy=user-gesture-required'],
  })
  const page = await context.newPage()
  page.setDefaultTimeout(15000)
  let url = base + '/'
  if (['info','frames'].includes(input.action)) {
    if (!/^[a-zA-Z0-9_-]{11}$/.test(input.id)) reject('invalid_input')
    url = base + '/watch?v=' + input.id
  }
  if (input.action === 'search') url = base + '/results?search_query=' + encodeURIComponent(input.id)
  const res = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 28000 })
  if (res?.status() === 429) reject('rate_limited')
  if (new URL(page.url()).origin !== base || res?.status() === 403) reject('challenge')
  if (!res?.ok()) reject('unavailable')
  const login = await page.evaluate(() => {
    const status = window.ytcfg?.get?.('LOGGED_IN')
    if (typeof status === 'boolean') return status
    if (document.querySelector('#avatar-btn img')) return true
    if (document.querySelector('a[href*="accounts.google.com/ServiceLogin"]')) return false
    return null
  })
  if (login === null) reject('invalid_response')
  if (!login) reject('login_required')
  if (input.action === 'verify') return { authenticated: true }
  if (input.action === 'search') {
    const anchors = page.locator('ytd-video-renderer a#video-title')
    await anchors.first().waitFor({state:'attached'})
    const items = await anchors.evaluateAll((nodes, limit) => nodes.slice(0, limit).map(n => ({
      title: (n.title || n.textContent).trim().slice(0, 300),
      id: new URL(n.href).searchParams.get('v')
    })), input.limit)
    return { items: items.filter(v => /^[a-zA-Z0-9_-]{11}$/.test(v.id)) }
  }
  const info = await page.evaluate(() => {
    const player = window.ytInitialPlayerResponse
    const item = player?.videoDetails
    return {
      title: item?.title || document.querySelector('meta[property="og:title"]')?.content,
      id: item?.videoId || document.querySelector('meta[itemprop="videoId"]')?.content,
      duration: Number(item?.lengthSeconds || 0), author: item?.author,
      playable: player?.playabilityStatus?.status,
    }
  })
  if (info.playable === 'LOGIN_REQUIRED') reject('challenge')
  if (info.playable && info.playable !== 'OK') reject('forbidden')
  if (info.id !== input.id || !info.title) reject('invalid_response')
  if (input.action === 'info') return info
  if (!Array.isArray(input.times) || !input.times.length || input.times.length>24) reject('invalid_input')
  const dir = resolve(input.output)
  if (!dir.startsWith(join(root, '.runtime', 'cache') + (process.platform === 'win32' ? '\\' : '/'))
      || realpathSync(dir) !== dir) reject('invalid_input')
  const video = page.locator('#movie_player video.html5-main-video').first()
  await video.waitFor({state:'visible'})
  await page.waitForFunction(() => {
    const v = document.querySelector('#movie_player video.html5-main-video')
    return v?.readyState >= 1 && isFinite(v.duration)
  })
  const frames = []
  for (const time of input.times) {
    const point = await video.evaluate(async (v, { t, width, cap }) => {
      v.muted = true
      v.pause()
      const disallowed = () => v.closest('.ad-showing') || v.mediaKeys
      if (disallowed()) return { code: 'unsupported' }
      if (!Number.isFinite(t) || t < 0 || t >= v.duration) return { code:'invalid_input' }
      const delay = ms => new Promise(r => setTimeout(r, ms))
      let actual = null
      const callback = v.requestVideoFrameCallback?.((now, frame) => {
        if (Math.abs(frame.mediaTime - t) < 0.2) actual = frame.mediaTime
      })
      v.currentTime = t
      try {
        for (let i = 0; i < 80; i++) {
          await delay(100)
          if (v.seeking || v.readyState < 2 || !v.videoWidth || Math.abs(v.currentTime - t) >= 0.2) continue
          v.pause()
          if (disallowed()) return { code:'unsupported' }
          if (actual === null && i < 4) continue
          const canvas = document.createElement('canvas')
          const scale = Math.min(1, width/v.videoWidth, cap/v.videoHeight)
          canvas.width = Math.round(v.videoWidth*scale)
          canvas.height = Math.round(v.videoHeight*scale)
          const ctx = canvas.getContext('2d')
          try {
            ctx.drawImage(v, 0, 0, canvas.width, canvas.height)
            return { position:v.currentTime, actual, jpeg:canvas.toDataURL('image/jpeg',0.9).split(',')[1] }
          } catch {
            return { code:'unsupported' }
          }
        }
        return {code:'timeout'}
      } finally {
        if (callback !== undefined) v.cancelVideoFrameCallback(callback)
      }
    }, { t:time, width:input.width, cap:input.cap })
    if (point.code) reject(point.code)
    const file = 'player-' + frames.length + '.jpg'
    if (!point.jpeg || point.jpeg.length>20000000) reject('invalid_response')
    writeFileSync(join(dir,file),Buffer.from(point.jpeg,'base64'),{flag:'wx'})
    frames.push({file,position:point.position,actual:point.actual})
  }
  return { frames }
}

try {
  const result = await run()
  process.stdout.write(JSON.stringify(result))
} catch (e) {
  const safe = ['timeout','invalid_input','invalid_response','unsupported','rate_limited','challenge','forbidden','login_required','unavailable']
  const code = safe.includes(e.message) ? e.message
    : e.name === 'TimeoutError' ? 'timeout'
    : /ProcessSingleton|already in use|profile.*lock/i.test(e.message) ? 'busy'
    : /executable doesn't exist|distribution.*not found/i.test(e.message) ? 'not_installed' : 'unavailable'
  process.stdout.write(JSON.stringify({failure:code}))
} finally {
  await context?.close().catch(() => {})
}
