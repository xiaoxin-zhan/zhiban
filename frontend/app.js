import {encodeFile, fillAttachment, request, setToken, hasToken} from './api.js'
import {actions} from './actions.js'
import {setupAI} from './ai.js'
import {setupArchive} from './archive.js'

const $ = id => document.getElementById(id)
const node = (tag, text) => {
  const n = document.createElement(tag)
  n.textContent = text
  return n
}
let register = false, tab = 'all', sequence = 0, account, selected
function report(error) {
  const target = document.querySelector('#addition[open] output') || document.querySelector('dialog[open] output') || $('status')
  target.textContent = error.message
}
function clearSession() {
  setToken('')
  location.replace('/')
}
window.addEventListener('expired', clearSession)
window.addEventListener('pageshow', event => { if (event.persisted) location.reload() })
for (const b of document.querySelectorAll('[data-close]')) {
  b.onclick = () => b.closest('dialog').close()
}
for (const d of document.querySelectorAll('dialog')) {
  d.onclose = () => { d.querySelector('output').textContent = '' }
}
function submit(id, action) {
  const form = $(id)
  form.onsubmit = async event => {
    event.preventDefault()
    const button = event.submitter || form.querySelector('.primary')
    button.disabled = true
    $('status').textContent = ''
    try { await action(Object.fromEntries(new FormData(form))) }
    catch (error) { report(error) }
    finally { button.disabled = false }
  }
}

