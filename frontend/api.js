const key = 'zhiban.session'
export const hasToken = () => Boolean(sessionStorage.getItem(key))
export function setToken(token) {
  if (token) sessionStorage.setItem(key, token)
  else sessionStorage.removeItem(key)
}

export async function request(path, method = 'GET', data, signal) {
  const headers = {}
  const token = sessionStorage.getItem(key)
  if (token) headers.Authorization = 'Bearer ' + token
  if (data) headers['Content-Type'] = 'application/json'
  const response = await fetch('/api/' + path, {signal, method, headers, body: JSON.stringify(data)})
  if (response.status === 204) return
  if (response.ok && response.headers.get('Content-Type') === 'application/octet-stream') {
    return response.blob()
  }
  const result = await response.json()
  if (!response.ok) {
    if (response.status === 401 && token && path !== 'login') {
      window.dispatchEvent(new Event('expired'))
    }
    throw Error(result.detail || '操作失败，请重试')
  }
  return result
}

export function encodeFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(Error('读取失败，请重新选择文件'))
    reader.onload = () => resolve(reader.result.split(',')[1])
    reader.readAsDataURL(file)
  })
}

export async function fillAttachment(id, file, signal) {
  if (!file.size || file.size > 20 * 1024 * 1024) throw Error('请选择非空且不超过 20 MB 的文件')
  return request('attachments/'+id+'/content','PUT',{filename:file.name,encoded:await encodeFile(file)},signal)
}
