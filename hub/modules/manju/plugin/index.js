/**
 * AI 漫剧本地流水线 · DSH 插件（Host 侧）。
 *
 * 职责：在当前 agent 上注册 manju_* 工具，把对话指令转成对本地 Python 引擎的调用。
 * 引擎本体在 `~/AI-Hub/hub/modules/manju/engine`（已迁入工作台），脚本、素材、流程、skill 全部在本机。
 *
 * 宿主面（全部经窄声明消费）：
 *   tools（agent scoped 注册）、agent/created、agent/disposed。
 */

import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

// 引擎位置：迁入工作台后跟着模块走（~/AI-Hub/hub/modules/manju/engine）。
// 仍可用 MANJU_ENGINE_DIR 覆盖，以兼容旧的本地部署。
// plugin/index.js -> plugin -> manju -> modules -> hub -> AI-Hub
const MODULE_DIR = dirname(dirname(fileURLToPath(import.meta.url)))
const ENGINE_DIR = process.env.MANJU_ENGINE_DIR
  ? resolve(process.env.MANJU_ENGINE_DIR)
  : resolve(MODULE_DIR, 'engine')

// 运行数据根目录。macOS TCC 会阻止 launchd 进程访问 ~/Documents，
// 所以真正被守护进程写入的是 ~/.manju；这里两个都认。
const RUNTIME_ROOT = process.env.MANJU_ROOT
  ? resolve(process.env.MANJU_ROOT)
  : join(homedir(), '.manju')

// 解释器：工作台 .venv 优先（铁律：依赖装在工作台），回落引擎自带 .venv
const HUB_ROOT = resolve(dirname(dirname(dirname(MODULE_DIR))))
const HUB_VENV_PYTHON = join(HUB_ROOT, '.venv', 'bin', 'python')
const ENGINE_VENV_PYTHON = join(ENGINE_DIR, '.venv', 'bin', 'python')
const PYTHON = existsSync(HUB_VENV_PYTHON) ? HUB_VENV_PYTHON : ENGINE_VENV_PYTHON

// ---------------------------------------------------------------- 引擎调用

function runCli(args, { timeoutMs = 6 * 60 * 60 * 1000 } = {}) {
  return new Promise((resolvePromise) => {
    if (!existsSync(PYTHON)) {
      resolvePromise({
        code: 127,
        stdout: '',
        stderr: `找不到引擎解释器：${PYTHON}\n请先执行：cd "${ENGINE_DIR}" && uv venv --python 3.13 .venv`,
      })
      return
    }
    const child = spawn(PYTHON, ['-m', 'manju.cli', ...args], {
      cwd: ENGINE_DIR,
      env: {
        ...process.env,
        PYTHONUNBUFFERED: '1',
        MANJU_ROOT: process.env.MANJU_ROOT || RUNTIME_ROOT,
      },
    })
    let stdout = ''
    let stderr = ''
    const timer = setTimeout(() => {
      stderr += `\n[插件] 超时 ${Math.round(timeoutMs / 60000)} 分钟，已终止子进程。`
      child.kill('SIGTERM')
    }, timeoutMs)
    child.stdout.on('data', (d) => { stdout += d.toString() })
    child.stderr.on('data', (d) => { stderr += d.toString() })
    child.on('error', (e) => {
      clearTimeout(timer)
      resolvePromise({ code: 1, stdout, stderr: String(e) })
    })
    child.on('close', (code) => {
      clearTimeout(timer)
      resolvePromise({ code: code ?? 1, stdout, stderr })
    })
  })
}

function parseJson(text) {
  const trimmed = (text || '').trim()
  if (!trimmed) return null
  try {
    return JSON.parse(trimmed)
  } catch { /* fallthrough */ }
  // 引擎可能在 JSON 前后夹带日志行，取最后一个完整 JSON 块
  const start = trimmed.indexOf('{')
  const end = trimmed.lastIndexOf('}')
  if (start >= 0 && end > start) {
    try {
      return JSON.parse(trimmed.slice(start, end + 1))
    } catch { /* fallthrough */ }
  }
  return null
}

