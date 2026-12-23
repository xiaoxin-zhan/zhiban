import {request,hasToken} from './api.js'

const $ = id => document.getElementById(id)
const active = new Set()
const stamp = ts => new Date((ts + 28800)*1000).toISOString().slice(0,16).replace('T',' ')
const label = m => m%1440===0 ? m/1440+'天' : m%60===0 ? m/60+'小时' : m+'分钟'
const enabled = () => 'Notification' in window && Notification.permission==='granted'
let busy = false, timer, lastTask

export function scheduleView(block, task, plan, reload) {
  if (!plan) return
  const notes = text => {
    const p = document.createElement('small')
    p.textContent = text
    block.append(p)
  }
  if (!task.completed_at) {
    if (!task.deadline) notes('请先在来源通知里确认截止时间，暂不提醒。')
    else if (task.deadline*1000<=Date.now()) notes('已逾期 · 已停止提前提醒')
    else {
      notes(plan.upcoming.length ? '下次提醒 · '+stamp(plan.upcoming[0]) :
        plan.minutes.length ? '没有未来的提醒节点' : '提醒已关闭')
      const details = document.createElement('details')
      details.className = 'plan'
      details.innerHTML = '<summary>设置提醒</summary><label>提前量（最多 8 个，用逗号分开）<input aria-label="提醒提前量" placeholder="3天，1天，2小时，30分钟"></label><small>留空关闭。仅安排未来时刻，按北京时间显示。</small><p></p><button>保存提醒</button><small role="status"></small>'
      const input = details.querySelector('input')
      input.value = plan.minutes.map(label).join('，')
      details.querySelector('p').textContent = plan.upcoming.map(stamp).join(' · ')
      const save = details.querySelector('button')
      save.onclick = async () => {
        save.disabled = true
        try {
          const minutes = input.value.trim() ? input.value.split(/[,，]/).map(value=>{
            const m = value.trim().match(/^(\d+)\s*(天|小时|分钟)$/)
            if (!m) throw Error('示例：1天，2小时，30分钟')
            return Number(m[1])*({'天':1440,'小时':60,'分钟':1})[m[2]]
          }) : []
          if (minutes.length>8 || minutes.some(m=>m<1 || m>525600))
            throw Error('最多 8 个提前量，每个在 1 分钟到 365 天之间')
          await request('tasks/'+task.id+'/reminders','PUT',{minutes})
          await reload()
          $('tasks').querySelector('output').textContent='提醒已更新'
        } catch(e) { details.lastElementChild.textContent=e.message }
        finally { save.disabled=false }
      }
      block.append(details)
    }
  }
  if (plan.history.length) {
    const history = document.createElement('details')
    history.innerHTML='<summary>最近提醒记录</summary>'
    for (const item of plan.history) {
      const line=document.createElement('small')
      line.textContent=stamp(item.sent_at)+' · '+(item.delivery==='desktop'?'桌面通知':'应用内')+
        ' · 计划 '+stamp(item.fire_at)+' · 尝试 '+item.attempts+' 次'
      history.append(line)
    }
    block.append(history)
  }
}

async function popup(event) {
  if (!enabled()) return 'inbox'
  return new Promise(resolve=>{
    const n = new Notification('知办 · 待办提醒',{
      tag:'zhiban-'+event.id+'-'+event.fire_at, body:'截止 '+stamp(event.deadline)+'，点击查看待办'
    })
    active.add(n)
    n.onclose=()=>active.delete(n)
    n.onclick=()=>{window.focus(); n.close(); openTask(event.task_id)}
    const timeout=setTimeout(()=>resolve('inbox'),6000)
    n.onshow=()=>{clearTimeout(timeout); resolve('desktop')}
    n.onerror=()=>{clearTimeout(timeout); active.delete(n); resolve('failed')}
  }).catch(()=>'failed')
}

function openTask(id) {
  if (!hasToken()) return
  if (document.querySelector('dialog[open]:not(#tasks)')) {
    $('alertLine').textContent='请先关闭当前窗口，再查看提醒'
    return
  }
  $('myTasks').dataset.focusTask=String(id)
  $('myTasks').click()
}

async function tick() {
  if (busy || !hasToken()) return
  busy=true
  try {
    const events=await request('reminders/claim','POST')
    $('reminderHealth').textContent=''
    await Promise.allSettled(events.map(async event=>{
      if (!hasToken()) return
      lastTask=event.task_id
      $('alertLine').hidden=false
      $('alertLine').textContent='待办即将截止 · '+stamp(event.deadline)+' · 查看待办'
      const channel=await popup(event)
      if (hasToken()) await request('reminders/report','POST',{lease:event.lease,channel})
    })).then(results=>{
      if(results.some(r=>r.status==='rejected')) $('reminderHealth').textContent='提醒回执失败，稍后重试'
    })
  } catch { $('reminderHealth').textContent='提醒暂不可用，请检查后端版本或网络' }
  finally { busy=false }
}

export function startReminders() {
  if (timer) return
  $('alertLine').onclick=()=>openTask(lastTask)
  const tray=$('traySwitch')
  let running=false
  function updateTray(data) {
    running=data.enabled
    tray.hidden=!data.available
    tray.textContent=running?'停止托盘提醒':'开启 Windows 托盘'
    status()
  }
  tray.onclick=async()=>{
    tray.disabled=true
    try { updateTray(await request('tray',running?'DELETE':'PUT')) }
    catch(e) { $('tasks').querySelector('output').textContent=e.message }
    finally { tray.disabled=false }
  }
  const check=()=>request('tray').then(updateTray).catch(()=>{tray.hidden=true})
  const button=$('enableDesktop')
  const status=()=>{
    button.hidden=running
    if (running) {
      $('notifyHint').textContent='托盘已开启，关页后请保持后端运行。退出登录或登录过期时停止。'
      return
    }
    button.textContent=enabled()?'桌面通知已授权':'开启桌面通知'
    button.disabled=enabled() || !('Notification' in window)
    $('notifyHint').textContent=enabled()?'保持登录并打开页面。系统勿扰可能隐藏横幅。':
      '当前使用应用内提醒。若授权受限，请在 Edge 或 Chrome 打开并允许通知。'
  }
  status()
  check()
  $('myTasks').addEventListener('click',check)
  if (/^#task-\d+$/.test(location.hash)) {
    const id=location.hash.slice(6)
    history.replaceState(null,'',location.pathname)
    openTask(id)
  }
  button.onclick=async()=>{try { await Notification.requestPermission() } finally { status() }}
  window.addEventListener('focus',()=>{status();tick()})
  document.addEventListener('visibilitychange',()=>{if(!document.hidden) tick()})
  window.addEventListener('pageshow',tick)
  window.addEventListener('pagehide',()=>{for(const n of active) n.close()})
  timer=setInterval(tick,30000)
  tick()
}
