/**
 * dsh-req-switcher — host half.
 *
 * Serves the requirement list that the right-sidebar tab renders, creates a new
 * requirement skeleton (req-mgmt layout), and persists two pieces of per-user
 * configuration:
 *
 *   - the requirement root to use for a project (default `<project>/reqs`),
 *   - the working directory to open for one requirement (default the project).
 *
 * Nothing here talks to a Session: opening a requirement is a client action
 * (workspace registration + a new Session), so this half only reads and writes
 * files that live under the requirement root.
 *
 * @module dsh-req-switcher/host
 */

import { existsSync } from 'node:fs'
import { mkdir, readdir, readFile, rename, stat, writeFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import { basename, dirname, extname, isAbsolute, join, resolve } from 'node:path'

export const name = 'req-switcher'

/** The web server must exist before routes can be claimed. */
export const inject = ['webServer']

const ROUTE = '/api/req-switcher'
const MAX_BODY = 256 * 1024
const ID_PATTERN = /^(\d{3,6})(?:[-_\s]+(.*))?$/
const STATUS_IDLE = '—'

/* ------------------------------------------------------------------ store -- */

/**
 * One small JSON file under the DSH home directory holds both maps. Writes are
 * atomic (temp file + rename) and serialized through one promise chain so two
 * panel clicks never interleave.
 */
function createStore(log) {
  const home = process.env.DSH_HOME || join(homedir(), '.dsh')
  const file = join(home, 'req-switcher', 'state.json')
  let cache
  let queue = Promise.resolve()

  const empty = () => ({ reqsRoots: {}, workdirs: {}, bindings: {}, lastProject: '' })

  const read = () => {
    cache ??= readFile(file, 'utf8')
      .then((text) => {
        const parsed = text.trim() ? JSON.parse(text) : {}
        return {
          reqsRoots: objectOf(parsed.reqsRoots),
          workdirs: objectOf(parsed.workdirs),
          // A requirement bound to a Bot: `{ [reqPath]: botId }`. The panel uses
          // it to pick which Bot's working directory a click should move.
          bindings: objectOf(parsed.bindings),
          lastProject: typeof parsed.lastProject === 'string' ? parsed.lastProject : '',
        }
      })
      .catch((error) => {
        if (error?.code !== 'ENOENT') log('warn', 'could not read state; starting empty', { error: String(error?.message ?? error), file })
        return empty()
      })
    return cache
  }

  const write = (next) => {
    queue = queue.then(async () => {
      await mkdir(dirname(file), { recursive: true })
      const temporary = `${file}.${process.pid}.tmp`
      await writeFile(temporary, JSON.stringify(next, null, 2), { encoding: 'utf8', mode: 0o600 })
      await rename(temporary, file)
    })
    return queue
  }

  return {
    file,
    async load() {
      return await read()
    },
    async update(mutate) {
      const state = await read()
      const next = mutate({
        reqsRoots: { ...state.reqsRoots },
        workdirs: { ...state.workdirs },
        bindings: { ...state.bindings },
        lastProject: state.lastProject,
      })
      cache = Promise.resolve(next)
      await write(next)
      return next
    },
  }
}

const objectOf = (value) => (value && typeof value === 'object' && !Array.isArray(value) ? { ...value } : {})

/* ------------------------------------------------------------- filesystem -- */

const isDirectory = async (path) => {
  if (!path) return false
  try {
    return (await stat(path)).isDirectory()
  } catch {
    return false
  }
}

const isFile = async (path) => {
  if (!path) return false
  try {
    return (await stat(path)).isFile()
  } catch {
    return false
  }
}

/** Read a text file, or return undefined when it does not exist. */
async function readText(path) {
  try {
    return await readFile(path, 'utf8')
  } catch {
    return undefined
  }
}

/**
 * Resolve the requirement root for a project: the saved override when it still
 * exists, otherwise `<project>/reqs`, or the project itself when the project
 * keeps its requirements at the top level.
 */
async function resolveReqsRoot(state, project) {
  const override = project ? state.reqsRoots[project] : undefined
  if (override && (await isDirectory(override))) return { root: override, source: 'override' }
  if (override) return { root: override, source: 'override-missing' }
  if (!project) return { root: '', source: 'none' }
  const nested = join(project, 'reqs')
  if (await isDirectory(nested)) return { root: nested, source: 'default' }
  if (await isFile(join(project, 'REQS-INDEX.md'))) return { root: project, source: 'default-flat' }
  return { root: nested, source: 'default-missing' }
}

/* ------------------------------------------------------------------ index -- */

/**
 * Parse `REQS-INDEX.md` into `id -> { title, status, branch, updated }`.
 * Unknown or malformed tables simply contribute nothing.
 */
function parseIndex(text) {
  const rows = new Map()
  if (!text) return rows
  for (const line of text.split(/\r?\n/)) {
    const trimmed = line.trim()
    if (!trimmed.startsWith('|')) continue
    const cells = trimmed.slice(1, trimmed.endsWith('|') ? -1 : undefined).split('|').map((cell) => cell.trim())
    if (cells.length < 2) continue
    const id = cells[0]
    if (!/^\d{3,6}$/.test(id)) continue
    rows.set(id.padStart(4, '0'), {
      title: cells[1] ?? '',
      status: cells[3] ?? '',
      branch: cells[4] ?? '',
      updated: cells[5] ?? '',
    })
  }
  return rows
}

/* ----------------------------------------------------------- requirement -- */

/** Title from the REQS.md heading, then the index, then the directory slug. */
function titleFromReqs(text) {
  if (!text) return undefined
  const firstLine = text.split(/\r?\n/, 1)[0] ?? ''
  const labelled = firstLine.match(/标题[:：]\s*(.+?)\s*[）)]?\s*$/)
  if (labelled) {
    const title = labelled[1].replace(/^[<《]|[>》]$/g, '').trim()
    if (title) return title
  }
  const heading = text.match(/^#\s+(.+)$/m)
  if (heading) {
    const title = heading[1].replace(/^REQS\.md\s*[—–-]\s*/i, '').trim()
    if (title) return title
  }
  return undefined
}

/** Count delivery checkboxes so the panel can show coarse progress. */
function todoProgress(text) {
  if (!text) return { done: 0, total: 0 }
  const boxes = text.match(/^\s*- \[[ xX]\]/gm) ?? []
  const done = boxes.filter((box) => /\[[xX]\]/.test(box)).length
  return { done, total: boxes.length }
}

const slugOf = (name, id) => {
  const match = name.match(ID_PATTERN)
  return match?.[2] ? match[2] : name.replace(/^\d+[-_\s]*/, '')
}

/**
 * Describe one requirement directory (or a single requirement file).
 * @param entry - directory name or file name.
 * @param root - requirement root.
 * @param index - parsed index rows.
 * @param state - persisted configuration.
 * @param project - project directory the panel is scoped to.
 */
async function describeReq(entry, root, index, state, project) {
  const path = join(root, entry)
  const fileKind = extname(entry).toLowerCase() === '.md'
  const idMatch = entry.match(ID_PATTERN)
  const id = (idMatch?.[1] ?? '').padStart(4, '0')
  const slug = slugOf(entry, id)
  const indexed = index.get(id)

  if (fileKind) {
    const text = await readText(path)
    const info = await stat(path).catch(() => undefined)
    return {
      id,
      slug,
      name: entry,
      kind: 'file',
      path,
      title: indexed?.title || titleFromReqs(text) || slug,
      status: indexed?.status || STATUS_IDLE,
      branch: indexed?.branch ?? '',
      updated: indexed?.updated ?? '',
      mtime: info?.mtime?.toISOString?.() ?? '',
      files: { reqs: true, plan: false, todo: false, done: false },
      todo: todoProgress(text),
      workdir: state.workdirs[path] ?? '',
      workdirIsDefault: !state.workdirs[path],
      defaultWorkdir: project || '',
      boundBotId: state.bindings[path] ?? '',
    }
  }

  const [reqsText, planText, todoText, doneText] = await Promise.all([
    readText(join(path, 'REQS.md')),
    readText(join(path, 'PLAN.md')),
    readText(join(path, 'TODO.md')),
    readText(join(path, 'DONE.md')),
  ])
  const info = await stat(path).catch(() => undefined)

  return {
    id,
    slug,
    name: entry,
    kind: 'dir',
    path,
    title: indexed?.title || titleFromReqs(reqsText) || slug,
    status: indexed?.status || STATUS_IDLE,
    branch: indexed?.branch ?? '',
    updated: indexed?.updated ?? '',
    mtime: info?.mtime?.toISOString?.() ?? '',
    files: { reqs: reqsText !== undefined, plan: planText !== undefined, todo: todoText !== undefined, done: doneText !== undefined },
    todo: todoProgress(todoText),
    workdir: state.workdirs[path] ?? '',
    workdirIsDefault: !state.workdirs[path],
    // One requirement = one directory = one Session: a requirement opens on its
    // own directory unless the user pointed it somewhere else.
    defaultWorkdir: path,
    boundBotId: state.bindings[path] ?? '',
  }
}

/** Full panel snapshot for one project. */
async function loadState(store, project) {
  const state = await store.load()
  const { root, source } = await resolveReqsRoot(state, project)

  // The index may live in the requirement root or at the project root; prefer
  // the requirement root and fall back to the project.
  const rootIndexPath = root ? join(root, 'REQS-INDEX.md') : ''
  const projectIndexPath = project ? join(project, 'REQS-INDEX.md') : ''
  let indexPath = ''
  if (rootIndexPath && (await isFile(rootIndexPath))) indexPath = rootIndexPath
  else if (projectIndexPath && (await isFile(projectIndexPath))) indexPath = projectIndexPath
  const index = parseIndex(indexPath ? await readText(indexPath) : undefined)

  let entries = []
  if (root && (await isDirectory(root))) {
    entries = (await readdir(root, { withFileTypes: true }))
      .filter((entry) => ID_PATTERN.test(entry.name) && (entry.isDirectory() || (entry.isFile() && extname(entry.name).toLowerCase() === '.md')))
      .map((entry) => entry.name)
  }

  const reqs = []
  for (const entry of entries.sort()) {
    reqs.push(await describeReq(entry, root, index, state, project))
  }
  reqs.sort((a, b) => a.id.localeCompare(b.id))

  return {
    project,
    reqsRoot: root,
    reqsRootSource: source,
    reqsRootExists: root ? await isDirectory(root) : false,
    reqsRootOverride: project ? state.reqsRoots[project] ?? '' : '',
    workdirDefault: project,
    indexPath,
    indexExists: Boolean(indexPath),
    reqs,
  }
}

/* ----------------------------------------------------------------- create -- */

const SAFE = /[\\/:*?"<>|\u0000-\u001f]/g

/** Directory-safe slug: ASCII kebab when possible, readable title otherwise. */
function slugify(title) {
  const ascii = title
    .normalize('NFKD')
    .replace(/[^\x00-\x7F]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
  if (ascii.length >= 2) return ascii.slice(0, 48)
  return title
    .trim()
    .replace(/\s+/g, '-')
    .replace(SAFE, '')
    .replace(/-+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 24) || 'req'
}

const today = () => new Date().toISOString().slice(0, 10)

const reqsTemplate = ({ id, title, date }) => `# REQS.md — 需求基线（需求 ID：${id}，标题：${title}）

> 本文件遵循「需求只追加、不覆盖」ADR 模式（决策 #1）。
> **顶部「当前生效基线」只存最新版本**；所有历史变更追加在下方「变更记录」，禁止静默覆盖。

---

## 当前生效基线（版本：v1，更新：${date}）

### 目标
<!-- 一句话说明本需求要达成什么 -->

### 需求点
- 

### 验收标准
- [ ] 

### 关联代码分支（仅记录）
main

---

## 变更记录（只追加，禁止覆盖）

### 变更 1 ｜ ${date} ｜ ${'req-switcher'}
- **改成什么**: 初始版本（待填）
- **为什么**: 新建需求
- **影响**: 无
- **变更前基线**: 无
- **变更后基线**: v1
- **被取代**: 无（初始版本）
`

const todoTemplate = ({ id, title }) => `# TODO.md — 交付/阶段状态（需求：${id} ${title}）

> 大需求按交付阶段推进，临时小需求单阶段即可。
> 细粒度实现步骤、文件改动和验证命令只在同目录 \`PLAN.md\` 中，由 writing-plans 维护；本文件不得复制这些步骤。
> 一个交付项的 PLAN.md 步骤及验证全部通过后，才勾 \`- [x]\`；全部完成后把结果追加到 DONE.md。

## 阶段 1：<交付阶段名>
- [ ] <可验收的交付结果；详见 PLAN.md 的对应步骤>
`

const doneTemplate = ({ id, title }) => `# DONE.md — 完成日志（需求：${id} ${title}）

> 只追加，最新在上。记录做了什么、为什么、改了哪些文件（决策 #1）。
`

const indexTemplate = () => `# REQS-INDEX.md — 需求索引

> 项目级索引，列出所有需求、状态与关联代码分支（仅记录）。
> 会话开始先读本文件，定位"本次做哪个需求"（决策 #2：多需求切分 + 上下文隔离）。

## 当前需求

| ID | 标题 | 类型 | 状态 | 关联代码分支（仅记录） | 更新时间 |
|----|------|------|------|----------|----------|
`

/**
 * Append one row to the index table, creating the file when absent. The row is
 * inserted after the last requirement row so the table stays contiguous.
 */
function appendIndexRow(text, row) {
  const lines = text.split(/\r?\n/)
  let insertAt = -1
  for (let index = 0; index < lines.length; index += 1) {
    const cells = lines[index].trim()
    if (!cells.startsWith('|')) continue
    if (/^\|\s*\d{3,6}\s*\|/.test(cells)) insertAt = index
  }
  if (insertAt < 0) {
    for (let index = 0; index < lines.length; index += 1) {
      if (/^\|[\s:|-]+\|$/.test(lines[index].trim())) insertAt = index
    }
  }
  if (insertAt < 0) {
    const body = text.endsWith('\n') ? text : `${text}\n`
    return `${body}${row}\n`
  }
  lines.splice(insertAt + 1, 0, row)
  return lines.join('\n')
}

async function createReq(store, { project, root, title, type }) {
  const clean = String(title ?? '').trim()
  if (!clean) throw new Error('需求标题不能为空。')
  const targetRoot = String(root ?? '').trim()
  if (!targetRoot || !isAbsolute(targetRoot)) throw new Error('需求根目录必须是绝对路径。')

  await mkdir(targetRoot, { recursive: true })

  const names = await readdir(targetRoot).catch(() => [])
  const used = names
    .map((entry) => entry.match(ID_PATTERN)?.[1])
    .filter(Boolean)
    .map((value) => Number(value))
  const nextId = String((used.length ? Math.max(...used) : 0) + 1).padStart(4, '0')

  let directory = `${nextId}-${slugify(clean)}`
  for (let suffix = 2; existsSync(join(targetRoot, directory)); suffix += 1) {
    directory = `${nextId}-${slugify(clean)}-${suffix}`
  }
  const path = join(targetRoot, directory)
  await mkdir(path, { recursive: false })

  const date = today()
  const vars = { id: nextId, title: clean, date }
  await Promise.all([
    writeFile(join(path, 'REQS.md'), reqsTemplate(vars), 'utf8'),
    writeFile(join(path, 'TODO.md'), todoTemplate(vars), 'utf8'),
    writeFile(join(path, 'DONE.md'), doneTemplate(vars), 'utf8'),
  ])

  const indexPath = join(targetRoot, 'REQS-INDEX.md')
  const existing = (await readText(indexPath)) ?? indexTemplate()
  const kind = String(type ?? '').trim() || '临时小需求'
  const row = `| ${nextId} | ${clean.replace(/\|/g, '\\|')} | ${kind} | 🔄 进行中 | main | ${date} |`
  await writeFile(indexPath, appendIndexRow(existing, row), 'utf8')

  return { id: nextId, path, directory, indexPath, project }
}

/* ------------------------------------------------------------------ routes -- */

const sendJson = (res, status, value) => {
  res.statusCode = status
  res.setHeader('content-type', 'application/json; charset=utf-8')
  res.setHeader('cache-control', 'no-store')
  res.end(JSON.stringify(value))
}

const readBody = (req) =>
  new Promise((resolveBody, rejectBody) => {
    let size = 0
    const chunks = []
    req.on('data', (chunk) => {
      size += chunk.length
      if (size > MAX_BODY) {
        rejectBody(new Error('Request body is too large.'))
        req.destroy()
        return
      }
      chunks.push(chunk)
    })
    req.on('end', () => resolveBody(Buffer.concat(chunks).toString('utf8')))
    req.on('error', rejectBody)
  })

/** Normalize a project path supplied by the panel. */
const normalizeProject = (value) => {
  const text = String(value ?? '').trim()
  if (!text || !isAbsolute(text)) return ''
  return resolve(text)
}

/**
 * Register the JSON route family and the per-project state.
 * @param ctx - plugin context.
 */
export function apply(ctx) {
  const log = (level, message, detail) => {
    const line = `[req-switcher] ${message}`
    if (level === 'error') console.error(line, detail ?? '')
    else if (level === 'warn') console.warn(line, detail ?? '')
  }
  const store = createStore(log)
  const logInfo = (message, detail) => log('info', message, detail)

  const api = {
    /**
     * Resolve the project directory the panel works on. The floating window has
     * no Session scope of its own, so it passes whatever it inferred; the
     * saved project wins when nothing better is known, and the Host default is
     * the last resort.
     */
    async project({ sessionId, cwd }) {
      const fromClient = String(cwd ?? '').trim()
      const state = await store.load()
      try {
        const session = sessionId ? ctx.get?.('sessions')?.get?.(sessionId) : undefined
        if (session) {
          const resolved = ctx.get?.('workingDirectory')?.get?.(session) ?? session.header?.cwd
          if (resolved) return { project: resolve(String(resolved)), source: 'session' }
        }
      } catch (error) {
        log('warn', 'project resolution failed', { error: String(error?.message ?? error) })
      }
      if (fromClient && isAbsolute(fromClient)) return { project: resolve(fromClient), source: 'client' }
      if (state.lastProject && isAbsolute(state.lastProject) && (await isDirectory(state.lastProject))) {
        return { project: state.lastProject, source: 'saved' }
      }
      try {
        const fallback = ctx.get?.('workingDirectory')?.defaultDirectory
        if (fallback) return { project: resolve(String(fallback)), source: 'default' }
      } catch {
        /* ignore and fall through */
      }
      return { project: process.cwd(), source: 'process' }
    },

    /** Remember the project the floating window is working on. */
    async setProject({ project }) {
      const normalized = normalizeProject(project)
      if (!normalized) throw new Error('缺少项目路径，无法保存。')
      if (!(await isDirectory(normalized))) throw new Error(`目录不存在：${normalized}`)
      await store.update((next) => {
        next.lastProject = normalized
        return next
      })
      return { project: normalized }
    },

    async state({ project }) {
      const normalized = normalizeProject(project)
      return await loadState(store, normalized)
    },

    async setReqsRoot({ project, root }) {
      const normalized = normalizeProject(project)
      if (!normalized) throw new Error('缺少项目路径，无法保存需求根目录。')
      const text = String(root ?? '').trim()
      if (text && !isAbsolute(text)) throw new Error('需求根目录必须是绝对路径。')
      if (text && !(await isDirectory(text))) throw new Error(`目录不存在：${text}`)
      await store.update((state) => {
        if (text) state.reqsRoots[normalized] = resolve(text)
        else delete state.reqsRoots[normalized]
        return state
      })
      logInfo('requirement root changed', { project: normalized, root: text })
      return await loadState(store, normalized)
    },

    async setWorkdir({ reqPath, workdir }) {
      const target = String(reqPath ?? '').trim()
      if (!target || !isAbsolute(target)) throw new Error('缺少需求路径，无法保存工作路径。')
      const text = String(workdir ?? '').trim()
      if (text && !isAbsolute(text)) throw new Error('工作路径必须是绝对路径。')
      if (text && !(await isDirectory(text))) throw new Error(`目录不存在：${text}`)
      await store.update((state) => {
        if (text) state.workdirs[resolve(target)] = resolve(text)
        else delete state.workdirs[resolve(target)]
        return state
      })
      return { reqPath: target, workdir: text }
    },

    /**
     * Bind one requirement to one Bot (or clear the binding with an empty id).
     * The binding is what tells the panel which Bot's working directory a click
     * on that requirement moves.
     */
    async setBinding({ reqPath, botId }) {
      const target = String(reqPath ?? '').trim()
      if (!target || !isAbsolute(target)) throw new Error('缺少需求路径，无法保存绑定。')
      const id = String(botId ?? '').trim()
      await store.update((state) => {
        if (id) state.bindings[resolve(target)] = id
        else delete state.bindings[resolve(target)]
        return state
      })
      return { reqPath: target, botId: id }
    },

    async create({ project, root, title, type }) {
      const normalized = normalizeProject(project)
      const created = await createReq(store, { project: normalized, root, title, type })
      // A root the project is not already configured for becomes its root, so
      // the requirement the panel just created shows up in the list.
      if (normalized) {
        const target = resolve(String(root).trim())
        const state = await store.load()
        const resolved = await resolveReqsRoot(state, normalized)
        if (resolved.root !== target) {
          await store.update((next) => {
            next.reqsRoots[normalized] = target
            return next
          })
        }
      }
      logInfo('requirement created', created)
      return created
    },

    async health() {
      return { ok: true, plugin: name, stateFile: store.file, root: '', version: 2 }
    },
  }

  const reject = (req, res) => {
    const connection = ctx.get?.('connection')
    if (!connection?.requestRejection) return false
    const status = connection.requestRejection(req)
    if (status === undefined) return false
    res.statusCode = status
    res.end()
    return true
  }

  const handler = async (req, res) => {
    if (reject(req, res)) return
    const url = new URL(req.url ?? '/', 'http://localhost')
    const path = url.pathname.replace(/\/+$/, '')
    if (path === `${ROUTE}/api`) {
      if (req.method !== 'POST') return sendJson(res, 405, { error: 'POST only.' })
      if (!/^application\/json\b/i.test(String(req.headers['content-type'] ?? ''))) {
        return sendJson(res, 415, { error: 'Content-Type must be application/json.' })
      }
      let body
      try {
        body = JSON.parse(await readBody(req))
      } catch (error) {
        return sendJson(res, 400, { error: error instanceof Error ? error.message : 'Invalid JSON.' })
      }
      const method = typeof body?.method === 'string' ? body.method : ''
      const params = body?.params && typeof body.params === 'object' && !Array.isArray(body.params) ? body.params : {}
      const implementation = Object.prototype.hasOwnProperty.call(api, method) ? api[method] : undefined
      if (!implementation) return sendJson(res, 404, { error: `Unknown method "${method}".` })
      try {
        return sendJson(res, 200, { ok: true, value: await implementation(params) })
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error)
        log('warn', `${method} failed`, { error: message })
        return sendJson(res, 200, { ok: false, error: message })
      }
    }
    return sendJson(res, 404, { error: 'Not found.' })
  }

  ctx.effect(() => ctx.webServer.register({ kind: 'prefix', path: ROUTE, handler }), 'req-switcher: API route')
  logInfo('loaded', { route: ROUTE, state: store.file })
}