async function cli(args, opts) {
  const r = await runCli(args, opts)
  const parsed = parseJson(r.stdout)
  if (parsed !== null) return { ok: r.code === 0, code: r.code, data: parsed, stderr: r.stderr }
  return {
    ok: r.code === 0,
    code: r.code,
    data: { raw: (r.stdout || '').slice(-4000) },
    stderr: r.stderr,
  }
}

// ---------------------------------------------------------------- 工具定义

const jsonOutput = (extraProps = {}) => ({
  schema: {
    type: 'object',
    properties: {
      ok: { type: 'boolean', description: '是否成功' },
      ...extraProps,
    },
    required: ['ok'],
  },
  render: (_args, value) => [
    { type: 'text', text: typeof value === 'string' ? value : JSON.stringify(value, null, 2) },
  ],
})

const str = (description) => ({ type: 'string', description })
const bool = (description) => ({ type: 'boolean', description })

const TOOLS = [
  {
    name: 'manju_doctor',
    description:
      '检查 AI 漫剧流水线环境：ComfyUI 是否在运行、本地 LLM 是否可用、ffmpeg 是否就绪、swap 占用、已有项目列表。' +
      '开始任何漫剧任务前先调用它。',
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    output: jsonOutput({ report: { type: 'object' } }),
    run: () => cli(['doctor', '--json']),
  },
  {
    name: 'manju_script',
    description:
      '为 AI 漫剧生成剧本真源：人物表（含连续性锁与音色）、场景表、道具表、带时长的节拍。' +
      '这是流水线第一阶段的产物，后续分镜基于它。',
    parameters: {
      type: 'object',
      properties: {
        theme: str('主题或一句话创意'),
        project: str('项目名（用于分目录存放产物）'),
        genre: str('题材，如「都市写实剧情」'),
        tone: str('基调，如「写实、克制、有温度」'),
        seconds: { type: 'number', description: '目标总时长（秒），建议 60' },
        characters: str('主要人物提示，如「小陈（28岁外卖骑手）、白发老人（70岁）」'),
        conflict: str('核心冲突的一句话描述'),
      },
      required: ['theme', 'project'],
      additionalProperties: false,
    },
    output: jsonOutput({ path: str('剧本文件路径'), title: str('剧名') }),
    run: (a) => cli([
      'script', a.theme,
      '--project', a.project,
      '--genre', a.genre ?? '都市写实剧情',
      '--tone', a.tone ?? '写实、克制、有温度',
      '--seconds', String(a.seconds ?? 60),
      '--characters', a.characters ?? '2-3 个核心人物',
      '--conflict', a.conflict ?? '一个具体且可视化的矛盾',
    ]),
  },
  {
    name: 'manju_storyboard',
    description:
      '把剧本转成逐镜分镜表：景别、机位、运镜、时长、画面提示词（英文）、运动提示词（英文，只写运动）、' +
      '衔接链 continuity_from，并自动校验断链、未知角色、台词超时等问题。这是流水线唯一真源。',
    parameters: {
      type: 'object',
      properties: {
        project: str('项目名'),
        aspect: { type: 'string', enum: ['vertical', 'horizontal'], description: '画幅，默认竖屏' },
      },
      required: ['project'],
      additionalProperties: false,
    },
    output: jsonOutput({
      summary: { type: 'object' },
      problems: { type: 'array', items: { type: 'string' } },
      path: str('分镜文件路径'),
    }),
    run: (a) => cli(['storyboard', '--project', a.project, '--aspect', a.aspect ?? 'vertical']),
  },
  {
    name: 'manju_keyframes',
    description:
      '为分镜生成写实关键帧图片（FLUX.1-dev，本地）。按画幅分别出图，竖屏 832x1200、横屏 1200x832。' +
      '可以只出某几镜（--only）。',
    parameters: {
      type: 'object',
      properties: {
        project: str('项目名'),
        aspect: { type: 'string', enum: ['vertical', 'horizontal'] },
        only: { type: 'array', items: { type: 'string' }, description: '只生成指定镜头 id，如 ["S01","S02"]' },
        force: bool('已存在时强制重出'),
      },
      required: ['project'],
      additionalProperties: false,
    },
    output: jsonOutput({ count: { type: 'number' }, made: { type: 'array', items: { type: 'string' } } }),
    run: (a) => cli([
      'keyframes', '--project', a.project, '--aspect', a.aspect ?? 'vertical',
      ...(a.only?.length ? ['--only', ...a.only] : []),
      ...(a.force ? ['--force'] : []),
    ]),
  },
  {
    name: 'manju_video',
    description:
      '把关键帧转成视频片段（Wan2.2 TI2V-5B，本地）。自动维持无缝衔接链：上一镜的最后一帧会被抽出来，' +
      '逐像素作为下一镜的首帧。断点续跑，已存在的片段会跳过。单镜耗时较长（本机约 6-13 分钟）。',
    parameters: {
      type: 'object',
      properties: {
        project: str('项目名'),
        aspect: { type: 'string', enum: ['vertical', 'horizontal'] },
        tier: {
          type: 'string',
          enum: ['fast', 'quality', 'long'],
          description: 'fast=4步Turbo(默认) quality=4步Turbo 720p long=8步原始',
        },
        force: bool('重出已存在的片段'),
      },
      required: ['project'],
      additionalProperties: false,
    },
    output: jsonOutput({
      clips: { type: 'number' },
      total_seconds_taken: { type: 'number' },
      chain: { type: 'array', items: { type: 'object' } },
    }),
    run: (a) => cli([
      'video', '--project', a.project, '--aspect', a.aspect ?? 'vertical',
      '--tier', a.tier ?? 'fast',
      ...(a.force ? ['--force'] : []),
    ]),
  },
  {
    name: 'manju_assemble',
    description:
      '把视频片段装配成最终成片：拼接（0.3秒交叉淡化）+ 自动生成中文字幕 + 混音 + 缩放到交付分辨率。' +
      '竖屏输出 1080x1920 到 output/vertical，横屏 1920x1080 到 output/horizontal。',
    parameters: {
      type: 'object',
      properties: {
        project: str('项目名'),
        aspect: { type: 'string', enum: ['vertical', 'horizontal'] },
        crossfade: { type: 'number', description: '交叉淡化秒数，默认 0.3' },
      },
      required: ['project'],
      additionalProperties: false,
    },
    output: jsonOutput({
      video: str('成片路径'),
      srt: str('字幕路径'),
      cover: str('封面路径'),
      duration: { type: 'number' },
    }),
    run: (a) => cli([
      'assemble', '--project', a.project, '--aspect', a.aspect ?? 'vertical',
      '--crossfade', String(a.crossfade ?? 0.3),
    ]),
  },
  {
    name: 'manju_status',
    description: '查看某个 AI 漫剧项目的当前进度：各阶段产物、镜头数与总时长、已生成片段、成片列表。',
    parameters: {
      type: 'object',
      properties: { project: str('项目名') },
      required: ['project'],
      additionalProperties: false,
    },
    output: jsonOutput({}),
    run: (a) => cli(['status', '--project', a.project]),
  },
  {
    name: 'manju_probe',
    description:
      '探测本地视频模型的真实能力边界：不同分辨率、帧数、步数下的实测耗时与产物。' +
      '用来确定「单次最长」与「最清晰」两个档位的参数。',
    parameters: {
      type: 'object',
      properties: {
        aspect: { type: 'string', enum: ['vertical', 'horizontal'] },
        quick: bool('只跑最小一格'),
      },
      additionalProperties: false,
    },
    output: jsonOutput({ path: str('结果文件路径'), result: { type: 'object' } }),
    run: (a) => cli([
      'probe', '--aspect', a.aspect ?? 'vertical',
      ...(a.quick ? ['--quick'] : []),
    ], { timeoutMs: 12 * 60 * 60 * 1000 }),
  },
  {
    name: 'manju_models',
    description:
      '查看本地模型资产状态：已装模型、下载进度（MLX 视频引擎 / IP-Adapter 角色一致性）、' +
      '哪些还没下完。后台下载由 launchd 守护，断了会自动续传。',
    parameters: {
      type: 'object',
      properties: {},
      additionalProperties: false,
    },
    output: jsonOutput({ models: { type: 'object' } }),
    run: async () => {
      const r = await cli(['models', '--json'])
      return r
    },
  },
  {
    name: 'manju_daemon',
    description:
      '启动/停止/查询后台流水线守护（launchd 托管）：会自动补关键帧、出视频片段、装配成片，' +
      '进程被杀或断电后自动恢复。适合把长任务交给后台。',
    parameters: {
      type: 'object',
      properties: {
        action: {
          type: 'string',
          enum: ['status', 'start', 'stop'],
          description: 'status=查询状态 start=启动 stop=停止',
        },
        project: str('项目名'),
        aspect: { type: 'string', enum: ['vertical', 'horizontal'] },
      },
      required: ['action'],
      additionalProperties: false,
    },
    output: jsonOutput({ state: str('守护状态'), detail: { type: 'object' } }),
    run: (a) => cli([
      'daemon', a.action,
      '--project', a.project ?? '试播集01',
      '--aspect', a.aspect ?? 'vertical',
    ], { timeoutMs: 120000 }),
  },
]

