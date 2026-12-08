/* AI 漫剧本地流水线 · 客户端面板。
 *
 * 在 tool.call.toolview 槽位注册 manju_* 工具的专用结果卡片：
 * 把生成长跑操作的原始 JSON 折叠成可读的进度/产物摘要。
 *
 * 只使用宿主主题令牌（--dsw-alias-*），不引入任何 Client 包。
 */

window.__ModuleLoader__.load({
  id: '@local/ai-comic-drama',
  factory(require) {
    const React = require('react')
    const h = React.createElement
    const { useState } = React

    const TITLES = {
      manju_doctor: '环境自检',
      manju_script: '生成剧本',
      manju_storyboard: '生成分镜',
      manju_keyframes: '生成关键帧',
      manju_video: '生成视频片段',
      manju_assemble: '拼装成片',
      manju_status: '项目状态',
      manju_probe: '能力探测',
    }

    const STATE_LABEL = {
      preparing: '准备中',
      running: '进行中',
      success: '完成',
      attention: '需确认',
      error: '失败',
      stopped: '已中断',
      unknown: '待核对',
    }

    const DOT_CLASS = {
      preparing: 'mjd-dot mjd-dot--idle',
      running: 'mjd-dot mjd-dot--ongoing',
      success: 'mjd-dot mjd-dot--done',
      attention: 'mjd-dot mjd-dot--warning',
      error: 'mjd-dot mjd-dot--error',
      stopped: 'mjd-dot mjd-dot--idle',
      unknown: 'mjd-dot mjd-dot--warning',
    }

    function parseResult(props) {
      if (props.phase !== 'result') return null
      const block = props.block
      const raw = (block.content || [])
        .map((item) => (item.type === 'text' ? item.text : JSON.stringify(item, null, 2)))
        .join('\n')
      try {
        return { raw, value: JSON.parse(raw) }
      } catch {
        return { raw, value: null }
      }
    }

    function factsOf(value) {
      const facts = []
      if (!value || typeof value !== 'object') return facts
      const push = (label, v) => {
        if (v === undefined || v === null || v === '') return
        facts.push({ label, value: String(v) })
      }
      push('项目', value.project)
      push('剧名', value.title)
      push('镜头数', value.summary && value.summary.shots)
      push('总时长', value.summary && value.summary.total_seconds !== undefined
        ? `${value.summary.total_seconds}s` : undefined)
      push('关键剧情镜', value.summary && value.summary.key_moments)
      push('片段数', value.clips)
      push('生成耗时', value.total_seconds_taken !== undefined
        ? `${value.total_seconds_taken}s` : undefined)
      push('成片', value.video)
      push('字幕', value.srt)
      push('封面', value.cover)
      push('分辨率', value.resolution)
      push('时长', value.duration !== undefined ? `${value.duration}s` : undefined)
      push('产物数', value.count)
      push('路径', value.path)
      push('画幅', value.aspect)
      return facts
    }

    function ManjuToolCard(props) {
      const disclosure = props.useDisclosure()
      const [view, setView] = useState('result')
      const title = TITLES[props.toolName] || props.toolName
      const parsed = parseResult(props)

      let state = 'running'
      let summary = '等待返回结果'
      let facts = []
      let problems = []

      if (props.phase === 'preparing') {
        state = 'preparing'
        summary = '正在准备调用参数'
      } else if (props.phase === 'start') {
        state = 'running'
        summary = '本地生成中，视频环节单镜可能需要数分钟'
      } else if (parsed) {
        const value = parsed.value
        if (props.block && props.block.isError) {
          state = 'error'
          summary = '执行失败，请查看详情'
        } else if (value && typeof value.ok === 'boolean') {
          state = value.ok ? 'success' : 'attention'
          summary = value.ok ? '完成' : '完成但有需确认项'
          facts = factsOf(value)
          if (Array.isArray(value.problems) && value.problems.length) {
            problems = value.problems
            state = 'attention'
          }
          if (value.stderr) summary = '完成，但有告警信息'
        } else {
          state = 'unknown'
          summary = '结果格式无法识别，请查看原始详情'
        }
      }

      const available = props.phase !== 'preparing'

      return h('section', { className: 'mjd-card', 'data-state': state, 'aria-label': title },
        h('button', {
          type: 'button',
          className: 'mjd-card__heading',
          disabled: !available,
          'aria-expanded': available ? disclosure.expanded : undefined,
          onClick: disclosure.toggle,
        },
          h('span', { className: DOT_CLASS[state] }),
          h('strong', { className: 'mjd-card__title' }, title),
          h('span', { className: 'mjd-card__state' }, STATE_LABEL[state]),
        ),
        h('p', { className: 'mjd-card__summary' }, summary),
        available && disclosure.expanded && h('div', { className: 'mjd-card__body' },
          facts.length > 0 && h('dl', { className: 'mjd-facts' },
            facts.map((f) => h('div', { key: f.label, className: 'mjd-fact' },
              h('dt', null, f.label),
              h('dd', null, f.value),
            )),
          ),
          problems.length > 0 && h('div', { className: 'mjd-problems' },
            h('h4', null, `待确认问题（${problems.length}）`),
            h('ul', null, problems.map((p, i) => h('li', { key: i }, p))),
          ),
          h('div', { className: 'mjd-tabs' },
            h('button', {
              type: 'button',
              className: 'mjd-tab' + (view === 'result' ? ' mjd-tab--on' : ''),
              onClick: () => setView('result'),
            }, '结果'),
            h('button', {
              type: 'button',
              className: 'mjd-tab' + (view === 'raw' ? ' mjd-tab--on' : ''),
              onClick: () => setView('raw'),
            }, '原始数据'),
          ),
          view === 'result'
            ? h('p', { className: 'mjd-detail' }, facts.length ? '详见上方字段。' : summary)
            : h('pre', { className: 'mjd-raw' }, (parsed && parsed.raw) || '尚无结果'),
          props.inspect && h('button', {
            type: 'button', className: 'mjd-inspect', onClick: props.inspect,
          }, '查看调用轨迹'),
        ),
      )
    }

    const style = h('style', null, `
.mjd-card{--mjd-fg:var(--dsw-alias-text-primary,#e6e6e6);--mjd-muted:var(--dsw-alias-text-secondary,#9a9a9a);--mjd-line:var(--dsw-alias-border-color,rgba(127,127,127,.28));--mjd-ok:var(--dsw-alias-success,#3fb950);--mjd-warn:var(--dsw-alias-warning,#d29922);--mjd-err:var(--dsw-alias-danger,#f85149);display:flex;flex-direction:column;gap:6px;padding:10px 12px;border:1px solid var(--mjd-line);border-radius:10px;color:var(--mjd-fg);font-size:13px;line-height:1.55}
.mjd-card__heading{display:flex;align-items:center;gap:8px;background:none;border:0;padding:0;color:inherit;font:inherit;cursor:pointer;text-align:left}
.mjd-card__heading:disabled{cursor:default;opacity:.7}
.mjd-card__title{flex:0 0 auto}
.mjd-card__state{margin-left:auto;color:var(--mjd-muted);font-size:12px}
.mjd-card__summary{margin:0;color:var(--mjd-muted)}
.mjd-card__body{display:flex;flex-direction:column;gap:8px;margin-top:2px}
.mjd-dot{width:8px;height:8px;border-radius:50%;background:var(--mjd-muted);flex:0 0 auto}
.mjd-dot--done{background:var(--mjd-ok)}.mjd-dot--ongoing{background:var(--mjd-warn)}.mjd-dot--warning{background:var(--mjd-warn)}.mjd-dot--error{background:var(--mjd-err)}
.mjd-facts{display:grid;grid-template-columns:auto 1fr;gap:4px 12px;margin:0;font-size:12px}
.mjd-fact{display:contents}.mjd-fact dt{color:var(--mjd-muted)}.mjd-fact dd{margin:0;word-break:break-all}
.mjd-problems{border:1px solid var(--mjd-warn);border-radius:8px;padding:8px 10px;font-size:12px}
.mjd-problems h4{margin:0 0 6px;font-size:12px;color:var(--mjd-warn)}
.mjd-problems ul{margin:0;padding-left:18px}
.mjd-tabs{display:flex;gap:6px}
.mjd-tab{background:none;border:1px solid var(--mjd-line);border-radius:6px;padding:2px 10px;color:var(--mjd-muted);font:inherit;font-size:12px;cursor:pointer}
.mjd-tab--on{color:var(--mjd-fg);border-color:var(--mjd-fg)}
.mjd-detail{margin:0;font-size:12px;color:var(--mjd-muted)}
.mjd-raw{margin:0;max-height:320px;overflow:auto;font-size:11px;white-space:pre-wrap;word-break:break-all;background:rgba(127,127,127,.08);padding:8px;border-radius:6px}
.mjd-inspect{align-self:flex-start;background:none;border:1px solid var(--mjd-line);border-radius:6px;padding:2px 10px;color:var(--mjd-muted);font:inherit;font-size:12px;cursor:pointer}
`)

    function apply(host) {
      const offs = []
      host.slots.inject('tool.call.toolview', () => {
        const registered = Object.keys(TITLES).map((key) =>
          host.slots.register({ name: 'tool.call.toolview', key },
            (props) => h('div', { className: 'mjd-wrap' }, style, h(ManjuToolCard, props))))
        offs.push(...registered)
        return () => { for (const off of registered.reverse()) off() }
      })
      return () => { for (const off of offs.reverse()) { try { off() } catch { /* noop */ } } }
    }

    return { inject: ['slots'], apply }
  },
})
