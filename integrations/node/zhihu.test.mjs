// All documents are synthetic. Block every request at the browser context boundary.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { chromium } from 'playwright'
import { classifyPage, inspectAnswer } from './zhihu.mjs'

const target = 'https://www.zhihu.com/question/123/answer/1234567890123456789'
const decoy = target.slice(0,-1) + '8'
const fixture = (url, text) => '<div class="AnswerItem">' +
  '<meta itemprop="url" content="' + url + '"><span class="AuthorInfo-name">Author</span>' +
  '<div class="RichContent-inner">' + text + '</div>' +
  '<button onclick="this.previousElementSibling.innerText += \' expanded\'; this.remove()">阅读全文</button>' +
  '<button onclick="this.nextElementSibling.hidden=false">2 条评论</button>' +
  '<section hidden><div class="CommentItem"><div class="UserLink">reader</div>' +
  '<p class="RichText">' + text + ' reply</p></div></section></div>'
const doc = '<title>Example</title>' + fixture(decoy, 'unrelated') + fixture(target, 'wanted')
const login = async () => true
const args = {target, action:'answer', limit:5, full:true, guided:true}

test('stops at redirects, access denials, login, challenge and rate limit', () => {
  for (const [url, status, state, code] of [
    [target,403,{},'forbidden'], [target,403,{gated:true},'challenge'],
    [target,200,{login:true},'login_required'], [decoy,200,{},'redirected'],
    ['https://example.invalid/',200,{},'foreign_origin'], [target,429,{},'rate_limited'],
    [target,404,{},'not_found'], [target,200,{},'ready']
  ]) assert.equal(classifyPage(url,target,status,state),code)
})

test('offline rendered answer integration', {skip:process.env.HYBRID_TEST_BROWSER !== '1'}, async t => {
  const browser = await chromium.launch({
    channel:process.env.HYBRID_TEST_CHROME || undefined, headless:true, args:['--mute-audio','--autoplay-policy=user-gesture-required'],
  })
  t.after(() => browser.close())

  async function run(options, scenario) {
    const context = await browser.newContext({serviceWorkers:'block'})
    const page = await context.newPage()
    const events = [], visited = []
    let verified = false
    await context.route('**/*', async route => {
      const url = route.request().url()
      if (![target, 'https://www.zhihu.com/'].includes(url)) return route.abort()
      visited.push(url)
      const send = (status, body) => route.fulfill({status, contentType:'text/html; charset=utf-8', body})
      if (url !== target) return send(200, '<title>Home</title>')
      if (scenario==='denied') return send(403,'<title>Access denied</title>')
      if (scenario==='comments-login') return send(200,doc.replaceAll(
        'this.nextElementSibling.hidden=false',
        'if (!window.dummy) { document.body.insertAdjacentHTML(\'afterbegin\',\'<div class=SignFlow>Login</div>\');window.dummy=true } else this.nextElementSibling.hidden=false'
      ))
      if (!verified && ['verify','cancel','timeout'].includes(scenario))
        return send(403, '<title>安全验证</title><div id="captcha">Verification</div>')
      return send(200,doc)
    })
    const notify = event => {
      events.push(event)
      if (event.state !== 'waiting_for_user') return
      if (scenario==='cancel') void page.close()
      if (scenario==='verify') {
        verified = true
        void page.goto(target)
      }
      if (scenario==='comments-login') void page.locator('.SignFlow').evaluate(el => el.remove())
    }
    try {
      const result = await inspectAnswer(page,{...args,...options},login,notify,scenario==='timeout'?0:12000)
      return {result, events, visited}
    } finally {
      await context.close()
    }
  }

  await t.test('waits, continues on the same page, and reads only matching ID and comments',async()=>{
    const {result,events,visited} = await run({},'verify')
    assert.deepEqual(events.map(e=>e.state),['waiting_for_user','resumed'])
    assert.deepEqual(visited,[target,target])
    assert.equal(result.items[0].content,'wanted expanded')
    assert.equal(result.comments[0].content,'wanted reply')
    assert.equal(result.diagnostics.initial_status,403)
    assert.equal(result.diagnostics.http_status,200)
    assert.equal(result.diagnostics.comments_returned,1)
    assert.equal(JSON.stringify(result).includes('unrelated'),false)
  })
  await t.test('comment verification continues in the same tab',async()=>{
    const {result,events}=await run({},'comments-login')
    assert.equal(events[0]?.phase,'comments')
    assert.equal(result.comments[0].content,'wanted reply')
  })
  await t.test('diagnoses without returning the body, comments, or another answer',async()=>{
    const {result}=await run({action:'diagnose'},'ready')
    assert.equal(result.diagnostics.homepage,'authenticated')
    assert.equal(result.diagnostics.comments,'visible')
    assert.equal(JSON.stringify(result).includes('wanted'),false)
  })
  await t.test('403 without a prompt stops once',async()=>{
    const {result,events,visited}=await run({},'denied')
    assert.equal(result.failure,'forbidden')
    assert.equal(events.length,0)
    assert.equal(visited.length,1)
  })
  await t.test('no interaction when not requested',async()=>{
    const {result,events}=await run({guided:false},'verify')
    assert.equal(result.failure,'challenge')
    assert.equal(events.length,0)
  })
  await t.test('closing the window cancels cleanly',async()=>{
    assert.equal((await run({},'cancel')).result.failure,'cancelled')
  })
  await t.test('does not wait forever',async()=>{
    assert.equal((await run({},'timeout')).result.failure,'timeout')
  })
})