// ---------------------------------------------------------------- 注册

function agentCtxGet(agent, name) {
  const agentCtx = agent?.ctx
  if (agentCtx === undefined || agentCtx === null) return undefined
  const get = agentCtx.get
  if (typeof get === 'function') {
    try { return get.call(agentCtx, name) } catch { return undefined }
  }
  return agentCtx[name]
}

export function apply(ctx) {
  const registry = ctx.get?.('agents')
  const disposers = new Map()

  const install = (agent) => {
    if (!agent || disposers.has(agent.id)) return
    const tools = agentCtxGet(agent, 'tools')
    if (!tools || typeof tools.register !== 'function') return
    const offs = []
    for (const tool of TOOLS) {
      const off = tools.register({
        name: tool.name,
        description: tool.description,
        parameters: tool.parameters,
        output: tool.output,
        execute: async (args) => {
          try {
            const r = await tool.run(args ?? {})
            const data = r.data ?? {}
            return {
              ok: Boolean(r.ok && data.ok !== false),
              ...data,
              ...(r.stderr ? { stderr: r.stderr.slice(-2000) } : {}),
            }
          } catch (e) {
            return { ok: false, error: String(e) }
          }
        },
      })
      if (typeof off === 'function') offs.push(off)
    }
    disposers.set(agent.id, offs)
    ctx.logger?.info?.(`[ai-comic-drama] 已为 agent ${agent.id} 注册 ${TOOLS.length} 个漫剧工具`)
  }

  const uninstall = (agent) => {
    const offs = disposers.get(agent?.id)
    if (!offs) return
    for (const off of offs.reverse()) { try { off() } catch { /* 幂等 */ } }
    disposers.delete(agent.id)
  }

  const onCreated = (payload) => install(payload?.agent)
  const onDisposed = (payload) => uninstall(payload?.agent)

  const offs = []
  if (typeof ctx.on === 'function') {
    const o1 = ctx.on('agent/created', onCreated)
    const o2 = ctx.on('agent/disposed', onDisposed)
    if (typeof o1 === 'function') offs.push(o1)
    if (typeof o2 === 'function') offs.push(o2)
  }

  // 兜底：注册时已存在的 agent
  try {
    const roots = registry?.roots?.()
    if (Array.isArray(roots)) for (const a of roots) install(a)
  } catch { /* 忽略 */ }

  ctx.logger?.info?.('[ai-comic-drama] 漫剧流水线插件已加载（引擎目录 ' + ENGINE_DIR + '）')

  return () => {
    for (const off of offs.reverse()) { try { off() } catch { /* 幂等 */ } }
    for (const [, list] of disposers) {
      for (const off of list.reverse()) { try { off() } catch { /* 幂等 */ } }
    }
    disposers.clear()
  }
}

export const inject = ['tools']
