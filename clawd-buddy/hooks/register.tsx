import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Mood } from '../types'
import { COLUMN, ROW } from './clawd'
import { HEIGHT, WIDTH } from './frames'

const COLUMNS = Math.ceil(WIDTH * COLUMN)
const ROWS = Math.ceil(HEIGHT * ROW)

const mood = atom({ plugin: 'clawd-buddy', key: 'mood' } as const, 'idle')

const TOOL_MOODS: Record<string, Mood> = {
  Read: 'reading',
  Grep: 'reading',
  Glob: 'reading',
  WebSearch: 'running',
  WebFetch: 'running',
  Agent: 'running',
  AskUserQuestion: 'waiting',
}

// Every mood change bumps this, so an older timer can tell it is out of date.
let changes = 0

async function feel($: EngineInterface, next: Mood) {
  changes += 1
  await update($, mood, () => next)
}

function feelLater($: EngineInterface, ms: number, next: Mood) {
  const mine = changes
  $.clock.after(ms, () => {
    if (mine === changes) {
      void feel($, next)
      if (next === 'idle') {
        feelLater($, 5 * 60_000, 'asleep')
      }
    }
  })
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await feel($, 'hello')
    feelLater($, 4000, 'idle')
    return next(e)
  })

  on('turn.start', async ($, e, next) => {
    if (e.agentId === undefined) {
      await feel($, 'thinking')
    }
    return next(e)
  })

  on('tool.call', async ($, e, next) => {
    if (e.agentId !== undefined) {
      return next(e)
    }
    await feel($, TOOL_MOODS[e.tool] ?? 'working')
    const result = await next(e)
    if ('isError' in result && result.isError) {
      await feel($, 'oops')
      feelLater($, 3000, 'thinking')
    } else {
      await feel($, 'thinking')
    }
    return result
  })

  on('classic.PermissionRequest', async ($, e, next) => {
    await feel($, 'waiting')
    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    if (e.agentId === undefined) {
      await feel($, e.reason === 'answer' ? 'done' : 'stopped')
      feelLater($, 5000, 'idle')
    }
    return next(e)
  })

  on('ui.render', { component: 'BesidePrompt' }, async ($, e, next) => {
    // The terminal draws whole cells only, too coarse for the sprites.
    if (e.surface !== 'desktop') {
      return next(e)
    }
    const now = await read($, mood)
    const { Box, Client } = $.ui.resolve(e)
    const clawd = <Client key="clawd" module="./clawd.tsx" props={{ mood: now }} width={COLUMNS} height={ROWS} />

    // In the margin beside the message box; with no room there, floating above its right end.
    return e.props.maxColumns >= COLUMNS ? (
      <Box mono width={COLUMNS} height={ROWS}>
        {clawd}
      </Box>
    ) : (
      <Box mono width={0} height={1}>
        <Box position="absolute" anchor="above" right={0} width={COLUMNS} height={ROWS}>
          {clawd}
        </Box>
      </Box>
    )
  })
}
