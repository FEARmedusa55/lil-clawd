import { expect, test } from 'claude-code/testing'

const cell = (maxColumns: number) =>
  ({
    plugin: 'clawd-buddy',
    component: 'BesidePrompt',
    requestId: 'beside',
    surface: 'desktop',
    props: { maxColumns, floatRows: 20, floatColumns: 80, isWorking: false, view: {} },
  }) as const

test('Clawd follows a tool call that works, then one that fails', async ($, on) => {
  const seen: unknown[] = []
  let isFailing = false
  on('state.set', (_, e, next) => {
    seen.push(e.value)
    return next(e)
  })
  on('tool.call', () => (isFailing ? { isError: true, result: 'no' } : { result: {} }) as never)

  await $.tool.call({ tool: 'Read', file_path: '/a' })
  expect(seen).toEqual(['reading', 'thinking'])

  isFailing = true
  await $.tool.call({ tool: 'Bash', command: 'ls' })
  expect(seen).toEqual(['reading', 'thinking', 'working', 'oops'])

  for (const room of [40, 0]) {
    const ui = await $.ui.mount(cell(room))
    expect(await ui.find({ key: 'clawd' })).toBeDefined()

    const looks = new Set<string>()
    for (let i = 0; i < 30; i += 1) {
      await ui.advance(100)
      const boxes = await ui.findAll({ type: 'Box', in: 'clawd' })
      expect(boxes.length).toBeGreaterThan(5)
      looks.add(JSON.stringify(boxes))
    }
    expect(looks.size).toBeGreaterThan(3)
    await ui.unmount()
  }
})

test('Clawd takes no room in the band above the message box', async ($, on) => {
  let asked = 0
  on('ui.render', { component: 'AbovePrompt' }, ($, e, next) => {
    asked += 1
    return next(e)
  })
  const ui = await $.ui.mount({
    ...cell(0),
    component: 'AbovePrompt',
    props: { hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 20, bodyColumns: 80, scroll: { offset: 0, bodyRows: 20 }, view: {} },
  })
  expect(asked).toBe(1)
  await ui.unmount()
})
