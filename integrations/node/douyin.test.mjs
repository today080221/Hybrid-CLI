// Offline DOM contracts. No real sign-in, media playback, or network.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { chromium } from 'playwright'
import { douyinUrl, inspectDouyin } from './douyin.mjs'

const input = { action: 'search', id: '花 茶？ #品尝' }
const target = douyinUrl(input)
const video = '1234567890123456789'
const card = (href, body) => '<li><a href="' + href + '">▶</a>' + body + '</li>'
const first = card('/video/' + video + '?transient=unused',
  '<div><span>01:34</span><span>10.8万</span></div><div>看一杯茶的<em>颜色</em> #品尝</div>' +
  '<div><span>@</span><span>店主茶茶</span><span>·昨天</span></div>')
const list = items => '<ul data-e2e="scroll-list">' + items + '</ul>'

test('Query stays in a single path segment', () => {
  assert.equal(target, 'https://www.douyin.com/search/' + encodeURIComponent(input.id) + '?type=video')
  assert.equal(new URL(douyinUrl({ ...input, id: 'a/b?foo=1#test' })).search, '?type=video')
  for (const id of ['.', '..', '', '\n', '       ', 1]) {
    assert.throws(() => douyinUrl({ ...input, id }), /invalid_input/)
  }
})

test('Dedicated Douyin search', { skip: process.env.HYBRID_TEST_BROWSER !== '1' }, async t => {
  const browser = await chromium.launch({
    channel: process.env.HYBRID_TEST_CHROME || undefined, headless: true,
    args: ['--mute-audio', '--autoplay-policy=user-gesture-required'],
  })
  t.after(() => browser.close())

  async function render(html, opts = {}, status = 200, onEvent) {
    const options = { ...input, ...opts }
    const events = [], requests = []
    const context = await browser.newContext({ serviceWorkers: 'block' })
    try {
      await context.route('**/*', route => {
        const url = route.request().url()
        requests.push(url)
        if (url !== douyinUrl(options)) return route.abort()
        return route.fulfill({ status, contentType: 'text/html; charset=utf-8', body: html })
      })
      const page = await context.newPage()
      const result = await inspectDouyin(page, options, event => {
        events.push(event)
        if (event.state === 'waiting_for_user') onEvent?.(page)
      })
      assert.deepEqual(requests, [douyinUrl(options)])
      return { result, events }
    } finally { await context.close() }
  }

  await t.test('visible video cards only, exact string IDs and no tracking links', async () => {
    const body = list(first + first + card('https://other.example/video/99', 'foreign') +
      card('/video/55?modal_id=42', 'conflict') + card('/note/55', 'image') +
      card('?modal_id=9876543210123456789', '<a href="/user/abc">@测试号</a><h3>另一杯</h3><p>01:00:01</p>') +
      '<li hidden><a href="/video/10">hidden</a></li>')
    const { result } = await render('<header>登录</header>' + body + '<aside><a href="/video/11">other</a></aside>')
    assert.equal(result.authenticated, false)
    assert.deepEqual(result.items, [
      { id: video, author: '店主茶茶', time: '01:34', title: '看一杯茶的颜色 #品尝' },
      { id: '9876543210123456789', author: '测试号', time: '01:00:01', title: '另一杯' },
    ])
  })
  await t.test('waits for a populated card and reads inline labels', async () => {
    const inline = card('/video/12', '<span>12:34</span><span>123</span><span>茶的故事</span><span>@茶馆</span>')
    const { result } = await render(list(card('/video/12', '<span>loading</span>')) +
      '<script>setTimeout(() => document.querySelector("ul").innerHTML = ' + JSON.stringify(inline) + ', 250)</script>')
    assert.deepEqual(result.items, [{ id: '12', author: '茶馆', time: '12:34', title: '茶的故事' }])
  })
  await t.test('gates take priority over visible results and never look empty', async () => {
    await assert.rejects(render('<title>验证码中间页</title>' + list(first)), /challenge/)
    await assert.rejects(render('<div data-e2e="login-modal">登录</div>' + list(first)), /login_required/)
    await assert.rejects(render('请先登录'), /login_required/)
    const { result } = await render('暂无相关搜索结果')
    assert.equal(result.empty, true)
    assert.deepEqual(result.items, [])
  })
  await t.test('visible guide resumes exactly once on the same page after a simulated user action', async () => {
    const { result, events } = await render('<title>安全验证</title>', { guided: true }, 200,
      page => page.setContent(list(first)))
    assert.equal(result.items[0].id, video)
    assert.deepEqual(events, [
      { state: 'waiting_for_user', phase: 'search', reason: 'challenge' },
      { state: 'resumed' },
    ])
  })
  await t.test('wrong query, hard denial and rate limits stop', async () => {
    await assert.rejects(render('<script>history.replaceState(null,"","/search/other")</script>' + list(first)), /redirected/)
    await assert.rejects(render(list(first), {}, 401), /login_required/)
    await assert.rejects(render(list(first), {}, 412), /challenge/)
    await assert.rejects(render(list(first), { guided: true }, 403), /forbidden/)
    await assert.rejects(render(list(first), { guided: true }, 429), /rate_limited/)
  })
  await t.test('closing a guided page cancels the search', async () => {
    await assert.rejects(render('请先登录', { guided: true }, 200, page => page.close()), /cancelled|closed/)
  })
  await t.test('verify requires visible account evidence and no login button', async () => {
    const avatar = '<header><a href="/user/self"><img alt="Avatar" width="36" height="36"></a></header>'
    const opts = { action: 'verify' }
    assert.equal((await render(avatar, opts)).result.authenticated, true)
    await assert.rejects(render(avatar + '<button>登录</button>', opts), /login_required/)
  })
})
