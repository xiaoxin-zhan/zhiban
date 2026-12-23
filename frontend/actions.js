import {request} from './api.js'

const $ = id => document.getElementById(id)
const node = (tag, text) => Object.assign(document.createElement(tag),{textContent:text})
const iso = seconds => new Date((seconds+28800)*1000).toISOString().slice(0,16)
const stamp = seconds => seconds == null ? '未设置' : iso(seconds).replace('T',' ') + ' 北京时间'
function bind(button, dialog, callback) {
  button.onclick = async () => {
    const out = $(dialog).querySelector('output')
    out.textContent = ''
    button.disabled = true
    try { await callback() }
    catch (e) { out.textContent = e.message }
    finally { button.disabled = false }
  }
}

export function actions({display,refresh,modify}) {
  let current, preview, editing
  const show = async id => {
    const data = await request('notices/'+id)
    if ($('tasks').open) $('tasks').close()
    display(data)
    if (!$('detail').open) $('detail').showModal()
  }
  async function list() {
    const [rows,plans] = await Promise.all([request('tasks'),request('reminders').catch(()=>({}))])
    const reminders = await import('./reminders.js').catch(()=>null)
    const target = $('taskRows')
    target.replaceChildren()
    if (!rows.length) target.append(node('p','打开通知详情，点击「加入待办」。'))
    for (const task of rows) {
      const block = node('section','')
      block.append(node('strong',task.title),
        node('small',(task.completed_at ? '已完成' : '待办理') + ' · 截止 ' + stamp(task.deadline)))
      reminders?.scheduleView(block,task,plans[task.id],list)
      if (task.notice_id == null) block.append(node('small','来源已删除'))
      else {
        const source = node('button','查看来源')
        bind(source,'tasks',()=>show(task.notice_id))
        block.append(source)
      }
      const toggle = node('button',task.completed_at ? '撤销完成' : '标记完成')
      bind(toggle,'tasks',async()=>{
        await request('tasks/'+task.id,'PATCH',{done:task.completed_at == null})
        await list()
        await refresh()
      })
      block.append(toggle)
      target.append(block)
      if ($('myTasks').dataset.focusTask===String(task.id)) {
        block.classList.add('reminderTarget')
        block.scrollIntoView({block:'nearest'})
      }
    }
  }
  bind($('myTasks'),'tasks',async()=>{
    if (!$('tasks').open) $('tasks').showModal()
    await list()
    $('alertLine').hidden=true
    delete $('myTasks').dataset.focusTask
  })
  bind($('addTask'),'detail',async()=>{
    if (current.task) {
      $('detail').close()
      $('tasks').showModal()
      await list()
      return
    }
    const id = current.id
    await request('notices/'+id+'/task','POST')
    if ($('detail').open && current.id === id) await show(id)
    await refresh()
  })
  bind($('reanalyze'),'detail',async()=>{
    await modify({reanalyze:true})
    if (!$('detail').querySelector('output').textContent)
      $('detail').querySelector('output').textContent = '已重新分析，保留人工确认的设置。'
  })
  $('category').onchange = () => modify({category:$('category').value})
  $('editDue').onclick = () => {
    editing = current.id
    const a = current.analysis
    $('evidence').textContent = '原文线索 · ' + (a.deadlines.join('；') || '未说明，请自行核对')
    const value = a.candidate ?? current.deadline
    $('when').value = value == null ? '' : iso(value)
    $('reason').value = a.candidate ? a.deadlines[0].slice(0,300) : ''
    $('deadline').showModal()
  }
  $('dueForm').onsubmit = async event => {
    event.preventDefault()
    const submit = $('dueForm').querySelector('.primary')
    submit.disabled = true
    try {
      const deadline = Date.parse($('when').value + '+08:00') / 1000
      const reason = $('reason').value.trim()
      if (!Number.isInteger(deadline) || !reason) throw Error('请核对日期并填写依据')
      const updated = await request('notices/'+editing,'PATCH',{deadline,reason})
      $('deadline').close()
      if (current.id === editing) display(updated)
      await refresh()
    } catch (e) { $('deadline').querySelector('output').textContent = e.message }
    finally { submit.disabled = false }
  }
  bind($('remove'),'detail',async()=>{
    const id = current.id
    const info = await request('notices/'+id+'/deletion')
    if (id !== current.id || !$('detail').open) return
    preview = {id,...info}
    $('impact').textContent = '《'+info.title+'》含 '+info.messages+' 条原文、'+info.supplements+' 条补录、'+info.attachments+' 份附件。' +
      (info.task_title ? '关联待办「'+info.task_title+'」。' : '没有关联待办。')
    $('keep').hidden = !info.task_title
    $('discard').textContent = info.task_title ? '一并删除' : '确认删除'
    $('deletion').showModal()
  })
  async function remove(action) {
    const {id,token} = preview
    await request('notices/'+id,'DELETE',{action,token})
    $('deletion').close()
    $('detail').close()
    $('texts').replaceChildren()
    $('status').textContent = action === 'keep' ? '通知已删除，待办已保留。' : '已删除通知。'
    await refresh()
  }
  bind($('keep'),'deletion',()=>remove('keep'))
  bind($('discard'),'deletion',()=>remove(preview.task_title ? 'delete':'only'))
  return item => {
    current = item
    const a = item.analysis
    $('facts').replaceChildren()
    for (const [name,key] of [['办理事项','actions'],['适用对象','audience'],['材料线索','materials'],
      ['截止线索','deadlines'],['活动时间','events'],['办理入口','entrances']]) {
      const text = a[key].join('\n') || '未说明'
      $('facts').append(node('dt',name),node('dd',text.length > 250 ? text.slice(0,250)+'…' : text))
    }
    $('alertTime').textContent = a.conflict ? '有多条截止线索，请核对最新要求。' :
      a.correction ? '原文提到改期，请核对截止时间。' : ''
    $('dueText').textContent = '已确认截止 · ' + stamp(item.deadline)
    $('addTask').textContent = item.task ? '查看我的待办' : '加入待办'
    $('category').value = item.category
    $('history').hidden = !item.revisions.length
    const entries = $('history').querySelector('div')
    entries.replaceChildren()
    for (const r of item.revisions) {
      entries.append(node('p',stamp(r.old_deadline)+' → '+stamp(r.new_deadline)+' · '+r.reason))
    }
  }
}

