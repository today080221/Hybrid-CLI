// Read rendered Douyin search results. Never inspect browser storage or solve a challenge.
const origin = 'https://www.douyin.com'
const fail = code => { throw new Error(code) }

export function douyinUrl({ action, id }) {
  if (action === 'verify') return origin + '/'
  if (action !== 'search' || typeof id !== 'string' || !id.trim() || id.length > 200 ||
      /^(?:\.|\.\.)$|[\x00-\x1f]/.test(id)) fail('invalid_input')
  return origin + '/search/' + encodeURIComponent(id) + '?type=video'
}

// Runs inside the page. Return only fields that belong to visible video cards.
function snapshot({ action, id }) {
  if (location.origin !== 'https://www.douyin.com') return { error: 'foreign_origin' }
  const visible = e => !!e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden'
  const find = (el, q) => [...el.querySelectorAll(q)].find(visible)
  const text = el => el?.innerText?.trim() || ''
  const body = text(document.body)
  if (/验证码|安全验证|安全校验|verify_check|captcha/i.test(document.title) ||
      /\/(?:captcha|verify|challenge)(?:\/|$)/.test(location.pathname) ||
      find(document, '#captcha_container,#captcha,[id^="captcha-verify"],iframe[src*="captcha"],[class*="captcha_verify"]') ||
      /请完成下列验证|请完成安全验证|请拖动滑块|拖动滑块完成拼图/.test(body))
    return { gate: 'challenge' }
  if (/访问过于频繁|请求过于频繁|操作太频繁/.test(body)) return { error: 'rate_limited' }
  if (/\/(?:login|signin)(?:\/|$)/.test(location.pathname) ||
      find(document, '[data-e2e="login-modal"],[data-e2e="login-dialog"],#login-pannel,[role="dialog"] input[type="tel"]'))
    return { gate: 'login_required' }

  const login = find(document, '[data-e2e="login-button"],[data-e2e="login-btn"]') ||
    /(?:^|\n)(?:登录|登录抖音|立即登录|扫码登录)(?:$|\n)/.test(body)
  const authenticated = !login && !!find(document,
    '[data-e2e="user-avatar"] img,[data-e2e="user-info"] img,[data-e2e="user-tab"] img,' +
    'header a[href^="/user/"] img,a[href="/user/self"] img,[data-e2e="logout"]')
  if (action === 'verify') {
    if (authenticated) return { authenticated }
    if (login || /登录后|请先登录/.test(body)) return { gate: 'login_required' }
    return {}
  }

  const path = location.pathname.replace(/^\/jingxuan(?=\/search\/)/, '').replace(/\/$/, '')
  try {
    if (decodeURIComponent(path) !== '/search/' + id) return { error: 'redirected' }
  } catch { return { error: 'redirected' } }
  const cards = document.querySelectorAll(
    '[data-e2e="scroll-list"] li,[data-e2e="search-result-card"],[data-e2e="search-video-card"],' +
    '#search-result-container li,[data-e2e="search-result"] li')
  const items = []
  const seen = new Set()
  for (const card of cards) {
    if (items.length === 50) break
    if (!visible(card)) continue
    let videoId
    for (const link of card.querySelectorAll('a[href]')) {
      if (!visible(link)) continue
      let url
      try { url = new URL(link.getAttribute('href'), location.href) } catch { continue }
      if (url.origin !== location.origin || url.username || url.password) continue
      const direct = url.pathname.match(/^\/(?:share\/)?video\/([1-9][0-9]{0,19})\/?$/)?.[1]
      const modal = url.searchParams.getAll('modal_id')
      if (modal.length > 1 || (direct && modal.length && direct !== modal[0])) continue
      videoId = direct || (url.pathname === location.pathname ? modal[0] : '')
      if (/^[1-9][0-9]{0,19}$/.test(videoId)) break
      videoId = null
    }
    if (!videoId || seen.has(videoId)) continue
    const parts = text(card).split(/\n+/).map(v => v.trim()).filter(Boolean)
    const leaves = [...card.querySelectorAll('*')].filter(el => !el.childElementCount && visible(el))
      .map(text).filter(Boolean)
    const time = [...leaves, ...parts].find(s => /^(?:\d{1,2}:)?\d{1,3}:[0-5]\d$/.test(s))
    const authorIndex = leaves.indexOf('@')
    const author = (text(find(card, '[data-e2e="video-author"],a[href*="/user/"]')) ||
      (authorIndex >= 0 && leaves[authorIndex + 1]) || leaves.find(v => /^@./.test(v)) ||
      parts.find(v => /^@./.test(v)) || '').replace(/^@\s*/, '').split(/\s*·\s*(?=\d|刚刚|昨天|前天)/)[0].trim()
    const description = values => values.filter(v =>
      v !== author && !v.startsWith('@') && !(time && v.includes(time)) &&
      !(author && v.includes('@' + author)) && !/^[▶►·]+$/.test(v) &&
      !/^(?:\d+(\.\d+)?[万亿]?|\d+[年月日天分小时秒周]+前|昨天|刚刚|视频|广告)$/.test(v))
      .sort((a, b) => b.length - a.length)[0]
    const title = text(find(card, '[data-e2e="video-desc"],[data-e2e="video-title"],[data-e2e="search-card-desc"],h2,h3')) ||
      description(parts) || description(leaves) || ''
    seen.add(videoId)
    items.push({ id: videoId, title: title.slice(0, 400), author: author.slice(0, 100), time })
  }
  if (items.length) return { items, authenticated }
  if (/登录后查看|请先登录|登录后搜索|扫码登录|登录后即可/.test(body)) return { gate: 'login_required' }
  if (/暂无相关搜索结果|没有找到相关结果|搜索结果为空|暂无结果|未找到相关视频/.test(body))
    return { items: [], authenticated, empty: true }
  return {}
}

