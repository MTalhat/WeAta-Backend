import React from 'react'

function renderInlineMarkdown(text: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = []
  const re = /(\*\*\*(.+?)\*\*\*|\*\*(.+?)\*\*|__(.+?)__|`([^`]+)`|\*([^*\n]+)\*)/g
  let last = 0
  let match: RegExpExecArray | null
  let key = 0
  while ((match = re.exec(text)) !== null) {
    if (match.index > last) nodes.push(text.slice(last, match.index))
    if (match[2] !== undefined) {
      nodes.push(<strong key={key++} className="font-semibold italic text-white">{match[2]}</strong>)
    } else if (match[3] !== undefined) {
      nodes.push(<strong key={key++} className="font-semibold text-white">{match[3]}</strong>)
    } else if (match[4] !== undefined) {
      nodes.push(<strong key={key++} className="font-semibold text-white">{match[4]}</strong>)
    } else if (match[5] !== undefined) {
      nodes.push(<code key={key++} className="px-1.5 py-0.5 rounded bg-slate-950/90 border border-slate-700 text-cyan-300 font-mono text-[12px]">{match[5]}</code>)
    } else if (match[6] !== undefined) {
      nodes.push(<em key={key++} className="italic">{match[6]}</em>)
    }
    last = re.lastIndex
  }
  if (last < text.length) nodes.push(text.slice(last))
  return nodes
}

function splitTableRow(line: string): string[] {
  let s = line.trim()
  if (s.startsWith('|')) s = s.slice(1)
  if (s.endsWith('|')) s = s.slice(0, -1)
  return s.split('|').map((cell) => cell.trim())
}

const TABLE_SEP_RE = /^\|?[\s:-]+\|[\s|:-]*$/

export default function MarkdownText({ text }: { text: string }) {
  const lines = text.replace(/\r\n/g, '\n').split('\n')
  const blocks: React.ReactNode[] = []
  let inCode = false
  let codeLines: string[] = []
  let tableLines: string[] = []
  let key = 0

  const flushCode = () => {
    if (!codeLines.length) return
    blocks.push(
      <pre key={key++} className="overflow-x-auto rounded-xl bg-slate-950 border border-slate-800 p-3 text-xs font-mono text-cyan-300 leading-relaxed my-1.5">
        <code>{codeLines.join('\n')}</code>
      </pre>,
    )
    codeLines = []
  }

  const flushTable = () => {
    if (!tableLines.length) return
    if (tableLines.length >= 2 && TABLE_SEP_RE.test(tableLines[1].trim())) {
      const header = splitTableRow(tableLines[0])
      const body = tableLines.slice(2).map(splitTableRow)
      const colCount = Math.max(header.length, ...body.map((r) => r.length))
      const pad = (row: string[]) => Array.from({ length: colCount }, (_, i) => row[i] ?? '')
      blocks.push(
        <div key={key++} className="overflow-x-auto my-2 rounded-xl border border-slate-700/80">
          <table className="w-full text-xs text-left border-collapse">
            <thead className="bg-slate-950/90 text-white font-semibold">
              <tr>
                {pad(header).map((cell, ci) => (
                  <th key={ci} className="px-3 py-2 border-b border-slate-700/80 whitespace-nowrap">
                    {renderInlineMarkdown(cell)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800 bg-slate-900/40">
              {body.map((row, ri) => (
                <tr key={ri}>
                  {pad(row).map((cell, ci) => (
                    <td key={ci} className="px-3 py-1.5 whitespace-nowrap">
                      {renderInlineMarkdown(cell)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      )
    } else {
      for (const l of tableLines) {
        blocks.push(<p key={key++}>{renderInlineMarkdown(l)}</p>)
      }
    }
    tableLines = []
  }

  for (let idx = 0; idx < lines.length; idx++) {
    const raw = lines[idx]
    if (raw.trim().startsWith('```')) {
      flushTable()
      if (inCode) {
        flushCode()
        inCode = false
      } else {
        inCode = true
      }
      continue
    }
    if (inCode) {
      codeLines.push(raw)
      continue
    }
    const line = raw.trimEnd()
    const tLeft = line.trimStart()
    const isTableLine =
      tLeft.startsWith('|') ||
      (tLeft.includes('|') &&
        (tableLines.length > 0 || (idx + 1 < lines.length && TABLE_SEP_RE.test(lines[idx + 1].trim()))))
    if (isTableLine) {
      tableLines.push(line)
      continue
    }
    flushTable()
    if (!line.trim()) {
      blocks.push(<div key={key++} className="h-2" />)
      continue
    }
    const h = line.match(/^(#{1,3})\s+(.+)$/)
    if (h) {
      const cls = h[1].length === 1 ? 'text-base font-bold text-white' : h[1].length === 2 ? 'text-[15px] font-bold text-white' : 'text-sm font-semibold text-white'
      blocks.push(<div key={key++} className={`${cls} pt-1`}>{renderInlineMarkdown(h[2])}</div>)
      continue
    }
    const b = line.trimStart().match(/^[-*•]\s+(.+)$/)
    if (b) {
      blocks.push(
        <div key={key++} className="flex items-start gap-2 pl-1">
          <span className="text-teal-300 font-bold leading-relaxed">•</span>
          <span className="flex-1 min-w-0">{renderInlineMarkdown(b[1])}</span>
        </div>,
      )
      continue
    }
    const n = line.trimStart().match(/^(\d+\.)\s+(.+)$/)
    if (n) {
      blocks.push(
        <div key={key++} className="flex items-start gap-2 pl-1">
          <span className="text-cyan-300 font-semibold leading-relaxed shrink-0">{n[1]}</span>
          <span className="flex-1 min-w-0">{renderInlineMarkdown(n[2])}</span>
        </div>,
      )
      continue
    }
    blocks.push(<p key={key++}>{renderInlineMarkdown(line)}</p>)
  }
  if (inCode) flushCode()
  flushTable()
  return <div className="space-y-1 break-words">{blocks}</div>
}
