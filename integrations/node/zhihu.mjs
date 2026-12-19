// Inspect rendered, visible content only. Authentication and challenges stay with the user.
const origin = 'https://www.zhihu.com'
const gate = /安全验证|人机验证|请完成验证|请进行验证|拖动滑块|Just a moment|Attention Required|checking your browser/i
const login = /^\/(?:signin|login)(?:\/|$)/
const challenge = /\/(?:captcha|unhuman|challenge)(?:\/|$)/
const commentRow = '.CommentItemV2,.CommentItem,[data-comment-id],[class*="CommentItem-root"]'
const visible = async (loc) => loc.filter({ visible: true }).first().isVisible().catch(() => false)

export function classifyPage(url, target, status, state) {
  const u = new URL(url)
  if (status === 429) return 'rate_limited'
  if (u.origin !== origin) return 'foreign_origin'
  if (challenge.test(u.pathname) || state.gated) return 'challenge'
  if (login.test(u.pathname) || state.login) return 'login_required'
  if (status === 403 || state.denied) return 'forbidden'
  if (status === 401) return 'login_required'
  if (status === 404 || status === 410) return 'not_found'
  if (!status || status < 200 || status >= 300) return 'unavailable'
  if (u.pathname.replace(/\/$/, '') !== new URL(target).pathname) return 'redirected'
  return 'ready'
}

async function signals(page) {
  if (new URL(page.url()).origin !== origin) return {}
  const title = await page.title()
  const gated = gate.test(title) || await visible(page.locator(
    '#captcha,.geetest_panel_show,iframe[src*="captcha"],.Captcha,.VerifyModal,.yidun_popup'
  )) || await visible(page.getByText(/^(?:请完成安全验证|请完成验证|拖动滑块.*|安全验证|点击进行验证|去验证|开始验证)$/))
  const login = await visible(page.locator(
    '.Modal .SignFlow,.SignFlowHomepage,.SignContainer-content,.SignFlow,.LoginModal'
  ))
  const denied = await visible(page.getByText(/^(?:您当前请求存在异常|你当前的请求存在异常|访问被拒绝|禁止访问|请求存在异常)/))
  return { gated, login, denied }
}

async function refusalDetails(page) {
  // Match coarse notices only. No HTML, identity markers, IDs, or support codes leave the tab.
  return page.evaluate(() => {
    const notice = document.body?.innerText?.slice(0, 600) || ''
    if (/异常|限制本次访问|暂时限制|访问受限/.test(notice)) return 'access_restricted'
    if (/无权|权限不足|不可见/.test(notice)) return 'permission_notice'
    if (/已删除|已被删除|不存在/.test(notice)) return 'unavailable_notice'
    return notice.trim() ? 'other_notice' : 'no_visible_notice'
  }).catch(() => 'unknown')
}

// Pin every action to this precise answer. Large IDs must never be converted to JS numbers.
function targetAnswer(page, target) {
  const path = new URL(target).pathname
  const id = path.split('/answer/')[1]
  const marker = page.locator(
    'meta[itemprop="url"][content$="' + path + '"],meta[itemprop="url"][content="/answer/' + id + '"],' +
    '.ContentItem-time a[href$="' + path + '"]'
  )
  return page.locator('.AnswerItem').filter({ has: marker, visible: true }).first()
}

async function answerText(answer, full) {
  const more = answer.locator('button')
    .filter({ hasText: /^\s*(?:阅读全文|展开阅读全文|显示全部)\s*$/ }).filter({ visible: true }).first()
  if (full && await more.isVisible()) {
    await more.click({ timeout: 3500 }).catch(() => {})
    await more.waitFor({ state: 'hidden', timeout: 1800 }).catch(() => {})
  }
  const body = answer.locator('.RichContent-inner,.RichText').filter({ visible: true }).first()
  const content = await body.isVisible() ? (await body.innerText()).trim() : ''
  const collapsed = await more.isVisible() || await visible(answer.locator('.RichContent.is-collapsed'))
  const author = answer.locator('.AuthorInfo-name').filter({ visible: true }).first()
  return {
    content: content.slice(0, 60000),
    author: await author.isVisible() ? (await author.innerText()).trim().slice(0, 200) : '',
    truncated: collapsed || content.length > 60000,
  }
}

function commentButton(answer) {
  return answer.locator('button').filter({ hasText: /^\s*(?:[\d.,万千+]+\s*条?评论|添加评论|评论|收起评论)\s*$/ })
    .filter({ visible: true }).first()
}

async function visibleComments(page, answer, limit, d) {
  const toggle = commentButton(answer)
  d.comment_button = await toggle.isVisible()
  if (!d.comment_button) {
    d.comments = 'no_button'
    return []
  }
  const label = (await toggle.innerText()).trim()
  if (/^(?:添加评论|0\s*条评论)$/.test(label)) {
    d.comments = 'empty'
    return []
  }
  // A drawer created by this click or a comment block inside this answer is in scope.
  const panel = page.locator('[role="dialog"],.Modal,.Comments-container,.CommentsV2,.CommentsV3,.Comments')
    .filter({ visible: true })
  const before = await panel.count()
  if (!label.includes('收起评论')) {
    await toggle.click({ timeout: 4500 })
  }
  const local = answer.locator(commentRow).filter({ visible: true })
  const deadline = Date.now() + 6500
  while (Date.now() < deadline) {
    const rows = (await local.count()) ? local :
      (await panel.count()) > before ? panel.last().locator(commentRow).filter({ visible: true }) : null
    if (rows && await rows.count()) {
      const items = await rows.evaluateAll((elements, limit) => {
        const result = []
        for (const el of elements) {
          if (elements.some(other => other !== el && other.contains(el))) continue
          const text = el.querySelector('.RichText,.CommentItemV2-content,[class*="CommentItem-content"]')
          if (!text?.getClientRects().length) continue
          const content = text.innerText?.trim()
          if (content) result.push({
            content: content.slice(0, 6000), truncated: content.length > 6000,
            author: el.querySelector('.UserLink,.AuthorInfo-name,a[href*="/people/"]')?.innerText?.trim()?.slice(0, 200) || '',
          })
          if (result.length >= limit) break
        }
        return result
      }, limit)
      if (items.length) {
        d.comments = 'visible'
        return items
      }
    }
    const scope = (await panel.count()) > before ? panel.last() : answer
    if (await visible(scope.getByText(/^(暂无评论|还没有评论|评论已关闭|暂时没有评论)$/))) {
      d.comments = 'empty_or_closed'
      return []
    }
    if (await visible(page.locator('.SignFlow,.LoginModal,#captcha,.geetest_panel_show'))) break
    await page.waitForTimeout(350)
  }
  d.comments = 'not_rendered'
  return []
}

