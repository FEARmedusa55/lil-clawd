import type { ClientModule } from 'claude-code'

import type { Mood } from '../types'
import { HEIGHT, SPRITES } from './frames'

// One sprite pixel in character cells: about 2 screen pixels each way in the app's code font.
export const COLUMN = 0.28
export const ROW = 0.11

type Playing = { mood: Mood; frame: number }

const Clawd: ClientModule<{ mood: Mood }, Playing> = ({ mood }, surface) => {
  const { Box } = surface.elements
  const playing = surface.state

  if (playing === undefined) {
    surface.every(1000 / 12, () => {
      const now = surface.state
      const isResting = now?.mood === 'idle' || now?.mood === 'asleep'
      if (now && (surface.isWindowFocused || !isResting)) {
        surface.setState({ ...now, frame: now.frame + 1 })
      }
    })
  }
  if (playing?.mood !== mood) {
    surface.setState({ mood, frame: 0 })
  }

  const { palette, frames } = SPRITES[mood]
  const frame = playing?.mood === mood ? playing.frame : 0
  const boxes = frames[frame % frames.length] ?? []
  const drawn = []
  for (let i = 0; i < boxes.length; i += 5) {
    const [x = 0, y = 0, width = 0, height = 0, color = 0] = boxes.slice(i, i + 5)
    drawn.push(
      <Box
        position="absolute"
        left={x * COLUMN}
        bottom={(HEIGHT - y - height) * ROW}
        width={width * COLUMN}
        height={height * ROW}
        backgroundColor={palette[color]}
      />,
    )
  }
  return (
    <Box width="100%" height="100%">
      {drawn}
    </Box>
  )
}

export default Clawd
