// Local development server. Only the fixed loopback API receives /api requests.
import http from 'node:http'
import {readFile} from 'node:fs/promises'

const port = Number(process.argv[2] ?? 5173)
const apiPort = Number(process.argv[3] ?? 8766)
if (![port, apiPort].every(n => Number.isInteger(n) && n >= 0 && n <= 65535)
    || !apiPort || port === apiPort) throw Error('请指定两个不同的本机端口')

const assets = new Map([
  ['/reminders.js','text/javascript'], ['/support.js','text/javascript'], ['/ai.js','text/javascript'],
  ['/actions.js','text/javascript'],
  ['/archive.js','text/javascript'],
  ['/index.html','text/html; charset=utf-8'], ['/style.css','text/css'],
  ['/app.js','text/javascript'], ['/api.js','text/javascript'], ['/logo.png','image/png']
])

const server = http.createServer(async (req, res) => {
  const local = '127.0.0.1:' + server.address().port
  if (req.headers.host !== local || (req.headers.origin && req.headers.origin !== 'http://' + local)) {
    res.writeHead(403).end()
    return
  }
  const path = req.url.split('?')[0]
  if (path.startsWith('/api/')) {
    const headers = {}
    for (const key of ['authorization','content-type','content-length','accept']) {
      if (req.headers[key]) headers[key] = req.headers[key]
    }
    const upstream = http.request({
      hostname: '127.0.0.1', port: apiPort, path: req.url, method: req.method, headers
    }, response => {
      res.writeHead(response.statusCode, response.headers)
      response.on('error', () => res.destroy())
      response.pipe(res)
    })
    upstream.on('error', () => {
      if (res.headersSent) return res.destroy()
      res.writeHead(502, {'Content-Type':'application/json; charset=utf-8'})
      res.end(JSON.stringify({detail:'无法连接知办后端，请检查 API 服务和端口。'}))
    })
    req.on('aborted', () => upstream.destroy())
    req.pipe(upstream)
    return
  }
  const file = path === '/' ? '/index.html' : path
  if (!assets.has(file) || !['GET','HEAD'].includes(req.method)) return res.writeHead(404).end()
  try {
    const bytes = await readFile(new URL('.' + file, import.meta.url))
    res.writeHead(200, {'Content-Type':assets.get(file), 'Cache-Control':'no-store'})
    res.end(bytes)
  } catch { res.writeHead(404).end() }
})
server.listen(port, '127.0.0.1', () => console.log('http://127.0.0.1:' + server.address().port))

