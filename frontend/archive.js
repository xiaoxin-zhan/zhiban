import {request, fillAttachment} from './api.js'

const $ = id => document.getElementById(id)
const node = (tag, text) => Object.assign(document.createElement(tag), {textContent:text})
const list = $('subscriptions')
const form = $('archiveForm')
const output = form.querySelector('output')
const watchers = new Map()
const pausedFolders = new Map()
let selected, refresh, subscriptions = []

async function read(file) {
  if (file.size > 16 * 1024 * 1024) throw Error('归档超过 16 MiB，请按完整消息行拆成多个文件')
  const jsonl = new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer())
  const lines = jsonl.split('\n').filter(line => line.trim())
  if (!lines.length) throw Error('归档为空')
  let first
  try { first = JSON.parse(lines[0]) } catch { throw Error('首行不是有效 JSON，请选择 messages.jsonl') }
  if (!first?.conv_id || !first.conversation) throw Error('缺少群编号或群名称')
  return {jsonl, count:lines.length, conv_id:first.conv_id, conversation:first.conversation}
}
function reset() {
  selected = null
  $('syncNow').disabled = true
  $('archiveFile').value = ''
  $('preview').textContent = '尚未选择归档'
}
function preview(data, folder) {
  selected = {...data, folder}
  $('preview').textContent = data.conversation + ' · ' + data.conv_id + ' · ' + data.count +
    ' 行 · ' + (folder ? '持续检查' : '单次导入')
  $('syncNow').disabled = false
  output.textContent = ''
}
let stopping=Promise.resolve()
function endPage(id) {
  stop(id)
  stopping=stopping.then(()=>request('page-monitor/'+id,'DELETE')).catch(()=>hint('未能保存停止状态，请重试'))
}
function stop(id) {
  const watch = watchers.get(id)
  if (watch) {clearInterval(watch.timer);watch.ctrl.abort()}
  watchers.delete(id)
}
function notify(text) {
  $('syncNote').textContent = text
  if ($('archive').open) output.textContent = text
}
function render() {
  showJobs()
  list.replaceChildren()
  for (const s of subscriptions) {
    const block = node('section','')
    const when = s.last_success_at ? new Date(s.last_success_at*1000).toLocaleString('zh-CN') : '暂无记录'
    const state = !s.enabled ? '已暂停' : watchers.has(s.id) ? '定时检查中' : '已启用 · 未监听目录'
    block.append(node('strong',s.conversation + ' · ' + s.dataset + ' · 订阅 #' + s.id),
      node('small',state + '　上次成功 ' + when))
    const save = async (enabled, mode) => {
      try {
        const changed = await request('subscriptions/'+s.id,'PATCH',{enabled,mode})
        if (!enabled) {
          const job = watchers.get(s.id)
          if (job) pausedFolders.set(s.id,job)
          stop(s.id)
        }
        Object.assign(s,changed)
        if (enabled && pausedFolders.has(s.id)) {
          const previous=pausedFolders.get(s.id)
          const data=await readFolder(previous.folder)
          await sync(s,{...data,folder:previous.folder})
          watch(s,previous.folder,previous.candidate,data.signature)
          pausedFolders.delete(s.id)
        }
        render()
        output.textContent = !enabled ? '已暂停，历史通知保留。' : watchers.has(s.id)
          ? '设置已更新，下一轮自动检查归档。' : '已启用，请选择归档同步。'
      } catch (e) { output.textContent = e.message }
    }
    const pause = node('button',s.enabled ? '暂停' : '恢复')
    pause.onclick = () => save(!s.enabled,s.mode)
    const mode = node('button',s.mode === 'mixed' ? '混合群 · 切为通知群' : '通知群 · 切为混合群')
    mode.onclick = () => save(s.enabled,s.mode === 'mixed' ? 'notice' : 'mixed')
    block.append(pause,mode)
    list.append(block)
  }
}
async function reload() {
  subscriptions = await request('subscriptions')
  for (const s of subscriptions) if (!s.enabled) stop(s.id)
  render()
}
async function loadAsset(folder, path) {
  const parts = path.split('/')
  if (parts.length < 2 || parts[0] !== 'assets' ||
      parts.some(p => !p || p === '.' || p === '..' || /[:\\]/.test(p)) ||
      !/\.(jpe?g|png|pdf|docx|xlsx)$/i.test(path)) throw Error('归档文件路径或格式不支持')
  let dir = folder
  for (const name of parts.slice(0,-1)) dir = await dir.getDirectoryHandle(name)
  return (await dir.getFileHandle(parts.at(-1))).getFile()
}
async function sync(s, data, signal) {
  const result = await request('subscriptions/'+s.id+'/sync','POST',{dataset:s.dataset,jsonl:data.jsonl,live:Boolean(data.folder)},signal)
  let filled = 0
  if (data.folder) {
    for (const slot of result.pending) {
      try {
        signal?.throwIfAborted()
        const file = await loadAsset(data.folder,slot.path)
        await fillAttachment(slot.id,file,signal)
        filled++
      } catch {
        signal?.throwIfAborted()
        // Keep the missing slot. The next snapshot can retry it independently.
      }
    }
  }
  signal?.throwIfAborted()
  notify(s.conversation + ' · 新增 ' + result.created + ' · 重复 ' + result.duplicates +
    ' · 过滤 ' + result.filtered +
    (result.merged ? ' · 其中合并 ' + result.merged : '') +
    (filled ? ' · 补齐附件 ' + filled : '') +
    (result.missing > filled ? ' · 缺失附件 ' + (result.missing-filled) : '') +
    (result.changed ? ' · 同编号有变化，保留原文 ' + result.changed : ''))
  await Promise.all([result.created || filled ? refresh() : null,reload()])
  return {created:result.created,pending:result.pending.length>filled}
}
async function readFolder(folder, signature) {
  const handle=await folder.getFileHandle('messages.jsonl')
  const file=await handle.getFile()
  const next=file.lastModified+':'+file.size
  if(signature===next) return null
  return {...await read(file),signature:next}
}
function watch(s,folder,candidate=null,signature=null,pending=false) {
  stop(s.id)
  const ctrl=new AbortController()
  const job={busy:false,folder,s,ctrl,candidate,signature,pending,retryAt:Date.now()+30000,status:'已同步 · '+clock(),error:false}
  watchers.set(s.id,job)
  job.tick=async()=>{
    if(job.busy || ctrl.signal.aborted) return
    job.busy=true
    try {
      if(candidate && await readName(folder)!==candidate.name) {
        stop(s.id)
        candidate.box.checked=false
        render()
        hint('群名称已变化，请重新核对归档目录。')
        return
      }
      ctrl.signal.throwIfAborted()
      const retry=job.pending && Date.now()>=job.retryAt
      const data=await readFolder(folder,retry?null:job.signature)
      ctrl.signal.throwIfAborted()
      if(data) {
        if(data.conv_id!==s.conv_id) {
          stop(s.id)
          if(candidate) candidate.box.checked=false
          render()
          hint(s.conversation+' · 群编号已变化，已停止监听。')
          return
        }
        const result=await sync(s,{...data,folder},ctrl.signal)
        ctrl.signal.throwIfAborted()
        job.signature=data.signature
        job.pending=result.pending
        job.retryAt=Date.now()+30000
        job.last=' · 最近同步新增 '+result.created+' 条'
      }
      job.error=false
      job.status='上次检查 '+clock()+(job.last||'')
    } catch(e) {
      if(ctrl.signal.aborted) return
      job.status='检查失败 · '+e.message
      job.error=true
      notify(s.conversation+' · '+job.status)
      await reload().catch(()=>{})
    } finally {
      job.busy=false
      if(!ctrl.signal.aborted) showJobs()
    }
  }
  job.timer=setInterval(job.tick,3000)
  render()
}

