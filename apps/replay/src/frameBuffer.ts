import type { Frame } from './plots'

export function frameBuffer() {
  let ahead: Frame | undefined
  return (frame: Frame) => {
    const latest = frame.playing && ahead?.version === frame.version ? ahead : frame
    ahead = frame.playing ? frame : undefined
    return latest
  }
}
