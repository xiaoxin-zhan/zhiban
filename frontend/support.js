import {request} from './api.js'

const $ = id=>document.getElementById(id)
const node = (tag,text)=>Object.assign(document.createElement(tag),{textContent:text})
const stamp = ts=>new Date((ts+28800)*1000).toISOString().slice(0,16).replace('T',' ')
const out = $('supportPanel').querySelector('output')
const states = {open:'待处理',processing:'处理中',resolved:'已解决'}
let refresh, display, serial=0

function action(button,run,output=out) {
  button.onclick=async()=>{
    output.textContent=''
    button.disabled=true
    try { await run() } catch(e) { output.textContent=e.message }
    finally { button.disabled=false }
  }
}

function tab(diag) {
  $('feedbackBody').hidden=diag
  $('diagBody').hidden=!diag
  $('diagnoseTab').setAttribute('aria-pressed',String(diag))
  $('feedbackTab').setAttribute('aria-pressed',String(!diag))
}

async function feedback() {
  tab(false)
  const run=++serial
  const data=await request('feedback')
  if (run!==serial) return
  $('roleInfo').textContent='账号编号 '+data.account+' · '+(data.staff?'维护账号 · 全部反馈':'学生账号 · 我的反馈')
  const rows=$('feedbackRows')
  rows.replaceChildren()
  if (!data.items.length) rows.append(node('p','暂无反馈记录'))
  for (const item of data.items) {
    const row=node('article','')
    row.append(node('strong','#'+item.id+' · '+item.kind+' · '+states[item.state]),
      node('small',stamp(item.created_at)),node('p',item.description))
    if(item.response) row.append(node('p','处理说明 · '+item.response))
    if(data.staff && item.state!=='resolved') {
      const input=document.createElement('textarea')
      input.placeholder='填写处理说明'
      input.maxLength=1000
      input.value=item.response || ''
      row.append(input)
      for (const state of ['processing','resolved']) {
        const b=node('button',state==='processing'?'更新进度':'标记已解决')
        action(b,async()=>{
          if(!input.value.trim()) throw Error('请填写处理说明')
          await request('feedback/'+item.id,'PATCH',{state,previous:item.state,response:input.value})
          await feedback()
        })
        row.append(b)
      }
    }
    rows.append(row)
  }
}

async function diagnostics() {
  tab(true)
  const run=++serial
  const params=new URLSearchParams()
  for(const [key,value] of new FormData($('diagFilter'))) {
    if(value) params.set(key,key==='sid'?value:Date.parse(value+'T00:00:00+08:00')/1000+(key==='until'?86400:0))
  }
  const [data,groups]=await Promise.all([request('diagnostics?'+params),request('subscriptions')])
  if(run!==serial) return
  const rows=$('diagRows')
  rows.replaceChildren()
  if(!data.items.length) rows.append(node('p','所选范围没有同步记录'))
  const seen=new Set()
  for(const r of data.items) {
    const group=groups.find(g=>g.id===r.sid)
    const row=node('article','')
    row.append(node('strong','订阅 #'+r.sid+' · '+(r.reason?'失败':'成功')+' · 新增 '+r.created+' 条'),
      node('small',stamp(r.started_at)+' · 失败 '+r.failed_batches+' 批 · 当前缺失附件 '+r.missing_now+' 个'))
    if(r.reason) row.append(node('p',r.reason))
    if(group && !seen.has(r.sid) && (r.reason || r.missing_now)) {
      const retry=node('button','重新选择归档重试')
      action(retry,()=>{
        $('supportPanel').close()
        $('groups').click()
        $('archiveForm').dataset.retryId=String(group.id)
        $('archiveForm').elements.dataset.value=group.dataset
        $('archiveForm').elements.mode.value=group.mode
        $('archiveForm').querySelector('output').textContent='请重新选择「'+group.conversation+'」的修复文件或完整目录，再确认同步。'
      })
      row.append(retry)
    }
    seen.add(r.sid)
    rows.append(row)
  }
  if(data.more) rows.append(node('small','仅显示最近 100 批，请缩小查询范围。'))
}

export function setup(update,show) {
  refresh=update
  display=show
  $('supportBtn').hidden=false
  action($('supportBtn'),async()=>{ $('supportPanel').showModal();await feedback() })
  action($('diagnoseTab'),diagnostics)
  action($('feedbackTab'),feedback)
  $('diagFilter').onsubmit=e=>{e.preventDefault();$('diagnoseTab').click()}
  $('feedbackForm').onsubmit=async e=>{
    e.preventDefault()
    const form=e.currentTarget
    const button=form.querySelector('button')
    button.disabled=true
    try {
      const result=await request('feedback','POST',Object.fromEntries(new FormData(form)))
      form.reset()
      out.textContent='已提交反馈 #'+result.id
      await feedback()
    } catch(e) { out.textContent=e.message }
    finally { button.disabled=false }
  }
}

function message(m) {
  const block=node('section','')
  block.append(node('strong','消息 #'+m.id+' · '+stamp(m.sent_at)),node('p',m.body||'无文字'))
  for(const f of m.attachments) block.append(node('small','附件 · '+f.filename+(f.size?'':'（待补齐）')))
  for(const s of m.supplements) block.append(node('small','补录 · '+s.body))
  return block
}

export function split(item) {
  const panel=$('splitPanel'), rows=$('splitRows'), preview=$('splitPreview')
  const output=panel.querySelector('output')
  const endpoint='notices/'+item.id+'/split'
  let revision=0, query
  function reset() {
    revision++
    query=null
    $('splitConfirm').hidden=true
    preview.replaceChildren()
    output.textContent=''
  }
  reset()
  rows.replaceChildren()
  for(const m of item.messages) {
    const label=node('label','')
    const input=Object.assign(document.createElement('input'),{type:'checkbox',value:m.id})
    input.onchange=reset
    label.append(input,'移到新通知',message(m))
    rows.append(label)
  }
  action($('splitCheck'),async()=>{
    reset()
    const v=revision
    const ids=Array.from(rows.querySelectorAll(':checked'),c=>Number(c.value))
    if(!ids.length||ids.length===item.messages.length) throw Error('请选择部分消息')
    const data=await request(endpoint,'POST',{ids})
    if(v!==revision || !panel.open) return
    query={ids,confirmation:data.confirmation}
    for(const [name,list] of [['原通知保留',data.keep],['移入新通知',data.move]]) {
      preview.append(node('h3',name+' · '+list.length+' 条'),...list.map(message))
    }
    preview.append(node('p',data.task?'原待办和提醒保留在原通知，请重新核对截止时间和提醒。':'新通知不继承已确认的截止时间。'))
    $('splitConfirm').hidden=false
    preview.scrollIntoView({block:'start'})
  },output)
  action($('splitConfirm'),async()=>{
    if(!query) return
    const result=await request(endpoint,'POST',query)
    reset()
    panel.close()
    display(await request('notices/'+item.id))
    $('detail').querySelector('output').textContent='已拆出通知 #'+result.id+'，请核对原通知的待办和提醒。'
    await refresh()
  },output)
  panel.onclose=reset
  panel.showModal()
}