const catalog = []
const starting = new Set()
let generation = 0
const hint = text => { $('watchHint').textContent=text }
const clock = () => new Date().toLocaleTimeString('zh-CN',{hour12:false})

async function readName(folder) {
  const file=await (await folder.getFileHandle('status.json')).getFile()
  if(file.size>256*1024) throw Error('群信息过大')
  const name=JSON.parse(await file.text()).group
  if(typeof name!=='string' || !name.trim() || name.length>256) throw Error('缺少群名')
  return name.trim()
}

async function discover(root) {
  // Do not open messages or assets when listing unselected conversations.
  const groups=[]
  async function inspect(folder,path) {
    try { groups.push({folder,path,name:await readName(folder)}) }
    catch { /* Non-archive directories have no usable status file. */ }
  }
  await inspect(root,root.name)
  for await(const [name,dir] of root.entries()) {
    if(dir.kind!=='directory' || name==='assets') continue
    if(name==='conversations') {
      for await(const [key,child] of dir.entries()) {
        if(child.kind==='directory') await inspect(child,name+'/'+key)
      }
    } else await inspect(dir,name)
  }
  return groups.sort((a,b)=>a.name.localeCompare(b.name,'zh-CN'))
}

function choices() {
  const filter=$('groupSearch').value.trim().toLowerCase()
  $('pickRoot').disabled=starting.size>0
  $('pickFolder').disabled=starting.size>0
  $('pickFile').disabled=starting.size>0
  for(const c of catalog) c.box.disabled=starting.size>0
  const chosen=catalog.filter(c=>c.box.checked)
  for(const c of catalog) c.label.hidden=!c.name.toLowerCase().includes(filter)
  $('choiceCount').textContent='已选 '+chosen.length+' / '+catalog.length+' · 应用后替换本页全部监听（含搜索隐藏项）'
  $('applyGroups').disabled=!chosen.length || starting.size>0
}

