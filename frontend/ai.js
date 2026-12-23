import {request} from './api.js'

const $ = id => document.getElementById(id)
const el = (tag,text) => Object.assign(document.createElement(tag),{textContent:text})
const dialog = $('copilot')
const msg = dialog.querySelector('output')
const settings = $('connection')
const note = settings.querySelector('output')
const modes = {analysis:'整理办理要点',question:'向所选通知提问',draft:'办理清单和回复草稿',brief:'每日简报'}
let display, board, model, query, seq = 0, revision = 0

function invalidate() {
  revision++
  query = null
  $('generate').hidden = $('payload').hidden = true
  $('payload').querySelector('pre').textContent = ''
  $('answers').replaceChildren()
  $('questionLabel').hidden = $('intent').value !== 'question'
  msg.textContent = ''
}
function state(value) {
  model = value
  $('connectionStatus').textContent = $('configured').textContent =
    model ? '本次登录已连接 · '+model : '未连接 · 仍可使用本地功能'
  $('forget').hidden = !model
  if (model) $('model').value = model
}
$('aiSettings').onclick = $('configure').onclick = async () => {
  settings.showModal()
  try { state((await request('ai/settings')).model) }
  catch(e) { note.textContent = e.message }
}
settings.addEventListener('close',()=>{ $('secret').value = '' })
$('keyForm').onsubmit = async e => {
  e.preventDefault()
  const key = $('secret').value.trim()
  $('secret').value = ''
  if (!key || /[^!-~]/.test(key)) { note.textContent='请检查密钥格式'; return }
  $('connect').disabled = $('forget').disabled = true
  note.textContent = '正在测试连接…'
  try {
    state((await request('ai/settings','PUT',{key,model:$('model').value})).model)
    invalidate()
    note.textContent = '测试成功，已启用。'
  } catch(e) { note.textContent = e.message }
  finally { $('connect').disabled = $('forget').disabled = false }
}
$('forget').onclick = async () => {
  try {
    await request('ai/settings','DELETE')
    state(null)
    invalidate()
    note.textContent = '密钥已清除'
  } catch(e) { note.textContent=e.message }
}