$('switch').onclick = () => {
  register = !register
  $('repeat').hidden = !register
  const repeat = $('credentials').elements.confirm_password
  repeat.disabled = !register
  repeat.required = register
  $('credentials').elements.password.autocomplete = register ? 'new-password' : 'current-password'
  $('authTitle').textContent = register ? '创建本机账号' : '登录知办'
  $('enter').textContent = register ? '注册并进入' : '登录'
  $('switch').textContent = register ? '已有账号？登录' : '还没有账号？注册'
  $('status').textContent = ''
}
submit('credentials', async data => {
  const creating = register
  const result = await request(creating ? 'register' : 'login', 'POST', data)
  setToken(result.access_token)
  $('credentials').reset()
  await start(creating)
})
$('logout').onclick = async () => {
  try {
    await request('logout', 'POST')
    clearSession()
  } catch (error) { report(error) }
}
function updateAccount(data) {
  account = data
  $('settings').textContent = (data.nickname || data.username) + ' · 个人资料'
}
$('settings').onclick = () => {
  for (const field of $('student').querySelectorAll('input')) field.value = field.name === 'interests' ? account.interests.join('、') : account[field.name]
  $('profile').showModal()
}
submit('student', async data => {
  data.interests = data.interests.split(/[,，、;；]/).map(s=>s.trim()).filter(Boolean)
  if (data.interests.length > 12 || data.interests.some(s=>s.length>20)) throw Error('最多 12 个兴趣，每个不超过 20 字')
  updateAccount(await request('me', 'PUT', data))
  $('profile').close()
  await refresh()
})
$('add').onclick = () => $('editor').showModal()
async function downloadFile(file, button) {
  button.disabled = true
  try {
    const blob = await request('attachments/' + file.id)
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = file.filename
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 30000)
  } catch (error) { report(error) }
  finally { button.disabled = false }
}
submit('entry', async data => {
  const file = $('file').files[0]
  if (!data.title.trim()) throw Error('请填写通知标题')
  if (!data.source_url) delete data.source_url
  if (data.source_url) {
    const url = new URL(data.source_url)
    if (!/^https?:\/\//i.test(data.source_url) || url.username || url.password) {
      throw Error('请填写不含账号密码的 HTTP 或 HTTPS 链接')
    }
  }
  if (!data.body.trim() && !file && !data.source_url) throw Error('请填写原文、来源链接或选择附件')
  if ([...data.body].length > 20000) throw Error('原文超过 20,000 字，请修改后再导入')
  if (file) {
    if (!file.size) throw Error('附件为空，请重新选择')
    if (file.size > 20 * 1024 * 1024) throw Error('单个附件不能超过 20 MB')
    data.attachment = {filename: file.name, encoded: await encodeFile(file)}
  }
  await request('notices', 'POST', data)
  $('entry').reset()
  $('editor').close()
  $('query').value = ''
  selectTab('all')
})
function selectTab(value) {
  tab = value
  for (const b of $('tabs').children) b.setAttribute('aria-pressed', b.dataset.tab === tab)
  refresh()
}
for (const b of $('tabs').children) b.onclick = () => selectTab(b.dataset.tab)
$('query').oninput = refresh
async function refresh() {
  if (!$('workspace').hidden) dashboard()
  const seq = ++sequence
  const query = new URLSearchParams({q: $('query').value, tab})
  try {
    const rows = await request('notices?' + query)
    if (seq !== sequence) return
    $('items').replaceChildren()
    if (!rows.length) {
      const empty = node('div', $('query').value ? '没有匹配的标题' :
        tab === 'all' ? '还没有通知，点击「导入通知」保存第一条原文。' : '当前分类暂无通知')
      empty.className = 'empty'
      $('items').append(empty)
    }
    for (const item of rows) {
      const row = node('button', '')
      row.className = 'row'
      const relation = item.applies === null ? '待确认' : item.applies ? '与我相关' : '与我无关'
      row.append(node('span', (item.starred ? '★　' : '') + item.title),
        node('small', item.source), node('em', relation))
      row.onclick = async () => {
        try {
          display(await request('notices/' + item.id))
          $('detail').showModal()
        } catch (error) { report(error) }
      }
      $('items').append(row)
    }
  } catch (error) { if (seq === sequence) $('items').textContent = error.message }
}
let sourceId
submit('supplement', async data => {
  if (!data.body.trim() || [...data.body].length > 20000) throw Error('请填写 1 至 20,000 字的补充内容')
  const id = selected.id
  const saved = await request('notices/' + id + '/messages/' + sourceId + '/supplements', 'POST', data)
  if (selected.id === id) display(saved)
  $('addition').close()
})
function display(item) {
  selected = item
  $('title').textContent = item.title
  renderActions(item)
  $('splitBtn').hidden=!support || item.messages.length<2
  $('splitBtn').onclick=()=>support?.split(item)
  $('singleAI').onclick = () => singleAI(item)
  $('texts').replaceChildren()
  for (const m of item.messages) {
    const date = new Date(m.sent_at * 1000).toLocaleString('zh-CN')
    const block = node('section', '')
    $('texts').append(block)
    const origin = [m.source, m.sender, date, '消息 #' + m.id].filter(Boolean).join(' · ')
    block.append(node('small', origin))
    if (m.merge_reason) block.append(node('small','合并依据 · ' + m.merge_reason))
    if (m.source_url && /^https?:\/\//i.test(m.source_url)) {
      const link = node('a', m.source_url)
      link.href = m.source_url
      link.target = '_blank'
      link.rel = 'noopener noreferrer'
      block.append(link)
    }
    if (m.body) block.append(node('p', m.body))
    for (const file of m.attachments) {
      const size = file.size ? Math.ceil(file.size / 1024) + ' KB' : '暂无可下载文件'
      const button = node('button', file.filename + ' · ' + size)
      if (file.size) {
        button.onclick = () => downloadFile(file, button)
      } else {
        button.textContent = file.filename + ' · 附件缺失，选择文件补齐'
        const picker = document.createElement('input')
        picker.type = 'file'
        picker.accept = '.png,.jpg,.jpeg,.pdf,.xlsx,.docx'
        picker.hidden = true
        picker.onchange = async () => {
          const chosen = picker.files[0]
          if (!chosen) return
          button.disabled = true
          try {
            await fillAttachment(file.id, chosen)
            const updated = await request('notices/' + item.id)
            if (selected.id === item.id) {
              display(updated)
              $('detail').querySelector('output').textContent = '附件已补齐'
            }
          } catch (e) { report(e) }
          finally { picker.value = ''; button.disabled = false }
        }
        block.append(picker)
        button.onclick = () => picker.click()
      }
      block.append(button)
    }
    for (const s of m.supplements) {
      block.append(node('small','手动补录 · ' + new Date(s.created_at * 1000).toLocaleString('zh-CN')),
        node('p', s.body))
    }
    const add = node('button', '＋ 补录正文')
    add.onclick = () => {
      sourceId = m.id
      $('target').textContent = origin
      $('supplement').reset()
      $('addition').showModal()
    }
    block.append(add)
  }
  $('star').textContent = item.starred ? '取消关注' : '☆ 关注'
  $('applies').value = String(item.applies)
}
async function modify(change) {
  const id = selected.id
  $('category').disabled = $('star').disabled = $('applies').disabled = true
  try {
    const item = await request('notices/' + id, 'PATCH', change)
    if (id === selected.id) display(item)
    await refresh()
  } catch (error) { display(selected); report(error) }
  finally { $('category').disabled = $('star').disabled = $('applies').disabled = false }
}
$('applies').onchange = () => modify({applies: JSON.parse($('applies').value)})
$('star').onclick = () => modify({starred: !selected.starred})
let support
async function start(showProfile) {
  updateAccount(await request('me'))
  $('guest').hidden = true
  $('workspace').hidden = $('user').hidden = false
  try {
    const {startReminders}=await import('./reminders.js')
    startReminders()
  } catch {
    $('enableDesktop').hidden=true
    $('reminderHealth').textContent='请重启后端并刷新页面以启用新版提醒。'
  }
  try {
    support = await import('./support.js')
    support.setup(refresh,display)
  } catch { $('supportBtn').hidden=true }
  window.dispatchEvent(new Event('monitor-login'))
  if (showProfile) $('settings').click()
  await refresh()
}
const {dashboard,singleAI} = setupAI(display)
const renderActions = actions({display,refresh,modify})
setupArchive(refresh)
if (hasToken()) {
  $('guest').hidden = true
  start(false).catch(error => { $('guest').hidden = false; report(error) })
}
