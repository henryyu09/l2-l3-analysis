export type Command =
  | { action: 'play' }
  | { action: 'event'; step: -1 | 1 }
  | { action: 'spawn'; step: -1 | 1 }
  | { action: 'seek'; edge: 'begin' | 'end' }
  | { action: 'help' }

export type Key = { key: string; shiftKey: boolean }
type Binding = { key: string; shift?: boolean; command: Command }
export type Shortcut = { keys: string; name: string; bindings: readonly Binding[] }

export const shortcuts: readonly Shortcut[] = [
  { keys: 'Space', name: 'Play or pause', bindings: [
    { key: ' ', command: { action: 'play' } }] },
  { keys: '← / →', name: 'Previous or next event', bindings: [
    { key: 'ArrowLeft', shift: false, command: { action: 'event', step: -1 } },
    { key: 'ArrowRight', shift: false, command: { action: 'event', step: 1 } }] },
  { keys: 'Shift + ← / →', name: 'Previous or next spawn', bindings: [
    { key: 'ArrowLeft', shift: true, command: { action: 'spawn', step: -1 } },
    { key: 'ArrowRight', shift: true, command: { action: 'spawn', step: 1 } }] },
  { keys: 'Home / End', name: 'Start or end of range', bindings: [
    { key: 'Home', command: { action: 'seek', edge: 'begin' } },
    { key: 'End', command: { action: 'seek', edge: 'end' } }] },
  { keys: '?', name: 'Keyboard shortcuts', bindings: [
    { key: '?', command: { action: 'help' } }] },
]

export function command(key: Key): Command | undefined {
  for (const shortcut of shortcuts) {
    for (const binding of shortcut.bindings) {
      if (key.key === binding.key && (binding.shift === undefined || key.shiftKey === binding.shift)) return binding.command
    }
  }
}