export async function inspectDouyin(page, input, notify) {
  const { action, id } = input
  const guided = input.guided === true || input.interactive === true
  const url = douyinUrl(input)
  await page.route('**/*', route => route.request().resourceType() === 'media' ? route.abort() : route.fallback())
  let status
  page.on('response', response => {
    if (response.request().isNavigationRequest() && response.frame() === page.mainFrame()) {
      status = response.status()
    }
  })
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 })
  let waiting = false
  let candidate
  let deadline = Date.now() + 15000
  while (Date.now() < deadline) {
    if (page.isClosed()) fail('cancelled')
    if (status === 429) fail('rate_limited')
    if (status === 403) fail('forbidden')
    if (status >= 400 && ![401, 412].includes(status)) fail('unavailable')
    let state
    try { state = await page.evaluate(snapshot, { action, id }) }
    catch (error) {
      if (page.isClosed()) fail('cancelled')
      if (!/context was destroyed|because of a navigation/.test(error.message)) throw error
      await page.waitForTimeout(350)
      continue
    }
    if (state.error) fail(state.error)
    if (status === 401 || status === 412) {
      state = { gate: status === 401 ? 'login_required' : 'challenge' }
    }
    // Do not commit a placeholder card, a guest avatar during startup or a transient empty state.
    if (state.items || state.authenticated) {
      const current = JSON.stringify(state)
      if (current === candidate && (!state.items?.length ||
          state.items.some(item => item.title && item.time && item.author))) {
        if (waiting) notify({ state: 'resumed' })
        return state
      }
      candidate = current
    } else {
      candidate = undefined
    }
    if (state.gate) {
      if (!guided) fail(state.gate)
      if (!waiting) {
        waiting = true
        deadline = Date.now() + (action === 'verify' ? 80000 : 300000)
        notify({ state: 'waiting_for_user', phase: 'search', reason: state.gate })
      }
    }
    await page.waitForTimeout(500)
  }
  fail(waiting ? 'timeout' : 'invalid_response')
}
