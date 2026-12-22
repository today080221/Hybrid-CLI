// Read only rendered pages in a Hybrid-owned, per-site profile. No profile discovery.
import { chromium } from 'playwright'
import { inspectAnswer } from './zhihu.mjs'
import { douyinUrl, inspectDouyin } from './douyin.mjs'
import { existsSync, readFileSync, realpathSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const input = JSON.parse(readFileSync(0, 'utf8'))
const { profile, site, action, id, limit, target } = input
const root = fileURLToPath(new URL('../..', import.meta.url))
const hosts = { douyin: 'www.douyin.com', zhihu: 'www.zhihu.com', tieba: 'tieba.baidu.com', quora: 'www.quora.com' }
const origins = Object.fromEntries(Object.entries(hosts).map(([k, v]) => [k, 'https://' + v]))
const home = join(root, '.codex', 'private', 'accounts', profile, site + '-chrome')
const positive = {
  zhihu:
    '.AppHeader-profileEntry,.AppHeader-userInfo button.AppHeader-profileEntry,.AppHeader-userInfo [aria-label="个人中心"],.AppHeader-userInfo .Avatar,.AppHeader-userInfo .Messages,.AppHeader-profile',
  tieba:
    '#com_userbar .u_username,.u_username_title,.u_username a,.user_bar .user_name,.u_logout,a[href*="passport.baidu.com/?logout"],.userinfo_username,.user-info .user-name',
  quora:
    '[aria-label="Profile"],[aria-label="Your profile"],[aria-label="Your Profile"],[aria-label="个人资料"],[aria-label="个人主页"],a[href="/notifications"],a[href="/following"]',
}
const negative = {
  zhihu: '.AppHeader-login,.SignFlow,.SignContainer-content,.SignFlowHomepage',
  tieba: '.u_login,.u_login_link,a[onclick*="showLogin"],#com_userbar a[href*="login"]',
  quora: 'input[type=password],input[autocomplete=username],input[name=email]',
}
let browser
function fail(code) {
  throw new Error(code)
}

function urlFor() {
  if (!Object.hasOwn(hosts, site) || !/^[a-z][a-z0-9_-]{0,31}$/.test(profile)) fail('invalid_input')
  if (site === 'douyin') return douyinUrl(input)
  const origin = origins[site]
  if (action === 'verify') return origin + '/'
  if (!Number.isInteger(limit) || limit < 1 || limit > 50) fail('invalid_input')
  if (action === 'search') {
    if (typeof id !== 'string' || !id.trim() || id.length > 200) fail('invalid_input')
    if (site === 'quora') return origin + '/search?q=' + encodeURIComponent(id)
    if (site === 'tieba') return origin + '/f/search/res?ie=utf-8&qw=' + encodeURIComponent(id)
    return origin + '/search?type=content&q=' + encodeURIComponent(id)
  }
  if (!['read', 'comments', 'answer', 'diagnose'].includes(action)) fail('invalid_input')
  const u = new URL(target)
  if (u.origin !== origin || u.username || u.password || u.search || u.hash) fail('invalid_input')
  const ok = {
    zhihu: /^\/question\/\d+(?:\/answer\/\d+)?$/,
    tieba: /^\/p\/\d+$/,
    quora: /^\/[\p{Letter}\p{Number}_.-]+(?:\/answer\/[\p{Letter}\p{Number}_.-]+)?$/u,
  }
  if (!ok[site].test(decodeURIComponent(u.pathname))) fail('invalid_input')
  return u.href
}

async function loggedIn(page) {
  const u = new URL(page.url())
  if (
    /captcha|unhuman|challenge|wappass\.baidu\.com\/static/.test(u.pathname) ||
    /安全验证|百度安全验证|Just a moment|Attention Required|请进行验证/i.test(await page.title())
  )
    fail('challenge')
  if (u.origin !== origins[site] || /\/(login|signin)(\/|$)/.test(u.pathname)) fail('login_required')
  if (site === 'tieba' && (await page.locator('.user-or-login img.user-avatar').first().isVisible())) {
    await page.locator('.user-or-login').first().hover({ timeout: 3500 })
    const menu = page.getByText('退出登录', { exact: true }).first()
    if (
      await menu.waitFor({ state: 'visible', timeout: 2000 }).then(
        () => true,
        () => false,
      )
    )
      return true
  }
  const check = await page.evaluate(
    ({ yes, no }) => {
      const visible = (e) => !!e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden'
      return {
        yes: [...document.querySelectorAll(yes)].some(visible),
        no: [...document.querySelectorAll(no)].some(visible),
        gated: !!document.querySelector(
          'iframe[src*="challenges.cloudflare.com"],.geetest_panel_show,#captcha',
        ),
      }
    },
    { yes: positive[site], no: negative[site] },
  )
  if (check.gated) fail('challenge')
  if (check.yes && !check.no) return true
  if (check.no) fail('login_required')
  fail('invalid_response')
}

async function run() {
  const url = urlFor()
  const search = site === 'douyin' && action === 'search'
  const guest = search && input.guest === true && !input.guided
  if (!guest && (
    !existsSync(join(home, '.hybrid-browser')) ||
    realpathSync(home) !== resolve(home) ||
    (action !== 'verify' && !(search && input.guided === true) && !existsSync(join(home, '.hybrid-authorized')))
  ))
    fail('login_required')
  const single = site === 'zhihu' && ['read','comments','answer','diagnose'].includes(action) &&
    /^\/question\/\d+\/answer\/\d+$/.test(new URL(url).pathname)
  if (!single && !search && (input.guided || ['answer', 'diagnose'].includes(action) ||
      (action === 'comments' && site === 'zhihu'))) fail('invalid_input')
  const visible = (action === 'verify' && input.interactive === true) || ((single || search) && input.guided === true)
  // Playwright creates and deletes a temporary guest profile under Hybrid's TMPDIR.
  browser = await chromium.launchPersistentContext(guest ? '' : home, {
    headless: !visible,
    channel: 'chrome',
    timeout: 20000,
    chromiumSandbox: true,
    acceptDownloads: false,
    permissions: [],
    viewport: { width: 1440, height: 960 },
    args: [
      '--mute-audio',
      '--disable-sync',
      '--disable-background-mode',
      '--autoplay-policy=user-gesture-required',
    ],
  })
  const page = browser.pages()[0] ?? (await browser.newPage())
  page.setDefaultTimeout(10000)
  const notify = event => process.stdout.write(JSON.stringify(event) + '\n')
  if (site === 'douyin') return inspectDouyin(page, input, input.guided ? notify : () => {})
  if (single) return inspectAnswer(page, input, loggedIn, notify)
  const response = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 })
  if (response?.status() === 429) fail('rate_limited')
  if (visible) {
    // Let the user interact with the site's own verification page. Never submit a response.
    const checkPage = await page.title()
    const prompt = /Just a moment|Attention Required|验证|请稍候|checking your browser/i.test(checkPage)
    if (prompt || response?.ok()) {
      await page
        .locator(positive[site])
        .first()
        .waitFor({ state: 'visible', timeout: prompt ? 65000 : 10000 })
        .catch(() => {})
      await page.waitForTimeout(1200)
      return { authenticated: await loggedIn(page) }
    }
  }
  if (response?.status() === 403)
    fail(
      /Just a moment|Attention Required|验证|请稍候|checking your browser/i.test(await page.title())
        ? 'challenge'
        : 'forbidden',
    )
  if (!response?.ok()) fail('unavailable')
  await page.waitForTimeout(2000)
  if (action === 'verify') return { authenticated: await loggedIn(page) }
  if (new URL(page.url()).origin !== origins[site]) fail('login_required')
  if (/安全验证|Just a moment|Attention Required|请进行验证/i.test(await page.title())) fail('challenge')
  if (/\/(signin|login)(\/|$)/.test(new URL(page.url()).pathname)) fail('login_required')
  if (
    action !== 'search' &&
    decodeURIComponent(new URL(page.url()).pathname).replace(/\/$/, '') !==
      decodeURIComponent(new URL(target).pathname).replace(/\/$/, '')
  )
    fail('invalid_response')
  const result = await page.evaluate(({ site, action, limit, target, images: includeImages }) => {
    const pick = (e, selector) => e.querySelector(selector)?.innerText?.trim()?.slice(0, 6000) || ''
    const choose = (q) => [...document.querySelectorAll(q)].filter((e) => e.getClientRects().length)
    const items = []
    const title = pick(document, '.pc-pb-title,.pb-title,h1') || document.title
    if (action === 'search') {
      const seen = new Set()
      const q = { zhihu: 'main a[href*="/question/"]', tieba: 'a[href*="/p/"]', quora: 'a[href]' }[site]
      for (const e of choose(q)) {
        const x = new URL(e.href, location.href)
        if (x.origin !== location.origin) continue
        let path = x.pathname
        if (site === 'tieba' && !/^\/p\/\d+$/.test(path)) continue
        if (site === 'zhihu' && !/^\/question\/\d+(\/answer\/\d+)?$/.test(path)) continue
        if (site === 'quora') {
          path = path.split('/answer/')[0]
          if (!/^\/[^/]*-[^/]+$/.test(path)) continue
        }
        const value = e.innerText?.trim() || e.getAttribute('title')
        if (!value || seen.has(path)) continue
        items.push({ title: value.slice(0, 300), url: x.origin + path })
        seen.add(path)
        if (items.length >= limit) break
      }
    } else if (site === 'zhihu' && action === 'read') {
      const answer = new URL(target).pathname.split('/answer/')[1]
      for (const e of choose('.AnswerItem')) {
        const link =
          e.querySelector('meta[itemprop=url]')?.content || e.querySelector('a[href*="/answer/"]')?.href
        const pathname = link ? new URL(link, location.href).pathname : ''
        if (answer && !pathname.endsWith('/answer/' + answer)) continue
        const content = pick(e, '.RichContent-inner,.RichText')
        if (content)
          items.push({
            content,
            author: pick(e, '.AuthorInfo-name'),
            url: pathname ? location.origin + pathname : null,
          })
        if (items.length >= limit) break
      }
    } else if (site === 'tieba') {
      const rows = choose('.l_post')
      if (!rows.length) {
        const first = choose('.pb-content-wrap')[0]
        if (first && action === 'read') rows.push(first)
        rows.push(...choose('.pb-comment-item'))
      }
      for (const e of rows) {
        const content =
          pick(e, '.d_post_content,.pb-rich-text,.pb-text-wrapper,.comment-content') ||
          (e.matches('.pb-content-wrap') ? e.innerText.trim().slice(0, 6000) : '')
        if (!content) continue
        const floor = pick(e, '.post-tail-wrap,.pc-pb-comments-desc,.comment-desc-left')?.match(/(\d+)楼/)
        const images = includeImages
          ? [...e.querySelectorAll('.d_post_content img,.pb-rich-text img,.richtext-item img')]
              .map((i) => i.src)
              .filter((x) => /^https:\/\/[a-z0-9.-]+\.bdimg\.com\//.test(x))
              .map((x) => x.split('?')[0])
              .slice(0, 15)
          : []
        const replies = [...e.querySelectorAll('.lzl_single_post')]
          .map((r) => ({ author: pick(r, '.j_user_card'), content: pick(r, '.lzl_content_main') }))
          .filter((r) => r.content)
        items.push({
          floor: floor ? Number(floor[1]) : e.matches('.pb-content-wrap') ? 1 : null,
          content,
          author: pick(e, '.p_author_name,.user-name,.username,.nickname'),
          replies,
          images,
        })
        if (items.length >= limit) break
      }
    } else {
      for (const e of choose(
        '.q-box .puppeteer_test_answer_content,.q-box [class*="answer_text"],[data-testid="answer_content"]',
      )) {
        const content = e.innerText?.trim().slice(0, 6000)
        const box = e.closest(
          '.q-box.dom_annotate_multifeed_bundle_Answers,[class*="AnswerCard"],[class*="AnswerWrapper"]',
        )
        const link = box?.querySelector('a[href*="/answer/"]')?.href
        if (target.includes('/answer/') && (!link || new URL(link).pathname !== new URL(target).pathname))
          continue
        if (content) items.push({ content, author: box ? pick(box, 'a[href*="/profile/"]') : null })
        if (items.length >= limit) break
      }
    }
    return { title: title.slice(0, 300), items }
  }, input)
  if (!result.items.length) fail('invalid_response')
  return result
}

try {
  process.stdout.write(JSON.stringify(await run()))
} catch (e) {
  const known = [
    'login_required',
    'challenge',
    'forbidden',
    'not_installed',
    'invalid_input',
    'unavailable',
    'rate_limited',
    'unsupported',
    'invalid_response',
    'foreign_origin',
    'redirected',
    'cancelled',
    'timeout',
  ]
  const failure = known.includes(e.message)
    ? e.message
    : e.name === 'TimeoutError'
      ? 'timeout'
      : /Target page, context or browser has been closed/.test(e.message)
        ? 'cancelled'
        : /ProcessSingleton|already in use|profile.*lock/i.test(e.message)
          ? 'busy'
          : 'unavailable'
  process.stdout.write(JSON.stringify({ failure }))
} finally {
  await browser?.close().catch(() => {})
}