function cancelAll() {
  generation++
  for(const ctrl of starting) ctrl.abort()
  starting.clear()
  for(const id of [...watchers.keys()]) stop(id)
  pausedFolders.clear()
  for(const c of catalog) c.box.checked=false
  render()
}

function showJobs() {
  const count=watchers.size
  $('watchBadge').hidden=!count
  $('watchBadge').textContent='归档监听 · '+count+' 个群'+([...watchers.values()].some(j=>j.error)?' · 有异常':'')
  $('stopGroups').hidden=!count && !starting.size && !pausedFolders.size
  const target=$('watchState')
  target.replaceChildren()
  for(const [id,job] of watchers) {
    const row=node('section','')
    const end=node('button','停止监听')
    end.type='button'
    end.disabled=starting.size>0
    end.onclick=()=>{
      endPage(id)
      if(job.candidate) job.candidate.box.checked=false
      render()
      hint('已停止该群，保留历史记录。')
    }
    row.append(node('strong',job.s.conversation),node('small',job.status),end)
    target.append(row)
  }
  choices()
}

async function applySelection() {
  const selectedGroups=catalog.filter(c=>c.box.checked)
  const dataset=form.elements.dataset.value.trim()
  const mode=form.elements.mode.value
  if(!dataset || !selectedGroups.length) {hint('请填写归档来源并勾选群聊。');return}
  cancelAll()
  reset()
  const run=generation
  const ctrl=new AbortController()
  starting.add(ctrl)
  for(const c of selectedGroups) c.box.checked=true
  showJobs()
  hint('正在核对已选群归属…')
  const failures=[]
  try {
    for(const c of selectedGroups) {
      if(run!==generation) return
      if(!c.box.checked) continue
      try {
        await stopping
        if(await readName(c.folder)!==c.name) throw Error('群信息变化，请重新选择目录')
        ctrl.signal.throwIfAborted()
        const data=await readFolder(c.folder)
        ctrl.signal.throwIfAborted()
        if(typeof data.conv_id!=='string' || typeof data.conversation!=='string' || !data.conv_id.startsWith('R:') || data.conversation.trim()!==c.name)
          throw Error('群名或群编号不符，已跳过')
        const s=await request('subscriptions','POST',{dataset,mode,conv_id:data.conv_id,conversation:c.name},ctrl.signal)
        ctrl.signal.throwIfAborted()
        if(!s.enabled) throw Error('订阅已暂停，请先恢复')
        if(watchers.has(s.id)) throw Error('该群已在监听')
        const initial=await sync(s,{...data,folder:c.folder},ctrl.signal)
        ctrl.signal.throwIfAborted()
        watch(s,c.folder,c,data.signature,initial.pending)
      } catch(e) {
        if(run!==generation) return
        c.box.checked=false
        failures.push(c.name+' · '+e.message)
      }
    }
  } finally {
    starting.delete(ctrl)
    if(run===generation) {
      hint(failures.join(' / ') || '只检查已选归档，归档未更新时不会收到新消息。')
      showJobs()
    }
  }
}