async function dashboard() {
  const id=++seq
  try {
    const data=await request('overview')
    if (id!==seq) return
    board=data
    $('dayLabel').textContent=data.date+(data.items.some(r=>r.fresh)?' · 今日有更新':' · 今日暂无新增')
    $('metrics').replaceChildren()
    const labels={soon:'近三日截止',pending:'待确认',starred:'我的关注',interests:'兴趣推荐'}
    for (const [key,title] of Object.entries(labels)) {
      const rows=data.items.filter(r=>key==='interests'?r.interests.length:r[key])
      const button=el('button',title)
      button.prepend(el('b',rows.length))
      button.onclick=()=>open(rows,'brief',title)
      $('metrics').append(button)
    }
    return data
  } catch {
    if (id===seq) {
      board=null
      $('metrics').replaceChildren()
      $('dayLabel').textContent='概览暂不可用，仍可查看待办'
    }
  }
}
async function original(id) {
  try {
    const item=await request('notices/'+id)
    dialog.close()
    display(item)
    if (!$('detail').open) $('detail').showModal()
  } catch(e) { invalidate();msg.textContent=e.message }
}
function source(row,selected) {
  const wrap=el('section','')
  const label=el('label',row.title)
  const check=document.createElement('input')
  check.type='checkbox'
  check.checked=selected
  check.value=row.id
  label.prepend(check)
  const hint=[row.deadline||'截止待核实',row.fresh?'今日更新':'',
    row.interests?.length?'命中兴趣 · '+row.interests.join('、'):''].filter(Boolean)
  label.append(el('small',hint.join('　')))
  const button=el('button','原文')
  button.onclick=()=>original(row.id)
  wrap.append(label,button)
  $('sources').append(wrap)
}
async function open(rows,mode,title,single=false) {
  $('sources').replaceChildren()
  $('intent').replaceChildren()
  const choices=single?['analysis','question','draft']:['brief','question']
  for(const key of choices) $('intent').append(new Option(modes[key],key))
  $('intent').value=mode
  $('question').value=''
  $('scope').textContent=title+' · '+rows.length+' 条 · 每次最多选 6 条'
  if(!single && board) $('scope').textContent+='。本周 '+board.monday+' 至 '+board.sunday+
    '，本组确认到期 '+rows.filter(r=>r.week).length+' 条，时间待核实 '+rows.filter(r=>!r.deadline).length+' 条。'
  if(!rows.length) $('sources').append(el('p','暂无符合条件的通知。'))
  rows.forEach((row,i)=>source(row,i<6))
  invalidate()
  $('prepare').disabled=!rows.length
  dialog.showModal()
  try { state((await request('ai/settings')).model) }
  catch(e) { msg.textContent=e.message }
}
$('sources').onchange=$('question').oninput=$('intent').onchange=invalidate
dialog.addEventListener('close',()=>{
  invalidate()
  $('sources').replaceChildren()
  $('question').value=''
})
$('prepare').onclick=async()=>{
  invalidate()
  const ids=Array.from($('sources').querySelectorAll('input:checked'),n=>Number(n.value))
  if(!ids.length||ids.length>6) {msg.textContent='请选择 1 到 6 条通知';return}
  const mode=$('intent').value
  const question=mode==='question'?$('question').value.trim():''
  if(mode==='question'&&!question) {msg.textContent='请填写问题';return}
  const rev=revision
  try {
    const data=await request('ai/preview','POST',{ids,mode,question})
    if(rev!==revision) return
    query={ids,mode,question,confirmation:data.confirmation}
    $('payload').querySelector('pre').textContent=JSON.stringify(data.payload,null,2)
    $('payload').hidden=false
    $('generate').hidden=!model
    msg.textContent=model?'确认后将发送至 '+model:'请先配置密钥，再重新预览'
    $('payload').scrollIntoView({block:'nearest'})
  } catch(e) {msg.textContent=e.message}
}
function answer(item,mode) {
  const block=el('section','')
  const back=el('button','查看通知 #'+item.notice_id)
  back.onclick=()=>original(item.notice_id)
  block.append(back)
  if(mode==='draft') {
    const editor=el('textarea',item.answer)
    const copy=el('button','复制草稿')
    copy.onclick=async()=>{
      try { await navigator.clipboard.writeText(editor.value);copy.textContent='已复制' }
      catch { editor.select();copy.textContent='请按 Ctrl+C' }
    }
    block.append(editor,copy)
  } else block.append(el('p',item.answer))
  block.append(el('blockquote','依据 · '+item.quote))
  $('answers').append(block)
}
$('generate').onclick=async()=>{
  if(!query||!model) return
  const rev=revision, data=query
  $('generate').disabled=true
  msg.textContent='正在生成…'
  try {
    const result=await request('ai/generate','POST',data)
    if(rev!==revision) return
    $('answers').replaceChildren()
    for(const item of result.items) answer(item,data.mode)
    msg.textContent=result.model+' · 请核对原文，未修改任务。'
    $('payload').hidden=$('generate').hidden=true
    query=null
    $('answers').scrollIntoView({block:'nearest'})
  } catch(e) { if(rev===revision) msg.textContent=e.message }
  finally { $('generate').disabled=false }
}
export function setupAI(show) {
  display=show
  $('daily').onclick=async()=>{
    const data=await dashboard()
    if(data) open(data.items.filter(r=>r.fresh||r.soon||r.pending||r.starred||r.task||r.interests.length),'brief','每日简报')
  }
  $('askAll').onclick=async()=>{
    const data=await dashboard()
    if(data) open(data.items,'question','跨通知问答')
  }
  return {dashboard,singleAI:item=>open([{id:item.id,title:item.title,
    deadline:item.deadline?new Date(item.deadline*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'}):null}],
    'analysis','仅本条通知',true)}
}
