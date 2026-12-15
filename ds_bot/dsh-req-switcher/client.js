/**
 * dsh-req-switcher — client half.
 *
 * Registers a Better Sidebar tab ("需求") next to Files / Changes / Tasks. It
 * lists one project's requirements (req-mgmt layout) and turns a click on one
 * into a change of the target Bot's working folder to that requirement's own
 * directory, followed by DS Bot's own folder follow: the Bot's next turn opens
 * a new part in the requirement, so one requirement means one Session and the
 * reader keeps the context.
 *
 * Two target modes:
 *   - auto   — the Bot (or group chat) the current Session belongs to,
 *   - fixed  — one Bot picked in the panel, whatever Session is on screen,
 * and either way a requirement's own binding wins over both.
 *
 * The Bot side talks to DS Bot over the same-origin `POST api/bot` channel its
 * own window uses (`state` to read the team, `update-bot` to move a folder), so
 * no token or host-side coupling is involved.
 *
 * Rendered with React from the browser module table; no build step, no JSX.
 *
 * @module dsh-req-switcher/client
 */

window.__ModuleLoader__.load({
  id: 'dsh-req-switcher',

  factory(require) {
    const React = require('react')
    const h = React.createElement

    const ENTRY_ID = 'req-switcher'
    const API = 'api/req-switcher/api'
    const MODE_KEY = 'dsh.req-switcher.panel.mode'
    const FIXED_KEY = 'dsh.req-switcher.panel.fixed-bot'
    // Requirement → Bot binding, kept in the browser: one reader, one machine,
    // and it applies on a page refresh without reloading the Host half.
    const BIND_KEY = 'dsh.req-switcher.panel.bindings'
    const DOCK_KEY = 'dsh.req-switcher.dock.expanded'

    /** Cordis client context captured in `apply`, used by event handlers. */
    let pluginCtx

    /* --------------------------------------------------------------- i18n -- */

    const DICTS = {
      zh: {
        title: '需求',
        description: '列出项目需求，点一条把 Bot 的工作目录切到该需求目录，新会话即在新需求里',
        refresh: '刷新',
        expand: '展开需求面板',
        collapse: '收起',
        mode: '目标 Bot',
        modeAuto: '自动',
        modeFixed: '指定',
        autoFollow: '跟随当前会话',
        autoUnknown: '当前会话不是某个 Bot 的对话',
        pickBot: '选择 Bot',
        noTeam: '未连到 DS Bot 团队数据：需求照常可看，切工作目录暂不可用',
        project: '项目',
        indexRoot: '索引',
        tokensUnit: 'tok',
        tokensIn: '输入',
        tokensOut: '输出',
        tokensCache: '缓存读',
        tokensSessions: '个会话',
        context: '上下文',
        contextShort: 'ctx',
        noProject: '还没有确定项目目录',
        empty: '这个项目还没有需求',
        emptyHint: '下面输入标题就能建一条',
        loading: '读取中…',
        newPlaceholder: '新需求标题',
        create: '新建',
        creating: '创建中…',
        open: '切换到这个需求',
        bound: '已绑定',
        bind: '绑定',
        unbind: '解绑',
        bindTo: '把该需求绑定到',
        moved: '已把工作目录切到',
        movedTo: '的工作目录 →',
        already: '已经在该需求目录，未做改动',
        confirmTitle: '切换工作目录？',
        confirmGo: '确认切换',
        confirmTo: '目标',
        confirmPath: '新工作目录',
        confirmReq: '需求',
        confirmHint: '切换后，该 Bot 的下一条消息会在该需求下开新会话。',
        noTarget: '先选一个目标 Bot（或用指定模式），再点需求',
        failed: '失败：',
        created: '已新建',
        skeleton: '骨架不全',
        progress: '交付',
        workdir: '工作路径',
        customize: '改路径',
        reset: '恢复默认',
        resetDone: '工作路径恢复为需求目录',
        resetDone2: '已恢复默认',
        pickerTitle: '选择目录',
        parent: '上一级',
        choose: '选这个目录',
        cancel: '取消',
        listingEmpty: '没有子目录',
        listingFailed: '目录读取失败：',
        noDirectoryService: '目录浏览服务未就绪',
        botUnnamed: '未命名 Bot',
        selfHint: '该需求绑定',
      },
      en: {
        title: 'Requirements',
        description: 'Lists a project’s requirements; a click moves the target Bot’s working folder there so the next Session runs in that requirement.',
        refresh: 'Refresh',
        expand: 'Show the requirements panel',
        collapse: 'Collapse',
        mode: 'Target Bot',
        modeAuto: 'Auto',
        modeFixed: 'Fixed',
        autoFollow: 'Follow this Session',
        autoUnknown: 'This Session is not a Bot conversation',
        pickBot: 'Pick a Bot',
        noTeam: 'No DS Bot team data — requirements list, folder switching unavailable',
        project: 'Project',
        indexRoot: 'Index',
        tokensUnit: 'tok',
        tokensIn: 'input',
        tokensOut: 'output',
        tokensCache: 'cache read',
        tokensSessions: 'sessions',
        context: 'Context',
        contextShort: 'ctx',
        noProject: 'No project directory yet',
        empty: 'No requirements in this project yet',
        emptyHint: 'Type a title below to create one',
        loading: 'Loading…',
        newPlaceholder: 'New requirement title',
        create: 'Create',
        creating: 'Creating…',
        open: 'Move here',
        bound: 'bound',
        bind: 'Bind',
        unbind: 'Unbind',
        bindTo: 'Bind this requirement to',
        moved: 'Working folder moved to',
        movedTo: '→',
        already: 'Already in that folder — nothing changed',
        confirmTitle: 'Move the working folder?',
        confirmGo: 'Move it',
        confirmTo: 'Target',
        confirmPath: 'New working folder',
        confirmReq: 'Requirement',
        confirmHint: 'After the move, that Bot’s next message starts a Session in this requirement.',
        noTarget: 'Pick a target Bot (or use Fixed mode) first',
        failed: 'Failed: ',
        created: 'Created',
        skeleton: 'incomplete skeleton',
        progress: 'Delivery',
        workdir: 'Working folder',
        customize: 'Change',
        reset: 'Use default',
        resetDone2: 'Back to the default',
        pickerTitle: 'Choose a directory',
        parent: 'Parent',
        choose: 'Use this directory',
        cancel: 'Cancel',
        listingEmpty: 'No subdirectories',
        listingFailed: 'Could not list the directory: ',
        noDirectoryService: 'Directory browsing unavailable',
        botUnnamed: 'Unnamed Bot',
        selfHint: 'bound to',
      },
    }

    /**
     * Optional services are read through `ctx.get()`: reading an undeclared
     * service as a property (`ctx.locale`) throws in Cordis.
     */
    const optional = (key) => {
      try {
        return pluginCtx?.get?.(key)
      } catch {
        return undefined
      }
    }

    const browserLanguage = () => {
      try {
        return document?.documentElement?.lang || navigator?.language || ''
      } catch {
        return ''
      }
    }

    const pickDict = () => {
      try {
        const id = String(optional('locale')?.getLocale?.().id ?? browserLanguage())
        return DICTS[id.toLowerCase().startsWith('zh') ? 'zh' : 'en']
      } catch {
        return DICTS.zh
      }
    }

    /* ------------------------------------------------------- local storage -- */

    const readStored = (key, fallback) => {
      try {
        const raw = window.localStorage.getItem(key)
        return raw === null ? fallback : JSON.parse(raw)
      } catch {
        return fallback
      }
    }

    const writeStored = (key, value) => {
      try {
        window.localStorage.setItem(key, JSON.stringify(value))
      } catch {
        /* a refusing browser simply forgets the preference */
      }
    }

    /* ---------------------------------------------------------- host calls -- */

    const endpoint = (path) => new URL(path, document.baseURI).toString()

    async function rpc(method, params = {}) {
      const response = await fetch(endpoint(API), {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ method, params }),
      })
      const text = await response.text()
      let parsed = {}
      try {
        parsed = text ? JSON.parse(text) : {}
      } catch {
        throw new Error(`invalid JSON (HTTP ${response.status})`)
      }
      if (!response.ok) throw new Error(parsed.error || `HTTP ${response.status}`)
      if (parsed.ok !== true) throw new Error(parsed.error || 'request failed')
      return parsed.value
    }

    /**
     * One call on DS Bot's own same-origin channel — the one its window uses.
     * `state` reads the team (every Bot with its working folder and live
     * Session), `update-bot` writes one Bot's folder.
     */
    async function botApi(method, payload = {}) {
      const response = await fetch(endpoint('api/bot'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ endpoint: method, payload }),
      })
      const text = await response.text()
      let parsed = {}
      try {
        parsed = text ? JSON.parse(text) : {}
      } catch {
        throw new Error(`invalid JSON (HTTP ${response.status})`)
      }
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      if (parsed.ok !== true) throw new Error(parsed.error?.message || parsed.error?.code || 'request failed')
      return parsed.value
    }

    const errorText = (error) => (error && error.message ? error.message : String(error))

    /* -------------------------------------------------------------- styles -- */

    const CSS = `
.rsx-panel {
  position: relative;
  display: flex; flex-direction: column; height: 100%; min-height: 0;
  color: var(--dsw-alias-label-primary); font-size: 13px; line-height: 1.45;
}
.rsx-panel * { box-sizing: border-box; }
.rsx-head {
  display: flex; align-items: center; gap: 6px; padding: 8px 10px;
  border-bottom: 1px solid var(--dsw-alias-border-l1); flex: none;
}
.rsx-title { font-weight: 600; font-size: 12px; }
.rsx-count {
  font-size: 11px; color: var(--dsw-alias-label-secondary);
  background: var(--dsw-alias-bg-layer-2); border-radius: 999px; padding: 0 6px;
}
.rsx-spacer { flex: 1; }
.rsx-btn {
  font: inherit; font-size: 12px; color: var(--dsw-alias-label-secondary);
  background: transparent; border: 1px solid transparent; border-radius: 6px;
  padding: 2px 6px; cursor: pointer; white-space: nowrap;
}
.rsx-btn:hover { background: var(--dsw-alias-bg-layer-2); color: var(--dsw-alias-label-primary); }
.rsx-btn:disabled { opacity: .45; cursor: default; }
.rsx-btn-primary {
  color: var(--dsw-alias-label-primary);
  border-color: var(--dsw-alias-border-l2); background: var(--dsw-alias-bg-layer-1);
}
.rsx-scope { padding: 7px 10px; border-bottom: 1px solid var(--dsw-alias-border-l1); flex: none; display: flex; flex-direction: column; gap: 5px; }
.rsx-line { display: flex; align-items: center; gap: 6px; min-width: 0; }
.rsx-key { color: var(--dsw-alias-label-secondary); font-size: 11px; flex: none; }
.rsx-value {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px;
  color: var(--dsw-alias-label-secondary);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0;
}
.rsx-seg { display: inline-flex; border: 1px solid var(--dsw-alias-border-l1); border-radius: 7px; overflow: hidden; }
.rsx-seg-btn {
  font: inherit; font-size: 11px; padding: 2px 8px; cursor: pointer;
  background: transparent; border: 0; color: var(--dsw-alias-label-secondary);
}
.rsx-seg-btn + .rsx-seg-btn { border-left: 1px solid var(--dsw-alias-border-l1); }
.rsx-seg-btn-on { background: var(--dsw-alias-bg-layer-2); color: var(--dsw-alias-label-primary); font-weight: 600; }
.rsx-select {
  font: inherit; font-size: 11px; max-width: 100%; min-width: 0;
  color: var(--dsw-alias-label-primary);
  background: var(--dsw-alias-bg-layer-1);
  border: 1px solid var(--dsw-alias-border-l1); border-radius: 6px; padding: 2px 4px;
}
.rsx-hint { color: var(--dsw-alias-state-warn-primary); font-size: 11px; }
.rsx-list { flex: 1; min-height: 0; overflow: auto; padding: 4px 6px 6px; }
.rsx-row {
  display: flex; align-items: flex-start; gap: 8px; width: 100%;
  padding: 7px 6px; border-radius: 7px; border: 1px solid transparent;
  cursor: pointer; text-align: left; background: transparent;
}
.rsx-row:hover { background: var(--dsw-alias-bg-layer-2); }
.rsx-row:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: -2px; }
.rsx-row-on { border-color: var(--dsw-alias-border-l2); }
.rsx-id {
  flex: none; font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px; color: var(--dsw-alias-label-secondary);
  background: var(--dsw-alias-bg-layer-1); border: 1px solid var(--dsw-alias-border-l1);
  border-radius: 5px; padding: 0 5px; margin-top: 1px;
}
.rsx-item { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.rsx-name {
  display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2;
  overflow: hidden; overflow-wrap: anywhere;
}
.rsx-meta {
  display: flex; flex-wrap: nowrap; align-items: center; gap: 6px;
  font-size: 11px; color: var(--dsw-alias-label-secondary);
  overflow: hidden; white-space: nowrap;
}
.rsx-meta > * { flex: none; }
/* A status is a label: one line, clipped instead of pushing the numbers away. */
.rsx-meta .rsx-status { flex: none; max-width: 55%; overflow: hidden; text-overflow: ellipsis; }
.rsx-chip { border-radius: 999px; padding: 0 6px; background: var(--dsw-alias-bg-layer-2); }
.rsx-chip-done { color: var(--dsw-alias-state-success-primary); }
.rsx-chip-run { color: var(--dsw-alias-state-warn-primary); }
.rsx-chip-bind { color: var(--dsw-alias-brand-primary); }
.rsx-warn { color: var(--dsw-alias-state-warn-primary); }
.rsx-ok { color: var(--dsw-alias-state-success-primary); }
.rsx-actions { flex: none; display: flex; gap: 2px; opacity: 0; transition: opacity .12s; }
.rsx-row:hover .rsx-actions, .rsx-row:focus-within .rsx-actions { opacity: 1; }
.rsx-row-on .rsx-actions { opacity: 1; }
.rsx-tok { font-variant-numeric: tabular-nums; }
.rsx-foot {
  border-top: 1px solid var(--dsw-alias-border-l1); padding: 8px 10px;
  display: flex; gap: 6px; align-items: center; flex: none;
}
.rsx-input {
  flex: 1; min-width: 0; font: inherit; font-size: 12px;
  color: var(--dsw-alias-label-primary);
  background: var(--dsw-alias-bg-layer-1);
  border: 1px solid var(--dsw-alias-border-l1); border-radius: 7px;
  padding: 5px 8px; outline: none;
}
.rsx-input:focus { border-color: var(--dsw-alias-brand-primary); }
.rsx-msg { padding: 0 10px 8px; font-size: 11px; word-break: break-all; flex: none; }
.rsx-msg-ok { color: var(--dsw-alias-state-success-primary); }
.rsx-msg-error { color: var(--dsw-alias-state-error-primary); }
.rsx-empty { padding: 16px 10px; text-align: center; color: var(--dsw-alias-label-secondary); font-size: 12px; }
.rsx-empty-line { margin-top: 4px; font-size: 11px; opacity: .8; }
.rsx-dock {
  position: fixed; top: 0; right: 0; bottom: 0; width: 340px; max-width: 100vw;
  z-index: 30; display: flex; flex-direction: column;
  background: var(--dsw-alias-bg-base);
  border-left: 1px solid var(--dsw-alias-border-l2);
  box-shadow: -8px 0 28px rgba(0,0,0,.14);
}
.rsx-tab {
  position: fixed; right: 0; top: 42%; z-index: 30;
  display: inline-flex; flex-direction: column; align-items: center; gap: 4px;
  padding: 10px 6px; border-radius: 10px 0 0 10px; cursor: pointer;
  background: var(--dsw-alias-bg-overlay, var(--dsw-alias-bg-layer-1));
  border: 1px solid var(--dsw-alias-border-l2); border-right: 0;
  box-shadow: -4px 0 16px rgba(0,0,0,.16);
  color: var(--dsw-alias-label-primary); font: inherit; font-size: 11px;
}
.rsx-tab:hover { border-color: var(--dsw-alias-brand-primary); }
.rsx-picker {
  position: absolute; inset: 0; display: flex; flex-direction: column;
  background: var(--dsw-alias-bg-base); z-index: 2;
}
.rsx-picker-head {
  display: flex; align-items: center; gap: 6px; padding: 8px 10px;
  border-bottom: 1px solid var(--dsw-alias-border-l1); font-weight: 600; font-size: 12px;
}
.rsx-picker-path {
  padding: 6px 10px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px; color: var(--dsw-alias-label-secondary);
  border-bottom: 1px solid var(--dsw-alias-border-l1); word-break: break-all;
}
.rsx-picker-list { flex: 1; min-height: 0; overflow: auto; padding: 4px 6px; }
.rsx-picker-row {
  display: flex; align-items: center; gap: 6px; width: 100%;
  padding: 5px 7px; border-radius: 6px; border: 0; background: transparent;
  font: inherit; font-size: 12px; color: var(--dsw-alias-label-primary);
  cursor: pointer; text-align: left;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.rsx-picker-row:hover { background: var(--dsw-alias-bg-layer-2); }
.rsx-picker-note { padding: 10px; font-size: 11px; color: var(--dsw-alias-label-secondary); }
.rsx-picker-foot {
  display: flex; gap: 6px; padding: 8px 10px;
  border-top: 1px solid var(--dsw-alias-border-l1);
}
.rsx-confirm {
  position: absolute; inset: 0; z-index: 3;
  display: flex; align-items: center; justify-content: center; padding: 14px;
  background: color-mix(in srgb, var(--dsw-alias-bg-base) 55%, transparent);
  backdrop-filter: blur(1px);
}
.rsx-confirm-card {
  width: 100%; max-width: 300px;
  display: flex; flex-direction: column; gap: 8px;
  padding: 12px; border-radius: 10px;
  background: var(--dsw-alias-bg-base);
  border: 1px solid var(--dsw-alias-border-l2);
  box-shadow: 0 12px 32px rgba(0,0,0,.22);
}
.rsx-confirm-title { font-weight: 600; font-size: 12px; }
.rsx-confirm-body { display: flex; flex-direction: column; gap: 3px; }
.rsx-confirm-body .rsx-key { flex: none; }
.rsx-confirm-body .rsx-value { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rsx-confirm-hint { font-size: 11px; color: var(--dsw-alias-label-secondary); }
.rsx-confirm-foot { display: flex; justify-content: flex-end; gap: 6px; margin-top: 2px; }

/* DSH's Session panel (Environment, running work) floats in the Chat aside.
   The DS Bot page draws no toggle for it, so it stays over the right edge for
   good and covers this panel. While this tab actually has pixels on screen,
   that panel steps aside; it comes back the moment the tab is left. The class
   is set by the visibility effect below, never by the tab's mere mount. */
html.rsx-quiet-session-panel [data-session-panel],
html.rsx-quiet-session-panel [data-session-panel-probe] { display: none !important; }
html.rsx-quiet-session-panel [data-conversation-content] { --dsh-chat-end-reserve: 0px !important; }

/* The docked panel is a fixed overlay on the window's right edge, so the page's
   centered column never sees it: it keeps its own centre across the full width
   and slides under the panel. Ask the Conversation for an end reserve the way
   DSH's own Session panel does (--dsh-chat-end-reserve on [data-conversation-content]):
   half the start gutter plus half this panel (340px), which lands the column in
   the middle of the space the panel leaves free. min() against the body's own
   maximum keeps DSH's rule intact: where the start gutter cannot give the room,
   the reserve clamps and the inset drops to 0 instead of squeezing the column. */
html.rsx-dock-open [data-conversation-content]:not([data-conversation-variant='embedded']) {
  --dsh-chat-end-reserve: min(
    calc((var(--dsh-conversation-viewport-width) - var(--dsh-chat-content-width, var(--dsh-chat-content-width-resolved))) / 2 + 170px),
    var(--dsh-chat-end-reserve-max)
  ) !important;
}
`

    const el = (tag, props, ...children) => h(tag, props, ...children)

    const statusClass = (status) => {
      if (!status) return 'rsx-chip'
      if (status.includes('✅')) return 'rsx-chip rsx-chip-done'
      if (status.includes('🔄')) return 'rsx-chip rsx-chip-run'
      return 'rsx-chip'
    }

    const basename = (path) => String(path ?? '').split('/').filter(Boolean).pop() ?? ''

    /* --------------------------------------------------------------- icon -- */

    const icon = (size) =>
      h(
        'svg',
        { width: size, height: size, viewBox: '0 0 16 16', fill: 'none', 'aria-hidden': true, style: { display: 'block' } },
        h('rect', { x: 2.5, y: 2, width: 11, height: 12, rx: 2, stroke: 'currentColor', strokeWidth: 1.2 }),
        h('path', { d: 'M5 5.5h6M5 8h6M5 10.5h3.5', stroke: 'currentColor', strokeWidth: 1.1, strokeLinecap: 'round' }),
      )

    /* -------------------------------------------------------------- helpers -- */

    /** Every Bot and group chat the panel can aim at, as flat rows. */
    const targetsOf = (team) => {
      if (!team) return []
      const bots = Array.isArray(team.bots) ? team.bots : []
      const rooms = Array.isArray(team.rooms) ? team.rooms : []
      const botNames = new Map(bots.map((bot) => [bot.id, bot.name || bot.id]))
      return [
        ...bots.map((bot) => ({ id: bot.id, name: bot.name || bot.id, kind: 'bot', workDir: bot.workDir ?? '', sessionId: bot.sessionId, parts: bot.parts ?? [] })),
        ...rooms.map((room) => {
          const memberSessions = room.memberSessions && typeof room.memberSessions === 'object' ? room.memberSessions : {}
          return {
            id: room.id, name: room.name || room.id, kind: 'room', workDir: room.workDir ?? '',
            sessionId: room.sessionId, parts: room.parts ?? [],
            members: (Array.isArray(room.members) ? room.members : []).map((id) => ({
              id, name: botNames.get(id) || id, sessionId: memberSessions[id] || '',
            })),
          }
        }),
      ]
    }

    /** Which Bot (or group) the Session on screen belongs to, if any. */
    const targetOfSession = (targets, sessionId) => {
      if (!sessionId) return undefined
      const hit = targets.find((target) => target.sessionId === sessionId)
      if (hit) return hit
      return targets.find((target) => Array.isArray(target.parts) && target.parts.includes(sessionId))
    }

    /** Last path segment of a directory path. */
    const parentOf = (path) => {
      if (typeof path !== 'string') return ''
      const trimmed = path.replace(/[\\/]+$/, '')
      const cut = Math.max(trimmed.lastIndexOf('/'), trimmed.lastIndexOf('\\'))
      return cut > 0 ? trimmed.slice(0, cut) : ''
    }

    /** `…/reqs/0007-标签创建` — the folder is one requirement, not a project. */
    const looksLikeRequirement = (path) => typeof path === 'string' && /[\\/]\d{3,6}(?:[-_\s].*)?$/.test(path.replace(/[\\/]+$/, ''))

    /**
     * Read the requirement list for the Bot's folder. When that folder is
     * itself a requirement directory, the list comes from its parent — the
     * requirement index sits one level up — while the Bot keeps working in the
     * requirement folder. Falls back to the folder itself when the parent has
     * no requirements to show.
     */
    async function loadRequirements(project) {
      const candidates = []
      if (looksLikeRequirement(project)) {
        const parent = parentOf(project)
        const grandparent = parentOf(parent)
        if (parent) candidates.push(parent)
        if (grandparent) candidates.push(grandparent)
      }
      for (const candidate of candidates) {
        try {
          const snapshot = await rpc('state', { project: candidate })
          if (snapshot && snapshot.reqsRootExists && Array.isArray(snapshot.reqs) && snapshot.reqs.length) {
            return { project: candidate, snapshot }
          }
        } catch {
          /* an unreadable level simply means trying the next one up */
        }
      }
      return { project, snapshot: await rpc('state', { project }) }
    }

    /** Provider tokens in the compact shape DS Bot uses for its own badge. */
    const formatTokens = (count) => {
      const n = Number(count) || 0
      if (n >= 1e6) return `${(n / 1e6).toFixed(1)}M`
      if (n >= 1e3) return `${(n / 1e3).toFixed(1)}K`
      return String(n)
    }

    /**
     * Context occupancy of one Session, the way the conversation surface shows
     * it: the next prompt's size over the model's window, capped at 100%.
     * `null` until a provider has reported both a size and a capacity.
     */
    const occupancyOf = (pressure) => {
      if (!pressure) return null
      const used = pressure.projectedTokens ?? pressure.pressureTokens
      const window = pressure.contextWindow
      if (typeof used !== 'number' || typeof window !== 'number' || window <= 0) return null
      return { used, window, percent: Math.min(100, Math.round((used / window) * 100)) }
    }

    /**
     * Tokens per working folder plus context occupancy per Session, folded from
     * the live Session list's `tokenUsage` and `contextPressure` projections.
     * One requirement is one folder, so a folder's total is that requirement's
     * spend, and a Bot's Session is what the panel reports occupancy for.
     */
    function useSessionUsage() {
      const service = optional('sessions')
      const store = service && service.list ? service.list : null
      const read = () => {
        try {
          return store?.getSnapshot?.() ?? null
        } catch {
          return null
        }
      }
      const [list, setList] = React.useState(read)
      React.useEffect(() => {
        if (!store?.subscribe) return undefined
        setList(read())
        return store.subscribe(() => setList(read()))
      }, [store])

      return React.useMemo(() => {
        const rows = []
        const pressure = new Map()
        if (!list || !Array.isArray(list.ids)) return { rows, pressure }
        for (const id of list.ids) {
          const summary = list.byId ? list.byId[id] : undefined
          const values = list.projectionsBySession && list.projectionsBySession[id]
            ? list.projectionsBySession[id].values
            : undefined

          const cwd = summary && typeof summary.cwd === 'string' ? summary.cwd : ''

          // Occupancy belongs to a Session, and a Session belongs to the folder
          // it runs in: the reading is only meaningful on that folder's row.
          const occupancy = occupancyOf(values?.contextPressure ?? summary?.projectionValues?.contextPressure)
          if (occupancy && cwd) pressure.set(id, { ...occupancy, cwd })

          if (!cwd) continue
          const usage = values?.tokenUsage ?? summary?.projectionValues?.tokenUsage
          if (!usage) continue
          const cacheRead = usage.cacheReadTokens ?? 0
          const input = (usage.uncachedInputTokens ?? 0) + cacheRead + (usage.cacheWriteTokens ?? 0)
          const output = usage.outputTokens ?? 0
          if (input + output === 0) continue
          rows.push({ id, cwd, input, output, cacheRead, total: input + output, at: Number(summary?.updatedAt ?? 0) })
        }
        return { rows, pressure }
      }, [list])
    }

    /* -------------------------------------------------------------- panel -- */

    /**
     * The Session actually on screen. DSH marks the Session it is displaying
     * through `retainedBy.mainView`; "most recently updated" is a different
     * thing — the Bot you just left usually holds the fresher timestamp, so a
     * panel that followed that one would keep showing the previous Bot's
     * requirements after a switch. `latest` stays as the fallback for a shell
     * that reports no retention at all.
     */
    function useOnScreenSession() {
      const service = optional('sessions')
      const store = service && service.list ? service.list : null
      const read = () => {
        try {
          return store?.getSnapshot?.() ?? null
        } catch {
          return null
        }
      }
      const [list, setList] = React.useState(read)
      React.useEffect(() => {
        if (!store?.subscribe) return undefined
        setList(read())
        return store.subscribe(() => setList(read()))
      }, [store])

      return React.useMemo(() => {
        const ids = []
        let latest = ''
        let latestAt = -1
        if (!list || !Array.isArray(list.ids)) return { ids, latest, list }
        for (const id of list.ids) {
          const summary = list.byId ? list.byId[id] : undefined
          if (!summary || summary.removed || summary.origin === 'subagent') continue
          if ((summary.retainedBy?.mainView ?? 0) > 0) ids.push(id)
          const at = Number(summary.updatedAt ?? 0)
          if (at > latestAt) {
            latest = id
            latestAt = at
          }
        }
        return { ids, latest, list }
      }, [list])
    }

    /**
     * The sidebar tab. Registered through `ctx.betterSidebar`, so it renders in
     * DSH's own right column next to Files / Changes / Tasks.
     */
    function ReqPanel(props) {
      const scope = props?.scope ?? {}
      const scopeSessionId = typeof scope.sessionId === 'string' && scope.sessionId
        ? scope.sessionId
        : (typeof props?.sessionId === 'string' ? props.sessionId : '')
      const scopeCwd = typeof scope.cwd === 'string' && scope.cwd
        ? scope.cwd
        : (typeof props?.cwd === 'string' ? props.cwd : '')
      const onScreen = useOnScreenSession()

      const [dict, setDict] = React.useState(() => pickDict())
      const [mode, setMode] = React.useState(() => (readStored(MODE_KEY, 'auto') === 'fixed' ? 'fixed' : 'auto'))
      const [fixedBotId, setFixedBotId] = React.useState(() => String(readStored(FIXED_KEY, '') || ''))
      const [bindings, setBindings] = React.useState(() => {
        const stored = readStored(BIND_KEY, {})
        return stored && typeof stored === 'object' && !Array.isArray(stored) ? stored : {}
      })
      const [team, setTeam] = React.useState(null)
      const [project, setProject] = React.useState('')
      // The folder the requirement list is read from: the project itself, or the
      // `reqs/` parent when the Bot's folder *is* one requirement (one
      // requirement = one folder = one Session, so the index lives one level up).
      const [listProject, setListProject] = React.useState('')
      const [snapshot, setSnapshot] = React.useState(null)
      const [loading, setLoading] = React.useState(false)
      const [busy, setBusy] = React.useState('')
      const [message, setMessage] = React.useState(null)
      const [draft, setDraft] = React.useState('')
      const [picker, setPicker] = React.useState(null)
      const [pending, setPending] = React.useState(null)
      const panelRoot = React.useRef(null)
      // The team snapshot the last load returned, readable from callbacks that
      // must not depend on it (a dependency would re-arm them on every load).
      const teamRef = React.useRef(null)

      /**
       * Hold DSH's Session panel out of the way while this tab is on screen.
       * A tab can stay mounted behind another one, so the class follows the
       * panel's own width instead of the mount: hidden content measures 0.
       */
      React.useEffect(() => {
        const node = panelRoot.current
        if (!node || typeof document === 'undefined') return undefined
        const root = document.documentElement
        const apply = () => {
          root.classList.toggle('rsx-quiet-session-panel', node.getBoundingClientRect().width > 0)
        }
        apply()
        const observer = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(apply)
        observer?.observe(node)
        return () => {
          observer?.disconnect()
          root.classList.remove('rsx-quiet-session-panel')
        }
      }, [])

      React.useEffect(() => {
        const locale = optional('locale')
        const sync = () => setDict(pickDict())
        if (!locale?.subscribe) return undefined
        sync()
        return locale.subscribe(sync)
      }, [])

      React.useEffect(() => {
        writeStored(MODE_KEY, mode)
      }, [mode])

      React.useEffect(() => {
        writeStored(FIXED_KEY, fixedBotId)
      }, [fixedBotId])

      React.useEffect(() => {
        writeStored(BIND_KEY, bindings)
      }, [bindings])

      const targets = React.useMemo(() => targetsOf(team), [team])
      /**
       * Follow the Session on screen rather than the scope the tab was opened
       * with: on the DS Bot page one shell hosts every Bot, so switching Bots
       * never re-opens the tab, and a frozen scope would pin the list to the
       * Bot that was visible at open time. A Bot/room Session wins a tie (a
       * classic Session can be retained alongside it); the scope is the last
       * resort when nothing reports retention.
       */
      const sessionId = React.useMemo(() => {
        const shown = onScreen.ids
        if (shown.length === 1) return shown[0]
        if (shown.length > 1) {
          const owned = shown.find((id) => targetOfSession(targets, id))
          if (owned) return owned
          if (scopeSessionId && shown.includes(scopeSessionId)) return scopeSessionId
          return shown[0]
        }
        return scopeSessionId || onScreen.latest
      }, [onScreen, scopeSessionId, targets])
      const cwdHint = React.useMemo(() => {
        const summary = sessionId && onScreen.list?.byId ? onScreen.list.byId[sessionId] : undefined
        const live = summary && typeof summary.cwd === 'string' ? summary.cwd : ''
        return live || scopeCwd
      }, [onScreen.list, sessionId, scopeCwd])
      const current = React.useMemo(() => targetOfSession(targets, sessionId), [targets, sessionId])
      const sessionUsage = useSessionUsage()
      const folderUsage = sessionUsage.rows

      // Fixed mode needs a Bot to aim at: adopt the first one the first time the
      // panel sees the team, so a switch to Fixed mode is never a dead end.
      React.useEffect(() => {
        if (mode !== 'fixed' || fixedBotId) return
        const first = targets.find((target) => target.kind === 'bot') ?? targets[0]
        if (first) setFixedBotId(first.id)
      }, [mode, fixedBotId, targets])

      /* ----------------------------------------------------------- loading -- */

      const loadTeam = React.useCallback(async () => {
        try {
          const value = await botApi('state', {})
          const next = value && typeof value === 'object' ? value : null
          teamRef.current = next
          setTeam(next)
        } catch (error) {
          setMessage({ kind: 'error', text: `${pickDict().failed}${errorText(error)}` })
        }
      }, [])

      const refresh = React.useCallback(async () => {
        setLoading(true)
        try {
          const resolved = await rpc('project', { sessionId, cwd: cwdHint })
          let next = resolved?.project ?? ''
          // A Bot whose Session has not run yet has no cwd, and a Host with no
          // Session of its own answers with the last project it remembered —
          // that remembered folder belongs to whatever Bot was open before, so
          // the Bot's own folder wins here. A real Session cwd always wins
          // over it, so a Bot that switched folders by hand keeps its list.
          const owner = targetOfSession(targetsOf(teamRef.current), sessionId)
          const remembered = resolved?.source === 'saved' || resolved?.source === 'default' || resolved?.source === 'process'
          if (owner && owner.workDir && (!next || remembered)) next = owner.workDir
          setProject(next)
          if (next) {
            const loaded = await loadRequirements(next)
            setListProject(loaded.project)
            setSnapshot(loaded.snapshot)
          } else {
            setListProject('')
            setSnapshot(null)
          }
          setMessage((currentMessage) => (currentMessage && currentMessage.kind === 'error' ? null : currentMessage))
        } catch (error) {
          setMessage({ kind: 'error', text: `${pickDict().failed}${errorText(error)}` })
        } finally {
          setLoading(false)
        }
      }, [sessionId, cwdHint])

      React.useEffect(() => {
        // Team first, then the list: the Bot's own folder is only known once
        // the team is in hand, and the two must not race.
        let cancelled = false
        const run = async () => {
          await loadTeam()
          if (!cancelled) await refresh()
        }
        void run()
        return () => {
          cancelled = true
        }
      }, [loadTeam, refresh])

      /* ------------------------------------------------------ target rules -- */

      /** The Bot a requirement is bound to: the browser map wins, then the Host. */
      const boundIdOf = (req) => (req ? bindings[req.path] || req.boundBotId || '' : '')

      /** The Bot a click on `req` moves: its own binding, else the panel mode. */
      const targetFor = (req) => {
        const boundId = boundIdOf(req)
        if (boundId) {
          const bound = targets.find((target) => target.id === boundId)
          if (bound) return bound
        }
        if (mode === 'fixed') return targets.find((target) => target.id === fixedBotId)
        return current
      }

      /** One requirement = one directory: a directory requirement opens on
       *  itself unless the user pointed it somewhere else. */
      const defaultWorkdirOf = (req) => req.defaultWorkdir || (req.kind === 'dir' ? req.path : listProject || project)

      /**
       * Context occupancy to print on one requirement's row: the target Bot's
       * Session reading, and only while that Session runs in this requirement's
       * folder. Every other row belongs to a folder the Bot is not in, so it
       * carries no reading at all.
       */
      const folderContains = (folder, cwd) => {
        if (typeof folder !== 'string' || !folder || typeof cwd !== 'string' || !cwd) return false
        const prefix = folder.endsWith('/') ? folder : `${folder}/`
        return cwd === folder || cwd.startsWith(prefix)
      }

      const occupancyFor = (target, workdir) => {
        if (!target || target.kind !== 'bot') return null
        const id = target.sessionId
        const hit = id ? sessionUsage.pressure.get(id) : undefined
        if (!hit || !folderContains(workdir, hit.cwd)) return null
        return hit
      }

      /** Provider tokens spent in one requirement's folder, or null when none. */
      const tokenUseOf = (req) => {
        const path = req && typeof req.path === 'string' ? req.path : ''
        if (!path) return null
        const prefix = path.endsWith('/') ? path : `${path}/`
        let input = 0
        let output = 0
        let cacheRead = 0
        let sessions = 0
        for (const row of folderUsage) {
          if (row.cwd !== path && !row.cwd.startsWith(prefix)) continue
          input += row.input
          output += row.output
          cacheRead += row.cacheRead
          sessions += 1
        }
        if (!sessions) return null
        return { input, output, cacheRead, sessions, total: input + output }
      }

      /**
       * Per-member readings for a group target: every member Bot owns one
       * hidden group Session carrying its own context pressure and token use.
       * Members that have not run yet stay listed with a dash, so the row
       * still tells who belongs to the group.
       */
      const memberUsageOf = (target, workdir) => {
        if (!target || target.kind !== 'room' || !workdir) return []
        // A group works in one folder at a time: its member readings belong
        // only to the requirement row it is working on. A configured group
        // folder names that row directly; a group without one works through
        // its members' hidden Sessions, so the row is the requirement folder
        // of the most recently updated member Session that falls under one
        // of the listed requirements. Once the row is chosen, every member
        // reports its own reading — members' Sessions may still sit in
        // folders from before the group moved.
        const reqs = snapshot && Array.isArray(snapshot.reqs) ? snapshot.reqs : []
        const explicit = target.workDir || ''
        let groupFolder = explicit && reqs.some((req) => folderContains(workdirOf(req), explicit)) ? explicit : ''
        if (!groupFolder) {
          let bestAt = -1
          for (const member of target.members ?? []) {
            const sid = member.sessionId || ''
            if (!sid) continue
            const summary = onScreen.list?.byId?.[sid]
            const cwd = (summary && typeof summary.cwd === 'string' ? summary.cwd : '') || sessionUsage.pressure.get(sid)?.cwd || ''
            const at = Number(summary?.updatedAt ?? 0)
            if (!cwd || at <= bestAt) continue
            for (const req of reqs) {
              const wd = workdirOf(req)
              if (wd && folderContains(wd, cwd)) {
                bestAt = at
                groupFolder = wd
                break
              }
            }
          }
        }
        if (!groupFolder || !folderContains(workdir, groupFolder)) return []
        return (target.members ?? []).map((member) => {
          const sid = member.sessionId || ''
          const occupancy = sid ? sessionUsage.pressure.get(sid) ?? null : null
          let input = 0
          let output = 0
          let cacheRead = 0
          let sessions = 0
          for (const row of folderUsage) {
            if (row.id !== sid) continue
            input += row.input
            output += row.output
            cacheRead += row.cacheRead
            sessions += 1
          }
          const total = input + output
          const token = total > 0 ? { input, output, cacheRead, sessions, total } : null
          return { id: member.id, name: member.name, occupancy, token }
        })
      }
      const workdirOf = (req) => req.workdir || defaultWorkdirOf(req)

      /* -------------------------------------------------------- directory -- */

      const loadListing = async (path) => {
        const ui = optional('uiWorkspace')
        if (!ui?.listDirectory) {
          setPicker((now) => (now ? { ...now, loading: false, error: pickDict().noDirectoryService } : now))
          return
        }
        setPicker((now) => (now ? { ...now, loading: true, error: '' } : now))
        try {
          const listing = await ui.listDirectory(path || undefined)
          if (!listing || typeof listing.path !== 'string' || !Array.isArray(listing.entries)) {
            throw new Error(pickDict().noDirectoryService)
          }
          setPicker((now) => (now ? { ...now, loading: false, path: listing.path, listing, error: '' } : now))
        } catch (error) {
          setPicker((now) => (now ? { ...now, loading: false, error: errorText(error) } : now))
        }
      }

      const openPicker = (reqPath) => {
        const start = project
        setPicker({ reqPath, path: start, listing: null, loading: true, error: '' })
        void loadListing(start)
      }

      /* ----------------------------------------------------------- actions -- */

      /** Move one Bot's working folder to the requirement; DS Bot follows it. */
      const open = async (req) => {
        if (busy) return
        const target = targetFor(req)
        if (!target) {
          setMessage({ kind: 'error', text: dict.noTarget })
          return
        }
        const workdir = workdirOf(req)
        if (!workdir) {
          setMessage({ kind: 'error', text: dict.noProject })
          return
        }
        if (target.workDir === workdir) {
          setMessage({ kind: 'ok', text: `${target.name} · ${dict.already}` })
          return
        }
        setBusy(req.path)
        setMessage(null)
        try {
          // 群聊目标写 update-room，私聊目标写 update-bot；两者都让 DS Bot 跟着换目录
          await botApi(target.kind === 'room' ? 'update-room' : 'update-bot', { id: target.id, workDir: workdir })
          await loadTeam()
          setMessage({ kind: 'ok', text: `${dict.moved} ${target.name} ${dict.movedTo} ${basename(workdir)}` })
        } catch (error) {
          setMessage({ kind: 'error', text: `${dict.failed}${errorText(error)}` })
        } finally {
          setBusy('')
        }
      }

      /**
       * A row click only moves a folder the Bot is not already in, and that
       * move is destructive enough to ask first: a misclick would open the
       * next Session in the wrong requirement. Asking also happens when the
       * requirement's stored folder was changed by hand.
       */
      const requestOpen = (req) => {
        if (busy) return
        const target = targetFor(req)
        const workdir = workdirOf(req)
        if (target && workdir && target.workDir !== workdir) {
          setPending({ req, target, workdir })
          setMessage(null)
          return
        }
        void open(req)
      }

      const confirmOpen = async () => {
        const next = pending
        setPending(null)
        if (next) await open(next.req)
      }

      const bind = (req, target) => {
        if (!target) {
          setMessage({ kind: 'error', text: dict.noTarget })
          return
        }
        setBindings((now) => ({ ...now, [req.path]: target.id }))
        setMessage({ kind: 'ok', text: `${dict.bindTo} ${target.name}` })
      }

      const unbind = (req) => {
        setBindings((now) => {
          const next = { ...now }
          delete next[req.path]
          return next
        })
        setMessage(null)
      }

      const applyPicker = async (path) => {
        const picked = picker
        setPicker(null)
        if (!picked || !path) return
        try {
          await rpc('setWorkdir', { reqPath: picked.reqPath, workdir: path })
          setSnapshot(await rpc('state', { project: listProject || project }))
          setMessage({ kind: 'ok', text: `${dict.workdir} → ${path}` })
        } catch (error) {
          setMessage({ kind: 'error', text: `${dict.failed}${errorText(error)}` })
        }
      }

      const resetWorkdir = async (req) => {
        setMessage(null)
        try {
          await rpc('setWorkdir', { reqPath: req.path, workdir: '' })
          setSnapshot(await rpc('state', { project: listProject || project }))
          setMessage({ kind: 'ok', text: `${dict.resetDone2} ${basename(defaultWorkdirOf(req))}` })
        } catch (error) {
          setMessage({ kind: 'error', text: `${dict.failed}${errorText(error)}` })
        }
      }

      const create = async () => {
        const title = draft.trim()
        if (!title || busy) return
        if (!snapshot || !snapshot.reqsRoot) {
          setMessage({ kind: 'error', text: `${dict.failed}requirements root unknown` })
          return
        }
        setBusy('create')
        setMessage(null)
        try {
          const created = await rpc('create', { project: listProject || project, root: snapshot.reqsRoot, title })
          setDraft('')
          setSnapshot(await rpc('state', { project: listProject || project }))
          setMessage({ kind: 'ok', text: `${dict.created} ${created.directory}` })
        } catch (error) {
          setMessage({ kind: 'error', text: `${dict.failed}${errorText(error)}` })
        } finally {
          setBusy('')
        }
      }

      /* ------------------------------------------------------------ render -- */

      const row = (req) => {
        const target = targetFor(req)
        const workdir = workdirOf(req)
        const boundId = boundIdOf(req)
        const landed = Boolean(target && target.workDir && target.workDir === workdir)
        // One line of readings: the requirement's state first (clipped when it
        // runs long, a status is a label not a paragraph), then the Bot it goes
        // to, then the two numbers that were asked for — context occupancy and
        // the folder's token spend. Delivery progress stays in the hover card.
        const meta = []
        meta.push(el('span', { key: 'status', className: `${statusClass(req.status)} rsx-status` }, req.status || '—'))
        if (req.kind === 'dir' && !req.files.reqs) {
          meta.push(el('span', { key: 'skel', className: 'rsx-warn' }, dict.skeleton))
        }
        if (target) {
          meta.push(
            el(
              'span',
              { key: 'bot', className: boundId ? 'rsx-chip rsx-chip-bind' : 'rsx-chip' },
              `${boundId ? '⚭ ' : ''}${target.name}`,
            ),
          )
        }
        if (landed) meta.push(el('span', { key: 'here', className: 'rsx-ok' }, '✓'))
        // Only a Bot has a Conversation whose context fills up; a group rolls
        // up its members' hidden group Sessions one by one, and the automatic
        // mode's unresolved target simply carries no reading.
        const roomMembers = target && target.kind === 'room' ? memberUsageOf(target, workdir) : []
        const occupancy = roomMembers.length ? null : occupancyFor(target, workdir)
        if (occupancy) {
          meta.push(
            el(
              'span',
              {
                key: 'ctx',
                className: occupancy.percent >= 80 ? 'rsx-chip rsx-warn' : 'rsx-chip',
                title: `${dict.context} ${formatTokens(occupancy.used)} / ${formatTokens(occupancy.window)}`,
              },
              `${dict.contextShort} ${occupancy.percent}%`,
            ),
          )
        }
        for (const member of roomMembers) {
          const pct = member.occupancy ? `${member.occupancy.percent}%` : '—'
          const title = member.occupancy
            ? `${dict.context} ${formatTokens(member.occupancy.used)} / ${formatTokens(member.occupancy.window)}（${member.occupancy.percent}%）`
            : `${dict.context} —`
          meta.push(
            el(
              'span',
              { key: `m:${member.id}`, className: 'rsx-chip rsx-mem', title },
              `${member.name} ${pct}`,
            ),
          )
        }
        const tokenUse = roomMembers.length ? null : tokenUseOf(req)

        const hover = [`${req.id} ${req.title || req.name}`, req.path, `${dict.workdir}: ${workdir}`]
        if (req.todo && req.todo.total) hover.push(`${dict.progress} ${req.todo.done}/${req.todo.total}`)
        if (occupancy) {
          hover.push(`${dict.context} ${formatTokens(occupancy.used)} / ${formatTokens(occupancy.window)}（${occupancy.percent}%）`)
        }
        for (const member of roomMembers) {
          const ctxText = member.occupancy
            ? `${dict.contextShort} ${formatTokens(member.occupancy.used)} / ${formatTokens(member.occupancy.window)}（${member.occupancy.percent}%）`
            : `${dict.contextShort} —`
          const tokText = member.token
            ? `${formatTokens(member.token.total)} ${dict.tokensUnit}（${dict.tokensIn} ${formatTokens(member.token.input)} · ${dict.tokensOut} ${formatTokens(member.token.output)} · ${dict.tokensCache} ${formatTokens(member.token.cacheRead)}）`
            : `${dict.tokensUnit} —`
          hover.push(`${member.name}  ${ctxText} · ${tokText}`)
        }
        if (tokenUse) {
          hover.push(`${formatTokens(tokenUse.total)} ${dict.tokensUnit}（${dict.tokensIn} ${formatTokens(tokenUse.input)} · ${dict.tokensOut} ${formatTokens(tokenUse.output)} · ${dict.tokensCache} ${formatTokens(tokenUse.cacheRead)} · ${tokenUse.sessions} ${dict.tokensSessions}）`)
        }

        return el(
          'div',
          {
            key: req.path,
            className: landed ? 'rsx-row rsx-row-on' : 'rsx-row',
            role: 'button',
            tabIndex: 0,
            title: hover.join('\n'),
            onClick: () => requestOpen(req),
            onKeyDown: (event) => {
              if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault()
                requestOpen(req)
              }
            },
          },
          el('span', { className: 'rsx-id' }, req.id),
          el(
            'span',
            { className: 'rsx-item' },
            el('span', { className: 'rsx-name' }, req.title || req.name),
            el('span', { className: 'rsx-meta' }, ...meta),
          ),
          el(
            'span',
            { className: 'rsx-actions' },
            boundId
              ? el(
                  'button',
                  {
                    type: 'button',
                    className: 'rsx-btn',
                    title: dict.unbind,
                    onClick: (event) => {
                      event.stopPropagation()
                      unbind(req)
                    },
                  },
                  '⚭',
                )
              : el(
                  'button',
                  {
                    type: 'button',
                    className: 'rsx-btn',
                    title: `${dict.bindTo} ${target ? target.name : '—'}`,
                    onClick: (event) => {
                      event.stopPropagation()
                      bind(req, target)
                    },
                    disabled: !target,
                  },
                  '⚭',
                ),
            req.workdir && req.workdir !== defaultWorkdirOf(req)
              ? el(
                  'button',
                  {
                    type: 'button',
                    className: 'rsx-btn',
                    title: dict.reset,
                    onClick: (event) => {
                      event.stopPropagation()
                      void resetWorkdir(req)
                    },
                  },
                  '⟲',
                )
              : null,
            el(
              'button',
              {
                type: 'button',
                className: 'rsx-btn',
                title: dict.workdir,
                onClick: (event) => {
                  event.stopPropagation()
                  openPicker(req.path)
                },
              },
              '↧',
            ),
          ),
        )
      }

      const body = () => {
        if (!project) return el('div', { className: 'rsx-empty' }, dict.noProject)
        if (loading && !snapshot) return el('div', { className: 'rsx-empty' }, dict.loading)
        if (!snapshot) return el('div', { className: 'rsx-empty' }, '')
        if (!snapshot.reqs.length) {
          return el('div', { className: 'rsx-empty' }, dict.empty, el('div', { className: 'rsx-empty-line' }, dict.emptyHint))
        }
        // Without DS Bot the list is still worth reading; only the switch is
        // unavailable, so say that instead of hiding every requirement.
        const rows = snapshot.reqs.map(row)
        return team ? rows : [el('div', { className: 'rsx-empty-line' }, dict.noTeam), ...rows]
      }

      const pickerLayer = picker
        ? el(
            'div',
            { className: 'rsx-picker' },
            el(
              'div',
              { className: 'rsx-picker-head' },
              dict.pickerTitle,
              el('span', { className: 'rsx-spacer' }),
              el('button', { type: 'button', className: 'rsx-btn', onClick: () => setPicker(null) }, dict.cancel),
            ),
            el('div', { className: 'rsx-picker-path' }, picker.path || '…'),
            el(
              'div',
              { className: 'rsx-picker-list' },
              picker.loading
                ? el('div', { className: 'rsx-picker-note' }, dict.loading)
                : picker.error
                  ? el('div', { className: 'rsx-picker-note' }, `${dict.listingFailed}${picker.error}`)
                  : el(
                      React.Fragment,
                      null,
                      picker.listing && picker.listing.crumbs.length > 1
                        ? el(
                            'button',
                            {
                              type: 'button',
                              className: 'rsx-picker-row',
                              onClick: () => void loadListing(picker.listing.crumbs[picker.listing.crumbs.length - 2].path),
                            },
                            '↰',
                            el('span', null, dict.parent),
                          )
                        : null,
                      ...(picker.listing && picker.listing.entries.length
                        ? picker.listing.entries
                            .filter((entry) => !entry.hidden)
                            .map((entry) =>
                              el(
                                'button',
                                {
                                  key: entry.path,
                                  type: 'button',
                                  className: 'rsx-picker-row',
                                  title: entry.path,
                                  onClick: () => void loadListing(entry.path),
                                },
                                '📁',
                                el('span', null, entry.name),
                              ),
                            )
                        : [el('div', { key: 'empty', className: 'rsx-picker-note' }, dict.listingEmpty)]),
                    ),
            ),
            el(
              'div',
              { className: 'rsx-picker-foot' },
              el(
                'button',
                {
                  type: 'button',
                  className: 'rsx-btn rsx-btn-primary',
                  onClick: () => void applyPicker(picker.path),
                  disabled: picker.loading || Boolean(picker.error),
                },
                dict.choose,
              ),
              el('span', { className: 'rsx-value', title: picker.path, style: { flex: 1 } }, picker.path),
            ),
          )
        : null

      // A folder switch is asked for once: the row is easy to hit by mistake and
      // the move decides where the Bot's next Session opens.
      const confirmLayer = pending
        ? el(
            'div',
            {
              className: 'rsx-confirm',
              role: 'dialog',
              'aria-modal': 'true',
              onClick: (event) => {
                if (event.target === event.currentTarget) setPending(null)
              },
              onKeyDown: (event) => {
                if (event.key === 'Escape') {
                  event.preventDefault()
                  setPending(null)
                } else if (event.key === 'Enter') {
                  event.preventDefault()
                  void confirmOpen()
                }
              },
            },
            el(
              'div',
              { className: 'rsx-confirm-card' },
              el('div', { className: 'rsx-confirm-title' }, dict.confirmTitle),
              el(
                'div',
                { className: 'rsx-confirm-body' },
                el(
                  'div',
                  { className: 'rsx-line' },
                  el('span', { className: 'rsx-key' }, dict.confirmReq),
                  el('span', { className: 'rsx-value' }, pending.req.title || pending.req.name),
                ),
                el(
                  'div',
                  { className: 'rsx-line' },
                  el('span', { className: 'rsx-key' }, dict.confirmTo),
                  el('span', { className: 'rsx-value' }, pending.target.name),
                ),
                el(
                  'div',
                  { className: 'rsx-line' },
                  el('span', { className: 'rsx-key' }, dict.confirmPath),
                  el('span', { className: 'rsx-value', title: pending.workdir }, pending.workdir),
                ),
              ),
              el('div', { className: 'rsx-confirm-hint' }, dict.confirmHint),
              el(
                'div',
                { className: 'rsx-confirm-foot' },
                el('button', { type: 'button', className: 'rsx-btn', onClick: () => setPending(null) }, dict.cancel),
                el(
                  'button',
                  { type: 'button', className: 'rsx-btn rsx-btn-primary', autoFocus: true, onClick: () => void confirmOpen() },
                  dict.confirmGo,
                ),
              ),
            ),
          )
        : null

      const fixedTarget = targets.find((target) => target.id === fixedBotId)
      const autoLabel = mode === 'auto'
        ? (current ? `${dict.autoFollow} · ${current.name}` : dict.autoUnknown)
        : (fixedTarget ? fixedTarget.name : dict.pickBot)
      const autoWarn = mode === 'auto' ? !current : !fixedTarget
      const count = snapshot ? snapshot.reqs.length : 0

      const botSelect = () => {
        const options = []
        const bots = targets.filter((target) => target.kind === 'bot')
        const rooms = targets.filter((target) => target.kind === 'room')
        if (bots.length) {
          options.push(
            el(
              'optgroup',
              { key: 'bots', label: 'Bots' },
              ...bots.map((target) => el('option', { key: target.id, value: target.id }, target.name)),
            ),
          )
        }
        if (rooms.length) {
          options.push(
            el(
              'optgroup',
              { key: 'rooms', label: 'Groups' },
              ...rooms.map((target) => el('option', { key: target.id, value: target.id }, target.name)),
            ),
          )
        }
        return el(
          'select',
          {
            className: 'rsx-select',
            value: fixedBotId,
            onChange: (event) => setFixedBotId(event.target.value),
            title: dict.pickBot,
          },
          ...options,
        )
      }

      const content = body()

      return el(
        'div',
        { className: 'rsx-panel', ref: panelRoot },
        el('style', null, CSS),
        el(
          'div',
          { className: 'rsx-head' },
          icon(15),
          el('span', { className: 'rsx-title' }, dict.title),
          el('span', { className: 'rsx-count' }, String(count)),
          el('span', { className: 'rsx-spacer' }),
          el(
            'button',
            {
              type: 'button',
              className: 'rsx-btn',
              title: dict.refresh,
              // Same order as the load effect: the list resolves against the
              // team snapshot, so the snapshot has to land first.
              onClick: () => {
                void (async () => {
                  await loadTeam()
                  await refresh()
                })()
              },
              disabled: loading,
            },
            loading ? '…' : '⟳',
          ),
          typeof props?.onCollapse === 'function'
            ? el('button', { type: 'button', className: 'rsx-btn', title: dict.collapse, onClick: () => props.onCollapse() }, '»')
            : null,
        ),
        el(
          'div',
          { className: 'rsx-scope' },
          el(
            'div',
            { className: 'rsx-line' },
            el('span', { className: 'rsx-key' }, dict.mode),
            el(
              'span',
              { className: 'rsx-seg' },
              el(
                'button',
                {
                  type: 'button',
                  className: mode === 'auto' ? 'rsx-seg-btn rsx-seg-btn-on' : 'rsx-seg-btn',
                  onClick: () => setMode('auto'),
                },
                dict.modeAuto,
              ),
              el(
                'button',
                {
                  type: 'button',
                  className: mode === 'fixed' ? 'rsx-seg-btn rsx-seg-btn-on' : 'rsx-seg-btn',
                  onClick: () => setMode('fixed'),
                },
                dict.modeFixed,
              ),
            ),
            mode === 'fixed' ? botSelect() : null,
          ),
          el(
            'div',
            { className: 'rsx-line' },
            el('span', { className: 'rsx-key' }, '→'),
            el('span', { className: autoWarn ? 'rsx-hint' : 'rsx-value' }, autoLabel),
          ),
          el(
            'div',
            { className: 'rsx-line' },
            el('span', { className: 'rsx-key' }, dict.project),
            el('span', { className: 'rsx-value', title: project }, project || '—'),
          ),
          // The Bot sits in one requirement; the list is read from the parent,
          // so say where the rows come from instead of leaving it implicit.
          listProject && listProject !== project
            ? el(
                'div',
                { className: 'rsx-line' },
                el('span', { className: 'rsx-key' }, dict.indexRoot),
                el('span', { className: 'rsx-value', title: listProject }, basename(listProject)),
              )
            : null,
        ),
        el('div', { className: 'rsx-list' }, ...(Array.isArray(content) ? content : [content])),
        message ? el('div', { className: `rsx-msg rsx-msg-${message.kind}` }, message.text) : null,
        el(
          'div',
          { className: 'rsx-foot' },
          el('input', {
            className: 'rsx-input',
            value: draft,
            placeholder: dict.newPlaceholder,
            onChange: (event) => setDraft(event.target.value),
            onKeyDown: (event) => {
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault()
                void create()
              }
            },
            disabled: !project || busy === 'create',
          }),
          el(
            'button',
            {
              type: 'button',
              className: 'rsx-btn rsx-btn-primary',
              onClick: () => void create(),
              disabled: !draft.trim() || !project || Boolean(busy),
            },
            busy === 'create' ? dict.creating : dict.create,
          ),
        ),
        pickerLayer,
        confirmLayer,
      )
    }


    /**
     * The docked panel, for pages that draw their own layout instead of DSH's
     * right column (the DS Bot page does: its panel system is DS Bot's own, so
     * a sidebar tab has no seat there). Collapsed it is a thin tab on the right
     * edge; expanded it is the very same panel, following the most recent
     * Session so auto mode still finds the Bot on screen.
     */
    function ReqDock(props) {
      const [expanded, setExpanded] = React.useState(() => readStored(DOCK_KEY, { expanded: false }).expanded === true)

      React.useEffect(() => {
        writeStored(DOCK_KEY, { expanded })
      }, [expanded])

      // Expanded means a 340px overlay is covering the right edge of the page:
      // tell the Conversation to keep that room, so the transcript and the
      // composer stay centred in what is left instead of running under it.
      React.useEffect(() => {
        if (!expanded) return undefined
        const root = document.documentElement
        root.classList.add('rsx-dock-open')
        return () => root.classList.remove('rsx-dock-open')
      }, [expanded])

      const useSessions = typeof props?.useSessions === 'function' ? props.useSessions : null
      /**
       * The Session on screen, not the freshest one: DSH keeps the displayed
       * Session under `retainedBy.mainView`, while the Bot just left usually
       * owns the newer `updatedAt`. Following freshness would leave the panel
       * on the previous Bot after a switch.
       */
      const selectLatest = (state) => {
        if (!state || !Array.isArray(state.ids)) return ''
        let best = ''
        let bestAt = -1
        for (const id of state.ids) {
          const summary = state.byId?.[id]
          if (!summary || summary.removed || summary.origin === 'subagent') continue
          if ((summary.retainedBy?.mainView ?? 0) > 0) return id
          const at = Number(summary.updatedAt ?? 0)
          if (at > bestAt) {
            best = id
            bestAt = at
          }
        }
        return best
      }
      const latestSessionId = useSessions ? useSessions(selectLatest) : ''
      const latestCwd = useSessions
        ? useSessions((state) => {
            const id = selectLatest(state)
            const summary = id ? state.byId?.[id] : undefined
            return typeof summary?.cwd === 'string' ? summary.cwd : ''
          })
        : ''

      /**
       * The DS Bot page keeps DSH's right column out of sight (and draws no
       * button for it), but the column still renders once it is open. So the
       * tab calls the sidebar's own open instead of standing a second panel up:
       * the same 需求 tab appears in DSH's right column, exactly as on the
       * classic page. A profile without Better Sidebar falls back to the
       * docked panel.
       */
      const summon = () => {
        const sidebar = optional('betterSidebar')
        const column = optional('sidebarRight')
        const layout = optional('layout')
        const scope = latestSessionId ? { sessionId: latestSessionId, cwd: latestCwd } : undefined
        let opened = false
        try {
          column?.show?.(latestSessionId || undefined)
        } catch {
          /* naming the session is a convenience */
        }
        try {
          if (sidebar?.openTab) {
            sidebar.openTab({ type: ENTRY_ID, title: pickDict().title, target: 'right' }, scope)
            opened = true
          }
        } catch {
          opened = false
        }
        if (!opened) {
          try {
            column?.openTab?.(ENTRY_ID, {})
            opened = true
          } catch {
            opened = false
          }
        }
        // Opening a tab focuses it; the column itself may still sit collapsed
        // to its rail, which is what "the tab is there but unreachable" means.
        try {
          if (opened && column?.isExpanded && column.isExpanded() === false) column.toggleExpanded()
        } catch {
          /* the column refused to expand; the tab still opened */
        }
        // DSH 0.3 publishes the column's geometry as `layout` rather than as
        // part of the right-sidebar controller: opening it here is what brings
        // the rail up on a shell whose `sidebarRight` face has no expander.
        try {
          layout?.openRightbar?.(false, false)
        } catch {
          /* a shell without the layout face keeps whatever opened above */
        }
        if (!opened) setExpanded(true)
      }

      if (!expanded) {
        return el(
          'button',
          {
            type: 'button',
            className: 'rsx-tab',
            title: pickDict().expand,
            onClick: summon,
            // Inline as well as the class: the guide capsule DSH draws for a
            // registered tab type sits in a different corner, and this control
            // has to stay a tall strip on the right edge whatever the shell CSS.
            style: {
              position: 'fixed',
              top: '42%',
              right: 0,
              left: 'auto',
              bottom: 'auto',
              zIndex: 2147483000,
              display: 'inline-flex',
              flexDirection: 'column',
              alignItems: 'center',
              gap: 4,
              padding: '10px 6px',
              borderRadius: '10px 0 0 10px',
              cursor: 'pointer',
              border: '1px solid var(--dsw-alias-border-l2, rgba(128,128,128,.35))',
              borderRight: 0,
              background: 'var(--dsw-alias-bg-overlay, var(--dsw-alias-bg-layer-1, #1b1b1d))',
              color: 'var(--dsw-alias-label-primary, #eaeaea)',
              font: 'inherit',
              fontSize: 11,
              boxShadow: '-4px 0 16px rgba(0,0,0,.2)',
            },
          },
          icon(15),
          el('span', null, pickDict().title),
        )
      }

      return el(
        'div',
        {
          className: 'rsx-dock',
          style: {
            position: 'fixed',
            top: 0,
            right: 0,
            bottom: 0,
            width: 340,
            maxWidth: '100vw',
            zIndex: 2147483000,
            display: 'flex',
            flexDirection: 'column',
            background: 'var(--dsw-alias-bg-base, #141416)',
            borderLeft: '1px solid var(--dsw-alias-border-l2, rgba(128,128,128,.35))',
            boxShadow: '-8px 0 28px rgba(0,0,0,.24)',
            color: 'var(--dsw-alias-label-primary, #eaeaea)',
          },
        },
        el(ReqPanel, {
          sessionId: latestSessionId,
          cwd: latestCwd,
          onCollapse: () => setExpanded(false),
        }),
      )
    }

    /* -------------------------------------------------------------- plugin -- */

    /**
     * Register the tab with whatever Better Sidebar instance is in hand. A
     * second call after a successful one is a no-op: the registry refuses a
     * duplicate id and this half must never unregister the live tab.
     */
    const registerTabOn = (sidebar) => {
      if (!sidebar?.registerTab) return null
      try {
        return sidebar.registerTab({
          id: ENTRY_ID,
          title: () => pickDict().title,
          description: () => pickDict().description,
          icon: (size) => icon(size ?? 15),
          order: 60,
          single: true,
          component: ReqPanel,
        })
      } catch (error) {
        // A shell that refuses the descriptor leaves the docked panel as the
        // only entry, which is still a working panel.
        return null
      }
    }

    /** Mount the docked panel into the frame-wide overlay list slot. */
    const installDock = () => {
      const slots = optional('slots')
      if (!slots?.inject || !slots?.register) return null
      return slots.inject('shell.overlay', () =>
        slots.register(
          {
            name: 'shell.overlay',
            id: 'req-switcher-dock',
            order: 200,
            label: () => pickDict().title,
          },
          ReqDock,
        ),
      )
    }

    return {
      apply(ctx) {
        pluginCtx = ctx
        let disposeTab = null
        let disposeDock = null
        let disposeInjected = null
        let timer = null
        let ticks = 0

        /**
         * The sidebar service is published by another plugin, and reading it
         * from this plugin's own context only works when it is already there.
         * DSH 0.3 makes that race visible: the activation order flipped, so a
         * one-shot `ctx.get('betterSidebar')` finds nothing and the tab never
         * registers (the dock still did, which is how the panel kept working
         * while the tab vanished from the + list). `ctx.inject` is the
         * documented consumer path: it re-runs when the service appears and
         * disposes the registration when it goes away.
         */
        try {
          disposeInjected = ctx.inject(['betterSidebar'], (scope) => {
            let sidebar
            try {
              sidebar = scope?.get ? scope.get('betterSidebar') : scope?.betterSidebar
            } catch {
              sidebar = undefined
            }
            if (!sidebar?.registerTab || disposeTab) return undefined
            const dispose = registerTabOn(sidebar)
            if (!dispose) return undefined
            disposeTab = dispose
            return () => {
              if (disposeTab === dispose) disposeTab = null
            }
          })
        } catch {
          // A shell without `ctx.inject` falls through to the timer below.
          disposeInjected = null
        }

        // Both entries mount the same panel: the sidebar tab where DSH draws its
        // right column, the docked panel everywhere else (the DS Bot page).
        const attempt = () => {
          if (!disposeTab) {
            const dispose = registerTabOn(optional('betterSidebar'))
            if (dispose) disposeTab = dispose
          }
          if (!disposeDock) {
            const dispose = installDock()
            if (dispose) disposeDock = dispose
          }
          return Boolean(disposeTab && disposeDock)
        }

        if (!attempt()) {
          timer = setInterval(() => {
            ticks += 1
            // The dock needs no third-party service, the tab needs Better
            // Sidebar: keep trying for a while, then settle for what mounted.
            if (attempt() || (disposeTab && disposeDock) || ticks > 120) {
              clearInterval(timer)
              timer = null
            }
          }, 500)
        }

        ctx.effect(() => () => {
          if (timer !== null) clearInterval(timer)
          timer = null
          try {
            disposeInjected?.()
          } catch {
            /* the injector may already be gone */
          }
          disposeInjected = null
          for (const dispose of [disposeTab, disposeDock]) {
            try {
              dispose?.()
            } catch {
              /* a disposed fiber may refuse */
            }
          }
          disposeTab = null
          disposeDock = null
        }, 'req-switcher: panel entries')
      },
    }
  },
})
