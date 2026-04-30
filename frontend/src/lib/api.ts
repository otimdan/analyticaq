const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'

export interface ColumnInfo {
  name: string
  type: 'num' | 'cat'
  missing: number
  sample: (string | number)[]
}

export interface DatasetMeta {
  file_id: string
  file_name: string
  file_type: string
  row_count: number
  col_count: number
  columns: ColumnInfo[]
}

export interface Recommendation {
  analysis_type: string
  recommendation: string
  method_name: string
  key_variables: string[]
}

export interface Paper {
  title: string
  authors: string[]
  abstract: string
  doi: string | null
  year: number | null
}

export interface AnalysisResult {
  summary: string
  table: string[][]
  stats: Record<string, unknown>
  chart: {
    type: 'bar' | 'scatter' | 'histogram' | 'none'
    data: Array<{ x: string | number; y: number }>
    x_label: string
    y_label: string
    title: string
  }
  assumption_warnings: Array<{
    type: string
    message: string
    severity: 'warning' | 'info'
  }>
  literature_keywords: string
}

export interface Explanation {
  plain_english: string
  research_implications: string
  raw_stats_note: string
}

// ── Upload ─────────────────────────────────────────────────────────────────────

export async function uploadDataset(file: File): Promise<DatasetMeta> {
  const form = new FormData()
  form.append('file', file)
  const res = await fetch(`${API}/api/v1/upload/dataset`, { method: 'POST', body: form })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Upload failed' }))
    throw new Error(err.detail || 'Upload failed')
  }
  return res.json()
}

// ── Recommend ──────────────────────────────────────────────────────────────────

export async function getRecommendation(file_id: string, question: string): Promise<Recommendation> {
  const res = await fetch(`${API}/api/v1/analyse/recommend`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ file_id, question }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Recommendation failed' }))
    throw new Error(err.detail || 'Recommendation failed')
  }
  return res.json()
}

// ── Run Analysis (SSE) ─────────────────────────────────────────────────────────

export type SSEHandler = {
  onProgress: (step: string, message: string) => void
  onStats: (result: AnalysisResult) => void
  onChart: (base64: string) => void
  onCode: (code: string) => void
  onExplanation: (explanation: Explanation) => void
  onLiterature: (papers: Paper[]) => void
  onError: (message: string) => void
  onDone: () => void
}

export async function runAnalysis(
  file_id: string,
  question: string,
  recommendation: Recommendation,
  handlers: SSEHandler
): Promise<void> {
  const res = await fetch(`${API}/api/v1/analyse/run`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ file_id, question, recommendation }),
  })

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Analysis failed' }))
    handlers.onError(err.detail || 'Analysis failed')
    return
  }

  const reader = res.body!.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })
    const parts = buffer.split('\n\n')
    buffer = parts.pop() || ''

    for (const part of parts) {
      const lines = part.trim().split('\n')
      let event = 'message'
      let data = ''

      for (const line of lines) {
        if (line.startsWith('event: ')) event = line.slice(7)
        if (line.startsWith('data: ')) data = line.slice(6)
      }

      if (!data) continue

      try {
        const payload = JSON.parse(data)
        switch (event) {
          case 'progress':
            handlers.onProgress(payload.step, payload.message)
            break
          case 'result':
            if (payload.type === 'stats') handlers.onStats(payload.content)
            else if (payload.type === 'chart') handlers.onChart(payload.content)
            else if (payload.type === 'code') handlers.onCode(payload.content)
            else if (payload.type === 'explanation') handlers.onExplanation(payload.content)
            else if (payload.type === 'literature') handlers.onLiterature(payload.content)
            break
          case 'error':
            handlers.onError(payload.message)
            break
          case 'done':
            handlers.onDone()
            break
        }
      } catch {
        // Skip malformed SSE lines
      }
    }
  }
}

// ── Follow-up (SSE streaming) ──────────────────────────────────────────────────

export async function sendFollowup(
  question: string,
  analysisContext: object,
  messageHistory: Array<{ role: string; content: string }>,
  onChunk: (text: string) => void,
  onDone: () => void,
  onError: (msg: string) => void
): Promise<void> {
  const res = await fetch(`${API}/api/v1/analyse/followup`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      question,
      analysis_context: analysisContext,
      message_history: messageHistory,
    }),
  })

  if (!res.ok) {
    onError('Follow-up failed')
    return
  }

  const reader = res.body!.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const parts = buffer.split('\n\n')
    buffer = parts.pop() || ''

    for (const part of parts) {
      const lines = part.trim().split('\n')
      let event = 'message'
      let data = ''
      for (const line of lines) {
        if (line.startsWith('event: ')) event = line.slice(7)
        if (line.startsWith('data: ')) data = line.slice(6)
      }
      if (!data) continue
      try {
        const payload = JSON.parse(data)
        if (event === 'chunk') onChunk(payload)
        else if (event === 'done') onDone()
        else if (event === 'error') onError(payload.message)
      } catch {}
    }
  }
}

// ── Health check ───────────────────────────────────────────────────────────────

export async function checkHealth(): Promise<{ status: string; llm_provider: string; e2b_configured: boolean; llm_configured: boolean }> {
  const res = await fetch(`${API}/`)
  return res.json()
}