export async function inspectAnswer(page, input, loggedIn, notify, waitMs = 300000) {
  const { target, action, limit, guided } = input
  const d = {
    homepage: 'not_checked', target_login: 'unknown', http_status: null, initial_status: null,
    redirected: false, target_matched: false, manual_verification: false, verification_offered: false,
    body: 'not_checked', comment_button: null, comments: 'not_checked', comments_returned: 0,
  }
  const fail = code => ({ failure: code, diagnostics: d })
  const atTarget = () => {
    const u = new URL(page.url())
    return u.origin === origin && u.pathname.replace(/\/$/, '') === new URL(target).pathname
  }
  const authState = async () => {
    try { return await loggedIn(page) ? 'authenticated' : 'unknown' }
    catch (err) { return ['challenge', 'login_required'].includes(err.message) ? err.message : 'unknown' }
  }
  const go = async url => page.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 })
  try {
    if (action === 'diagnose') {
      const home = await go(origin + '/')
      if (home?.status() === 429) return fail('rate_limited')
      await page.waitForTimeout(1200)
      d.homepage = await authState()
    }
    page.on('response', response => {
      const r = response.request()
      if (!r.isNavigationRequest() || r.frame() !== page.mainFrame()) return
      d.http_status = response.status()
      if (r.redirectedFrom() || new URL(response.url()).pathname !== new URL(target).pathname)
        d.redirected = true
    })
    const response = await go(target)
    d.initial_status = response?.status() ?? null
    d.http_status ??= d.initial_status
    await page.waitForTimeout(1500)
    const deadline = Date.now() + waitMs
    let waiting = false
    let returned = false
    let phase = 'answer'
    for (;;) {
      if (page.isClosed()) return fail('cancelled')
      const state = await signals(page).catch(() => null)
      if (!state) {
        if (Date.now() > deadline) return fail('timeout')
        await page.waitForTimeout(350)
        continue
      }
      d.target_matched = atTarget()
      const status = classifyPage(page.url(), target, d.http_status, state)
      d.page_state = status
      if (status === 'challenge' || status === 'login_required') {
        d.target_login = status
        d.verification_offered = true
        if (!guided) return fail(status)
        if (!waiting) {
          d.manual_verification = true
          notify({ state: 'waiting_for_user', reason: status, phase })
          waiting = true
        }
        if (Date.now() > deadline) return fail('timeout')
        await page.waitForTimeout(800)
        continue
      }
      if (status === 'redirected' && waiting && !returned && new URL(page.url()).pathname === '/'
          && await authState() === 'authenticated') {
        returned = true
        await go(target)
        await page.waitForTimeout(1500)
        continue
      }
      if (status === 'forbidden' && atTarget()) d.notice = await refusalDetails(page)
      if (status !== 'ready') return fail(status)
      const answer = targetAnswer(page, target)
      const found = await answer.waitFor({ state: 'visible', timeout: 5500 }).then(() => true, () => false)
      if (!found) {
        if (Date.now() < deadline && await signals(page).then(x => x.login || x.gated, () => false)) continue
        d.body = 'not_rendered'
        return fail('invalid_response')
      }
      if (waiting) {
        waiting = false
        notify({ state: 'resumed' })
      }
      d.target_login = await authState()
      const body = await answerText(answer, input.full)
      d.body = !body.content ? 'not_rendered' : body.truncated ? 'truncated' : 'visible'
      d.comment_button = await commentButton(answer).isVisible()
      let comments = []
      if (action !== 'read') {
        comments = await visibleComments(page, answer, limit, d)
        d.comments_returned = comments.length
      }
      const final = classifyPage(page.url(), target, d.http_status, await signals(page))
      if (final !== 'ready') {
        d.page_state = final
        d.target_matched = atTarget()
        if (phase === 'comments' || !['challenge','login_required'].includes(final)) return fail(final)
        phase = 'comments'
        continue
      }
      if (action === 'comments' && !comments.length && d.comments !== 'empty')
        return fail(d.comments === 'no_button' ? 'unsupported' : 'invalid_response')
      if (!body.content && action !== 'comments' && action !== 'diagnose') return fail('invalid_response')
      return {
        title: action === 'diagnose' ? null : (await page.title()).slice(0,300),
        items: action === 'diagnose' ? [] : action === 'comments' ? comments : [{...body,url:target}],
        comments: action === 'answer' ? comments : undefined, diagnostics: d,
      }
    }
  } catch (err) {
    return fail(page.isClosed() ? 'cancelled' : err.name === 'TimeoutError' ? 'timeout' : 'unavailable')
  }
}