function setupPicker() {
  $('watchBadge').onclick=()=>$('groups').click()
  $('stopGroups').onclick=()=>{for(const id of [...watchers.keys()]) endPage(id);cancelAll(); hint('本页监听已全部停止。')}
  $('groupSearch').oninput=choices
  $('applyGroups').onclick=applySelection
  $('pickRoot').onclick=async()=>{
    if(!window.showDirectoryPicker) {hint('请用 Edge 或 Chrome 打开本机页面并选择目录。');return}
    try {
      const root=await window.showDirectoryPicker({mode:'read'})
      const groups=await discover(root)
      if(!groups.length) {hint('未找到群信息，请选择包含 status.json 的群归档根目录。');return}
      for(const id of [...watchers.keys()]) endPage(id)
      cancelAll()
      catalog.length=0
      $('groupOptions').replaceChildren()
      $('groupSearch').value=''
      for(const c of groups) {
        const label=node('label',''),box=document.createElement('input')
        box.type='checkbox'
        box.setAttribute('aria-label',c.name)
        const info=node('span',c.name)
        info.append(node('small',c.path))
        label.append(box,info)
        $('groupOptions').append(label)
        Object.assign(c,{label,box})
        catalog.push(c)
        box.onchange=()=>{
          if(!box.checked) {
            for(const [id,job] of watchers) if(job.candidate===c) endPage(id)
            for(const [id,job] of pausedFolders) if(job.candidate===c) pausedFolders.delete(id)
          }
          render()
        }
      }
      $('catalog').hidden=!groups.length
      choices()
      hint(groups.length?'仅列出有群信息的归档。确认时会校验群编号。':'未找到群信息，请选择含群归档的 export 目录。')
    } catch(e) { if(e.name!=='AbortError') hint('无法读取目录，请检查访问权限。') }
  }
  window.addEventListener('pagehide',cancelAll)
  window.addEventListener('expired',cancelAll)
  window.addEventListener('focus',()=>{for(const job of watchers.values()) job.tick()})
}

export function setupArchive(refreshNotices) {
  refresh = refreshNotices
  setupPicker()
  setupBackground()
  $('groups').onclick = async () => {
    $('archive').showModal()
    try { await reload() } catch (e) { output.textContent = e.message }
  }
  $('archive').addEventListener('close',()=>{
    reset()
    delete form.dataset.retryId
  })
  $('pickFile').onclick = () => { reset(); $('archiveFile').click() }
  $('archiveFile').onchange = async () => {
    try {
      const file = $('archiveFile').files[0]
      if (file) preview(await read(file),null)
    } catch (e) { reset(); output.textContent = e.message }
  }
  $('pickFolder').hidden = !window.showDirectoryPicker
  $('pickFolder').onclick = async () => {
    reset()
    try {
      const folder = await window.showDirectoryPicker({mode:'read'})
      preview(await readFolder(folder),folder)
    } catch (e) {
      if (e.name !== 'AbortError') output.textContent = '读取失败，请选择包含 messages.jsonl 的单群目录。'
    }
  }
  form.onsubmit = async event => {
    event.preventDefault()
    const data = selected
    if (!data) return
    $('syncNow').disabled = true
    try {
      const currentRun=generation
      await stopping
      const dataset = form.elements.dataset.value.trim()
      const mode = form.elements.mode.value
      if (form.dataset.retryId) {
        const target=subscriptions.find(s=>String(s.id)===form.dataset.retryId)
        if (!target || target.conv_id!==data.conv_id || target.dataset!==dataset)
          throw Error('本次重试限定原订阅，请选择对应的归档，或关闭窗口后重新导入。')
      }
      const s = await request('subscriptions','POST',{
        dataset,mode,conv_id:data.conv_id,conversation:data.conversation
      })
      if (!s.enabled) throw Error('该群已暂停，请先恢复')
      if (s.mode !== mode) throw Error('模式与已有订阅不一致，请先在上方切换或修改下方选项')
      await sync(s,data)
      delete form.dataset.retryId
      if (data.folder && generation===currentRun) watch(s,data.folder)
      if (selected===data) reset()
    } catch (e) {
      output.textContent = e.message
      await reload().catch(()=>{})
    } finally { $('syncNow').disabled = !selected }
  }
}

