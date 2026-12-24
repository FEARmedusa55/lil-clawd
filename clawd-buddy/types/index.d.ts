export type Mood =
  | 'hello'
  | 'idle'
  | 'asleep'
  | 'thinking'
  | 'working'
  | 'reading'
  | 'running'
  | 'waiting'
  | 'oops'
  | 'done'
  | 'stopped'

declare module 'claude-code' {
  interface PluginState {
    'clawd-buddy': { mood: Mood }
  }
}
