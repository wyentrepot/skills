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
        whaleOpen: '需求 · 点一下打开',
        whaleClose: '需求 · 点一下收起',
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
        whaleOpen: 'Requirements · click to open',
        whaleClose: 'Requirements · click to close',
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
/* Edge entry: a whale-girl mascot leaning out from the right wall. The sprite
   is cropped to its own edge, so flush right makes her look like she grips the
   window edge; a click changes her pose and then opens the panel. */
.rsx-whale {
  position: fixed; right: 0; bottom: 92px; z-index: 2147483000;
  display: block; margin: 0; padding: 0; border: 0; background: transparent;
  cursor: pointer; line-height: 0; overflow: visible;
  -webkit-tap-highlight-color: transparent;
  transform-origin: 100% 100%;
  filter: drop-shadow(-3px 4px 6px rgba(0,0,0,.3));
  transition: transform .18s ease;
}
.rsx-whale:hover { transform: scale(1.05); }
.rsx-whale:active { transform: scale(.95); }
.rsx-whale:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary, #4d6bfe); outline-offset: 2px; border-radius: 10px; }
.rsx-whale-pose {
  display: block; transform-origin: 100% 100%;
  animation: rsx-whale-pop .32s cubic-bezier(.34,1.56,.64,1);
}
.rsx-whale-pose img {
  display: block; height: 96px; width: auto;
  pointer-events: none; user-select: none; -webkit-user-drag: none;
  transform-origin: 50% 100%;
  animation: rsx-whale-breathe 4.2s ease-in-out infinite;
}
@keyframes rsx-whale-pop {
  0% { transform: scale(.82) translateY(6px); opacity: .2; }
  100% { transform: scale(1) translateY(0); opacity: 1; }
}
@keyframes rsx-whale-breathe {
  0%, 100% { transform: translateY(0); }
  50% { transform: translateY(-2px); }
}
@media (prefers-reduced-motion: reduce) {
  .rsx-whale, .rsx-whale-pose, .rsx-whale-pose img { animation: none !important; transition: none !important; }
}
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


    /* ---------------------------------------------------------- whale poses -- */

    /**
     * The two edge-entry poses, mapped to the panel's closed/open states:
     *   wall — whole-body peek out from the edge (panel closed),
     *   wave — waving (panel open, standing at the panel's left edge).
     * Sprites come from the MIT-licensed dsh-whale-musume desktop pet
     * (Sutera-Diffusus), cropped to the figure and scaled down to 192px tall;
     * wall keeps its cut edge on the right (mirrored to face into the page) so
     * it hugs the window edge. They live inline as data URIs: the client half is
     * one module with no static route of its own, so an img src is the one URL
     * that always works.
     */
    const WHALE_POSES = {
      wall: 'data:image/webp;base64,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',
      wave: 'data:image/webp;base64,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',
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
            if (column?.openTab) {
              column.openTab(ENTRY_ID, {})
              opened = true
            }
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

      // The whale is the panel's switch: closed she peers out from the window
      // edge (wall), open she stands at the panel's left edge waving; a click
      // toggles the panel either way.
      const dict = pickDict()
      const poseId = expanded ? 'wave' : 'wall'
      const whale = el(
          'button',
          {
            type: 'button',
            className: 'rsx-whale',
            'data-pose': poseId,
            title: expanded ? dict.whaleClose : dict.whaleOpen,
            'aria-label': expanded ? dict.whaleClose : dict.whaleOpen,
            onClick: expanded ? () => setExpanded(false) : summon,
            // Inline as well as the class: the guide capsule DSH draws for a
            // registered tab type sits in a different corner, and the mascot
            // has to stay pinned to the right edge whatever the shell CSS.
            style: {
              position: 'fixed',
              right: expanded ? 'min(340px, 100vw)' : 0,
              bottom: 92,
              left: 'auto',
              top: 'auto',
              zIndex: 2147483000,
              display: 'block',
              margin: 0,
              padding: 0,
              border: 0,
              background: 'transparent',
              cursor: 'pointer',
              lineHeight: 0,
              overflow: 'visible',
              transformOrigin: '100% 100%',
              filter: 'drop-shadow(-3px 4px 6px rgba(0,0,0,.3))',
            },
          },
          el(
            'span',
            {
              key: poseId,
              className: 'rsx-whale-pose',
              style: {
                display: 'block',
                transformOrigin: '100% 100%',
                animation: 'rsx-whale-pop .32s cubic-bezier(.34,1.56,.64,1)',
              },
            },
            el('img', {
              src: WHALE_POSES[poseId],
              alt: '',
              draggable: false,
              style: {
                display: 'block',
                height: 96,
                width: 'auto',
                pointerEvents: 'none',
                userSelect: 'none',
                transformOrigin: '50% 100%',
                animation: 'rsx-whale-breathe 4.2s ease-in-out infinite',
              },
            }),
          ),
        )

      if (!expanded) return whale

      return el(
        React.Fragment,
        null,
        el(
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
        ),
        whale,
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