function setupBackground() {
  const panel=$('backgroundGroups'), note=$('nativeHint')
  let last='',busy=false
  const stamp=ts=>ts?new Date(ts*1000).toLocaleString('zh-CN'):'等待更新'
  async function update() {
    if(busy) return
    busy=true
    try {
      const groups=await request('monitor')
      panel.hidden=false
      const key=JSON.stringify(groups.map(g=>[g.id,g.updates,g.started_at]))
      if(key!==last && (last || groups.length)) await refresh()
      last=key
      const rows=$('nativeRows')
      rows.replaceChildren()
      for(const group of groups) {
        const block=node('section','')
        const end=node('button','停止后台监听')
        end.onclick=async()=>{
          end.disabled=true
          try {
            await request('monitor/'+group.id,'DELETE')
            note.textContent='已停止，重新开启将从新起点开始。'
            await update()
          } catch(e) {note.textContent=e.message;end.disabled=false}
        }
        const warn=!group.error && group.modified && Date.now()/1000-group.modified>300
        block.append(node('strong',group.name+' · '+group.state),
          node('small','本地 JSONL 归档 · 监听起点 '+stamp(group.started_at)),
          node('small','上次检查 '+stamp(group.checked)),
          node('small','最近通过校验的文件修改时间 '+stamp(group.modified)),
          node('small','本次监听已收 '+(group.received||0)+' 条消息 · '+
            (group.last_received_at?'最近接收 '+stamp(group.last_received_at):'暂无接收时间')))
        if(group.error) block.append(node('small',group.error+'。后台将自动重试。'))
        else if(warn) block.append(node('small','文件已超过 5 分钟未更新。若群里有新消息，请检查上游是否仍在导出。'))
        block.append(end)
        rows.append(block)
      }
      $('backgroundBadge').hidden=!groups.length
      $('backgroundBadge').textContent='后台归档 · '+groups.length+' 个群'+(groups.some(g=>g.error)?' · 同步异常':groups.some(g=>!g.checked)?' · 待检查':'')
    } catch(e) {
      if(panel.hidden) hint('后台监听需要新版服务，请停止旧服务并重新运行 start.ps1。')
      else note.textContent='后台状态获取失败，正在重试'
    } finally {busy=false}
  }
  $('backgroundBadge').onclick=()=>$('groups').click()
  $('nativePick').onclick=async()=>{
    $('nativePick').disabled=true
    note.textContent='请在 Windows 窗口选择授权目录'
    const choices=$('nativeChoices')
    choices.replaceChildren()
    try {
      const groups=await request('monitor/pick','POST')
      note.textContent=groups.length?'点击需要的群开启监听，未选群不读取消息。':'未选择目录或没有可用归档'
      for(const group of groups) {
        const start=node('button','开启 · '+group.name+'（'+group.label+'）')
        start.onclick=async()=>{
          start.disabled=true
          try {
            const result=await request('monitor','POST',{token:group.token,
              dataset:form.elements.dataset.value.trim(),mode:form.elements.mode.value})
            note.textContent='监听起点 '+stamp(result.started_at)+' · 已跳过起点前的历史消息'
            start.remove()
            await update()
          } catch(e) {note.textContent=e.message;start.disabled=false}
        }
        choices.append(start)
      }
    } catch(e) {note.textContent=e.message}
    finally {$('nativePick').disabled=false}
  }
  window.addEventListener('monitor-login',()=>{
    update()
    setInterval(update,3000)
  },{once:true})
}
