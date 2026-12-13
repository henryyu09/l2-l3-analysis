import { sliceName, slicePages, type DayStamp, type ExportFormat, type Slice } from './export.ts'

// One response owns the replay snapshot. Yield the suggested name before the
// document so cancellation stops the stream without opening a file.
export async function* sliceDocument(chunks: AsyncIterable<string>, day: DayStamp, format: ExportFormat) {
  const pages = slicePages(day, format)
  let first = true, complete = false, buffer = ''
  for await (const chunk of chunks) {
    let offset = 0
    for (let end = chunk.indexOf('\n'); end >= 0; end = chunk.indexOf('\n', offset)) {
      const line = buffer + chunk.slice(offset, end)
      buffer = ''
      offset = end + 1
      if (complete) throw Error('Unexpected slice page')
      const page: Slice = JSON.parse(line)
      if (first) {
        yield sliceName(day, format, page.start, page.end)
        yield pages.head()
        first = false
      }
      yield pages.page(page.rows)
      complete = page.next === null
    }
    buffer += chunk.slice(offset)
  }
  if (buffer || !complete) throw Error('Incomplete day slice')
  yield pages.tail()
}
