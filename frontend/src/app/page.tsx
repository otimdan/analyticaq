'use client'

import { useState, useRef, useEffect, useCallback } from 'react'
import {
  uploadDataset, getRecommendation, runAnalysis, sendFollowup, checkHealth,
  DatasetMeta, Recommendation, AnalysisResult, Explanation, Paper, ColumnInfo
} from '@/lib/api'

// ── Types ──────────────────────────────────────────────────────────────────────

interface Message {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  isStreaming?: boolean
}

interface Analysis {
  id: string
  question: string
  recommendation: Recommendation
  stats: AnalysisResult | null
  charts: string[]
  code: string
  explanation: Explanation | null
  papers: Paper[]
  timestamp: Date
}

interface ProgressStep {
  step: string
  message: string
  done: boolean
}

// ── Helpers ────────────────────────────────────────────────────────────────────

function uid() { return Math.random().toString(36).slice(2, 10) }

const PROGRESS_LABELS: Record<string, string> = {
  parsing: 'Reading dataset',
  codegen: 'Generating analysis code',
  executing: 'Running in E2B sandbox',
  retrying: 'Retrying with adjusted code',
  explaining: 'Generating explanation',
  literature: 'Searching OpenAlex',
}

// ── Main Component ─────────────────────────────────────────────────────────────

export default function Home() {
  // State
  const [dataset, setDataset] = useState<DatasetMeta | null>(null)
  const [messages, setMessages] = useState<Message[]>([
    { id: uid(), role: 'system', content: '👋 Upload a CSV, Excel, SPSS, or Stata file to get started. Then ask me to analyse it.' }
  ])
  const [analyses, setAnalyses] = useState<Analysis[]>([])
  const [activeAnalysis, setActiveAnalysis] = useState<Analysis | null>(null)
  const [input, setInput] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [pendingRec, setPendingRec] = useState<{ question: string; rec: Recommendation } | null>(null)
  const [progressSteps, setProgressSteps] = useState<ProgressStep[]>([])
  const [showCode, setShowCode] = useState(false)
  const [activeExpTab, setActiveExpTab] = useState<'plain' | 'implications' | 'stats'>('plain')
  const [health, setHealth] = useState<{ provider: string; e2b: boolean; llm: boolean } | null>(null)
  const [isDragging, setIsDragging] = useState(false)

  const messagesEndRef = useRef<HTMLDivElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)

  // Health check on mount
  useEffect(() => {
    checkHealth().then(h => {
      setHealth({ provider: h.llm_provider, e2b: h.e2b_configured, llm: h.llm_configured })
    }).catch(() => {
      setHealth(null)
    })
  }, [])

  // Auto-scroll messages
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  // Render chart when activeAnalysis changes
  useEffect(() => {
    if (activeAnalysis?.stats?.chart && activeAnalysis.charts.length === 0) {
      renderCanvasChart(activeAnalysis.stats.chart)
    }
  }, [activeAnalysis])

  // ── Message helpers ──────────────────────────────────────────────────────────

  const addMessage = useCallback((role: Message['role'], content: string, id?: string): string => {
    const msgId = id || uid()
    setMessages(prev => [...prev, { id: msgId, role, content }])
    return msgId
  }, [])

  const updateMessage = useCallback((id: string, content: string, isStreaming = false) => {
    setMessages(prev => prev.map(m => m.id === id ? { ...m, content, isStreaming } : m))
  }, [])

  const appendMessage = useCallback((id: string, chunk: string) => {
    setMessages(prev => prev.map(m => m.id === id ? { ...m, content: m.content + chunk, isStreaming: true } : m))
  }, [])

  const finalizeMessage = useCallback((id: string) => {
    setMessages(prev => prev.map(m => m.id === id ? { ...m, isStreaming: false } : m))
  }, [])

  // ── File upload ──────────────────────────────────────────────────────────────

  const handleFile = async (file: File) => {
    const ext = file.name.split('.').pop()?.toLowerCase()
    if (!['csv', 'xlsx', 'xls', 'sav', 'dta'].includes(ext || '')) {
      addMessage('system', '⚠ Unsupported file type. Use CSV, Excel, SPSS, or Stata.')
      return
    }
    setIsLoading(true)
    addMessage('system', `Uploading ${file.name}...`)
    try {
      const meta = await uploadDataset(file)
      setDataset(meta)
      addMessage('system', `✓ Loaded ${meta.file_name} — ${meta.row_count.toLocaleString()} rows × ${meta.col_count} columns`)
    } catch (e: unknown) {
      addMessage('system', `⚠ Upload failed: ${(e as Error).message}`)
    }
    setIsLoading(false)
  }

  // ── Send handler ─────────────────────────────────────────────────────────────

  const handleSend = async () => {
    if (isLoading || !input.trim() || !dataset) return
    const question = input.trim()
    setInput('')

    // If there's an active analysis, treat as follow-up
    if (activeAnalysis && !pendingRec) {
      await handleFollowup(question)
      return
    }

    addMessage('user', question)
    setIsLoading(true)

    // Get recommendation
    const recMsgId = uid()
    addMessage('assistant', '...', recMsgId)
    try {
      const rec = await getRecommendation(dataset.file_id, question)
      setPendingRec({ question, rec })
      updateMessage(recMsgId, `__rec__${JSON.stringify(rec)}`)
    } catch (e: unknown) {
      updateMessage(recMsgId, `⚠ ${(e as Error).message}`)
    }
    setIsLoading(false)
  }

  const confirmAnalysis = async () => {
    if (!pendingRec || !dataset) return
    const { question, rec } = pendingRec
    setPendingRec(null)
    setIsLoading(true)
    setShowCode(false)
    setActiveExpTab('plain')

    // Init analysis object
    const analysisId = uid()
    const analysis: Analysis = {
      id: analysisId,
      question,
      recommendation: rec,
      stats: null,
      charts: [],
      code: '',
      explanation: null,
      papers: [],
      timestamp: new Date(),
    }
    setActiveAnalysis(analysis)

    // Init progress
    setProgressSteps([
      { step: 'parsing', message: 'Reading dataset...', done: false },
      { step: 'codegen', message: 'Generating code...', done: false },
      { step: 'executing', message: 'Running in E2B...', done: false },
      { step: 'explaining', message: 'Generating explanation...', done: false },
      { step: 'literature', message: 'Searching papers...', done: false },
    ])

    addMessage('system', '⟳ Running analysis...')

    try {
      await runAnalysis(dataset.file_id, question, rec, {
        onProgress: (step, message) => {
          setProgressSteps(prev => prev.map(p =>
            p.step === step ? { ...p, message, done: false } :
            Object.keys(PROGRESS_LABELS).indexOf(p.step) < Object.keys(PROGRESS_LABELS).indexOf(step) ? { ...p, done: true } : p
          ))
        },
        onStats: (result) => {
          setActiveAnalysis(prev => prev ? { ...prev, stats: result } : null)
          analysis.stats = result
        },
        onChart: (base64) => {
          setActiveAnalysis(prev => prev ? { ...prev, charts: [...prev.charts, base64] } : null)
          analysis.charts.push(base64)
        },
        onCode: (code) => {
          setActiveAnalysis(prev => prev ? { ...prev, code } : null)
          analysis.code = code
        },
        onExplanation: (exp) => {
          setActiveAnalysis(prev => prev ? { ...prev, explanation: exp } : null)
          analysis.explanation = exp
        },
        onLiterature: (papers) => {
          setActiveAnalysis(prev => prev ? { ...prev, papers } : null)
          analysis.papers = papers
          // Mark all done
          setProgressSteps(prev => prev.map(p => ({ ...p, done: true })))
        },
        onError: (msg) => {
          addMessage('system', `⚠ ${msg}`)
          setIsLoading(false)
        },
        onDone: () => {
          setAnalyses(prev => {
            const updated = [...prev.filter(a => a.id !== analysisId), { ...analysis }]
            return updated
          })
          addMessage('system', `✓ Analysis complete — ${analysis.papers.length} papers found`)
          setIsLoading(false)
        },
      })
    } catch (e: unknown) {
      addMessage('system', `⚠ ${(e as Error).message}`)
      setIsLoading(false)
    }
  }

  // ── Follow-up ────────────────────────────────────────────────────────────────

  const handleFollowup = async (question: string) => {
    if (!activeAnalysis) return
    setIsLoading(true)
    addMessage('user', question)

    const msgId = uid()
    addMessage('assistant', '', msgId)

    const context = {
      question: activeAnalysis.question,
      method_name: activeAnalysis.recommendation.method_name,
      stats: activeAnalysis.stats?.stats || {},
      plain_english: activeAnalysis.explanation?.plain_english || '',
    }

    const history = messages
      .filter(m => m.role !== 'system' && !m.content.startsWith('__rec__'))
      .map(m => ({ role: m.role as 'user' | 'assistant', content: m.content }))

    await sendFollowup(
      question, context, history,
      (chunk) => appendMessage(msgId, chunk),
      () => { finalizeMessage(msgId); setIsLoading(false) },
      (err) => { updateMessage(msgId, `⚠ ${err}`); setIsLoading(false) }
    )
  }

  // ── Canvas chart ─────────────────────────────────────────────────────────────

  const renderCanvasChart = (chartData: AnalysisResult['chart']) => {
    const canvas = canvasRef.current
    if (!canvas || !chartData || chartData.type === 'none') return
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    const W = canvas.width = canvas.offsetWidth || 500
    const H = canvas.height = 240
    const pad = { top: 24, right: 20, bottom: 52, left: 58 }
    const plotW = W - pad.left - pad.right
    const plotH = H - pad.top - pad.bottom

    ctx.fillStyle = '#0e1018'
    ctx.fillRect(0, 0, W, H)
    ctx.font = '10px IBM Plex Mono, monospace'

    const data = chartData.data || []
    if (!data.length) return

    const xs = data.map(d => d.x)
    const ys = data.map(d => Number(d.y) || 0)
    const maxY = Math.max(...ys, 0.001)
    const minY = Math.min(0, ...ys)
    const rangeY = maxY - minY || 1

    // Grid lines
    for (let i = 0; i <= 4; i++) {
      const y = pad.top + plotH - (i / 4) * plotH
      ctx.strokeStyle = '#252738'; ctx.lineWidth = 1
      ctx.beginPath(); ctx.moveTo(pad.left, y); ctx.lineTo(pad.left + plotW, y); ctx.stroke()
      ctx.fillStyle = '#8890b0'; ctx.textAlign = 'right'
      ctx.fillText((minY + (i / 4) * rangeY).toFixed(1), pad.left - 6, y + 3)
    }

    if (chartData.type === 'bar') {
      const bw = Math.min(plotW / data.length * 0.6, 60)
      const gap = plotW / data.length
      const zeroY = pad.top + plotH - ((0 - minY) / rangeY) * plotH

      data.forEach((d, i) => {
        const bh = Math.abs(((Number(d.y) - 0) / rangeY) * plotH)
        const x = pad.left + gap * i + gap * 0.2
        const y = Number(d.y) >= 0 ? zeroY - bh : zeroY
        ctx.fillStyle = '#f0a500'; ctx.globalAlpha = 0.85
        ctx.fillRect(x, y, bw, bh)
        ctx.globalAlpha = 1
        ctx.fillStyle = '#8890b0'; ctx.textAlign = 'center'
        const lbl = String(d.x).length > 10 ? String(d.x).slice(0, 9) + '…' : String(d.x)
        ctx.fillText(lbl, x + bw / 2, H - pad.bottom + 14)
      })
    } else if (chartData.type === 'scatter' || chartData.type === 'histogram') {
      const numXs = data.map(d => Number(d.x) || 0)
      const xMin = Math.min(...numXs), xMax = Math.max(...numXs)
      const rangeX = xMax - xMin || 1

      // Regression line
      const n = numXs.length
      const xMean = numXs.reduce((a, b) => a + b, 0) / n
      const yMean = ys.reduce((a, b) => a + b, 0) / n
      const num = numXs.reduce((s, x, i) => s + (x - xMean) * (ys[i] - yMean), 0)
      const den = numXs.reduce((s, x) => s + (x - xMean) ** 2, 0)
      const slope = num / den, intercept = yMean - slope * xMean

      const px1 = pad.left, py1 = pad.top + plotH - ((slope * xMin + intercept - minY) / rangeY) * plotH
      const px2 = pad.left + plotW, py2 = pad.top + plotH - ((slope * xMax + intercept - minY) / rangeY) * plotH
      ctx.strokeStyle = 'rgba(240,165,0,0.35)'; ctx.lineWidth = 1.5
      ctx.setLineDash([4, 4])
      ctx.beginPath(); ctx.moveTo(px1, py1); ctx.lineTo(px2, py2); ctx.stroke()
      ctx.setLineDash([])

      data.forEach((d, i) => {
        const px = pad.left + ((numXs[i] - xMin) / rangeX) * plotW
        const py = pad.top + plotH - ((ys[i] - minY) / rangeY) * plotH
        ctx.beginPath(); ctx.arc(px, py, 3.5, 0, Math.PI * 2)
        ctx.fillStyle = '#f0a500'; ctx.globalAlpha = 0.75; ctx.fill()
        ctx.globalAlpha = 1
      })
      ctx.fillStyle = '#8890b0'; ctx.textAlign = 'center'
      ctx.fillText(chartData.x_label, pad.left + plotW / 2, H - 6)
    }

    // Axes
    ctx.strokeStyle = '#2e3048'; ctx.lineWidth = 1
    ctx.beginPath(); ctx.moveTo(pad.left, pad.top); ctx.lineTo(pad.left, pad.top + plotH); ctx.lineTo(pad.left + plotW, pad.top + plotH); ctx.stroke()
    ctx.fillStyle = '#8890b0'; ctx.textAlign = 'center'
    ctx.fillText(chartData.title || '', pad.left + plotW / 2, 16)
  }

  // ── Drag & drop ──────────────────────────────────────────────────────────────

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault(); setIsDragging(false)
    if (e.dataTransfer.files[0]) handleFile(e.dataTransfer.files[0])
  }

  // ── Render message content ────────────────────────────────────────────────────

  const renderMessageContent = (msg: Message) => {
    if (msg.content.startsWith('__rec__')) {
      try {
        const rec: Recommendation = JSON.parse(msg.content.slice(7))
        return (
          <div style={{ background: 'var(--surface3)', border: '1px solid var(--border2)', borderRadius: 10, padding: '12px 14px' }}>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--accent)', marginBottom: 8, textTransform: 'uppercase', letterSpacing: '0.1em' }}>
              📊 Recommended: {rec.method_name}
            </div>
            <div style={{ fontSize: 13, color: 'var(--text2)', lineHeight: 1.7, marginBottom: 12 }}>
              {rec.recommendation}
            </div>
            {pendingRec && (
              <button onClick={confirmAnalysis} style={{
                width: '100%', padding: '9px', background: 'var(--accent)', color: '#000',
                border: 'none', borderRadius: 7, fontFamily: 'var(--font-display)', fontWeight: 700,
                fontSize: 13, cursor: 'pointer', transition: 'background 0.15s'
              }}>
                ✓ Run this analysis
              </button>
            )}
          </div>
        )
      } catch { return <span>{msg.content}</span> }
    }
    return (
      <span>
        {msg.content}
        {msg.isStreaming && <span style={{ display: 'inline-block', width: 2, height: 13, background: 'var(--accent)', animation: 'cursor-blink 0.8s infinite', verticalAlign: 'middle', marginLeft: 2 }} />}
      </span>
    )
  }

  // ── Render results canvas ─────────────────────────────────────────────────────

  const renderCanvas = () => {
    if (!activeAnalysis) {
      return (
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', height: '100%', gap: 16 }}>
          <div style={{ fontSize: 48, opacity: 0.25 }}>🔬</div>
          <div style={{ fontFamily: 'var(--font-display)', fontSize: 18, fontWeight: 700, color: 'var(--text3)' }}>Results appear here</div>
          <div style={{ fontSize: 13, color: 'var(--text3)', textAlign: 'center', maxWidth: 320, lineHeight: 1.7 }}>
            Upload a dataset, ask a question, confirm the recommended analysis and watch results stream in.
          </div>
        </div>
      )
    }

    if (progressSteps.length > 0 && !activeAnalysis.explanation) {
      return (
        <div style={{ padding: 24 }}>
          <div style={{ marginBottom: 16, fontFamily: 'var(--font-display)', fontSize: 14, fontWeight: 700, color: 'var(--text)' }}>
            {activeAnalysis.question}
          </div>
          <div style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 10, padding: 16, display: 'flex', flexDirection: 'column', gap: 10 }}>
            {progressSteps.map((step) => (
              <div key={step.step} style={{ display: 'flex', gap: 10, alignItems: 'center', fontSize: 13 }}>
                <span style={{ width: 18, textAlign: 'center', fontSize: 12, color: step.done ? 'var(--success)' : 'var(--text3)' }}>
                  {step.done ? '✓' : '⟳'}
                </span>
                <span style={{ color: step.done ? 'var(--success)' : 'var(--text2)' }}>
                  {PROGRESS_LABELS[step.step] || step.step}
                </span>
              </div>
            ))}
          </div>
          {activeAnalysis.stats && (
            <div style={{ marginTop: 16, background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 10, padding: 14, fontSize: 13, color: 'var(--text2)', lineHeight: 1.7 }}>
              <div style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--text3)', marginBottom: 6 }}>INITIAL RESULTS</div>
              {activeAnalysis.stats.summary}
            </div>
          )}
        </div>
      )
    }

    const a = activeAnalysis

    return (
      <div style={{ padding: '0 20px 24px' }}>
        {/* Analysis heading */}
        <div style={{ padding: '16px 0 12px', borderBottom: '1px solid var(--border)', marginBottom: 20 }}>
          <div style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--text3)', marginBottom: 4 }}>
            {a.recommendation.method_name?.toUpperCase()}
          </div>
          <div style={{ fontFamily: 'var(--font-display)', fontSize: 16, fontWeight: 700, color: 'var(--text)', lineHeight: 1.4 }}>
            {a.question}
          </div>
        </div>

        {/* Explanation tabs */}
        {a.explanation && (
          <Section label="Interpretation">
            <div style={{ display: 'flex', gap: 6, marginBottom: 12 }}>
              {(['plain', 'implications', 'stats'] as const).map(tab => (
                <button key={tab} onClick={() => setActiveExpTab(tab)} style={{
                  fontSize: 11, padding: '4px 14px', borderRadius: 20,
                  border: `1px solid ${activeExpTab === tab ? 'var(--accent)' : 'var(--border)'}`,
                  background: activeExpTab === tab ? 'var(--accent-dim)' : 'transparent',
                  color: activeExpTab === tab ? 'var(--accent)' : 'var(--text3)',
                  cursor: 'pointer', fontFamily: 'var(--font-body)', transition: 'all 0.15s'
                }}>
                  {tab === 'plain' ? 'Plain English' : tab === 'implications' ? 'Research Implications' : 'Raw Stats'}
                </button>
              ))}
            </div>
            <div style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 10, padding: 16, fontSize: 13, color: 'var(--text2)', lineHeight: 1.8 }}>
              {activeExpTab === 'plain' && a.explanation.plain_english}
              {activeExpTab === 'implications' && a.explanation.research_implications}
              {activeExpTab === 'stats' && <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12 }}>{a.explanation.raw_stats_note}</span>}
            </div>
          </Section>
        )}

        {/* Stats table */}
        {a.stats?.table && a.stats.table.length > 1 && (
          <Section label="Statistical Output">
            <div style={{ overflowX: 'auto' }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                <thead>
                  <tr>
                    {a.stats.table[0].map((h, i) => (
                      <th key={i} style={{ background: 'var(--surface3)', color: 'var(--text3)', fontFamily: 'var(--font-mono)', fontSize: 10, textTransform: 'uppercase', letterSpacing: '0.05em', padding: '8px 12px', textAlign: 'left', borderBottom: '1px solid var(--border)', whiteSpace: 'nowrap' }}>
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {a.stats.table.slice(1).map((row, ri) => (
                    <tr key={ri} style={{ borderBottom: '1px solid var(--border)' }}>
                      {row.map((cell, ci) => {
                        const v = String(cell)
                        const pval = parseFloat(v)
                        const isSig = !isNaN(pval) && pval < 0.05 && ci > 0
                        return (
                          <td key={ci} style={{
                            padding: '8px 12px', fontFamily: 'var(--font-mono)', fontSize: 11,
                            color: isSig ? 'var(--success)' : ci === 0 ? 'var(--text2)' : 'var(--text)',
                          }}>
                            {v}
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Section>
        )}

        {/* Charts — E2B generated (real matplotlib) */}
        {a.charts.length > 0 && (
          <Section label="Visualisation (E2B Generated)">
            {a.charts.map((chart, i) => (
              <div key={i} style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 10, overflow: 'hidden' }}>
                <img src={chart} alt="Analysis chart" style={{ width: '100%', display: 'block' }} />
              </div>
            ))}
          </Section>
        )}

        {/* Canvas fallback chart */}
        {a.charts.length === 0 && a.stats?.chart && a.stats.chart.type !== 'none' && a.stats.chart.data?.length > 0 && (
          <Section label="Visualisation">
            <div style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 10, padding: 16 }}>
              <canvas ref={canvasRef} style={{ width: '100%', display: 'block' }} />
            </div>
          </Section>
        )}

        {/* Assumption warnings */}
        {a.stats?.assumption_warnings && a.stats.assumption_warnings.length > 0 && (
          <Section label="Assumption Checks">
            {a.stats.assumption_warnings.map((w, i) => (
              <div key={i} style={{
                background: w.severity === 'info' ? 'var(--purple-dim)' : 'var(--warning-dim)',
                border: `1px solid ${w.severity === 'info' ? 'rgba(129,140,248,0.2)' : 'rgba(251,146,60,0.25)'}`,
                borderRadius: 8, padding: '10px 14px', marginBottom: 8, display: 'flex', gap: 10
              }}>
                <span style={{ fontSize: 14, flexShrink: 0 }}>{w.severity === 'info' ? 'ℹ' : '⚠'}</span>
                <div>
                  <div style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--text3)', marginBottom: 2, textTransform: 'uppercase' }}>{w.type}</div>
                  <div style={{ fontSize: 12, color: w.severity === 'info' ? 'var(--purple)' : 'var(--warning)', lineHeight: 1.5 }}>{w.message}</div>
                </div>
              </div>
            ))}
          </Section>
        )}

        {/* Python code toggle */}
        {a.code && (
          <Section label="Python Code (E2B Executed)">
            <button onClick={() => setShowCode(v => !v)} style={{
              fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--accent)',
              background: 'none', border: 'none', cursor: 'pointer', padding: '4px 0', display: 'flex', alignItems: 'center', gap: 6
            }}>
              {showCode ? '▼ Hide' : '▶ Show'} Python code
            </button>
            {showCode && (
              <div style={{
                background: '#0d1117', border: '1px solid var(--border)', borderRadius: 8,
                padding: '14px 16px', marginTop: 8, fontFamily: 'var(--font-mono)', fontSize: 11,
                color: '#79c0ff', lineHeight: 1.7, overflowX: 'auto', whiteSpace: 'pre'
              }}>
                {a.code}
              </div>
            )}
          </Section>
        )}

        {/* Literature */}
        {a.papers.length > 0 && (
          <Section label={`Related Literature — OpenAlex (${a.papers.length} papers)`}>
            {a.papers.map((p, i) => (
              <div key={i} style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 10, padding: 14, marginBottom: 8, transition: 'border-color 0.15s' }}>
                <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--text)', lineHeight: 1.4, marginBottom: 4 }}>{p.title}</div>
                <div style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--text3)', marginBottom: 6 }}>
                  {p.authors.slice(0, 3).join(', ')} · {p.year || '—'}
                </div>
                {p.abstract && <div style={{ fontSize: 12, color: 'var(--text2)', lineHeight: 1.6 }}>{p.abstract.slice(0, 220)}{p.abstract.length > 220 ? '...' : ''}</div>}
                {p.doi && (
                  <a href={`https://doi.org/${p.doi}`} target="_blank" rel="noopener noreferrer"
                    style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--accent)', display: 'block', marginTop: 6, textDecoration: 'none' }}>
                    doi:{p.doi}
                  </a>
                )}
              </div>
            ))}
          </Section>
        )}
      </div>
    )
  }

  // ── Main render ───────────────────────────────────────────────────────────────

  return (
    <div style={{ height: '100vh', display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
      {/* Header */}
      <header style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '0 20px', height: 52, borderBottom: '1px solid var(--border)', background: 'var(--surface)', flexShrink: 0 }}>
        <div style={{ fontFamily: 'var(--font-display)', fontSize: 18, fontWeight: 800, color: 'var(--accent)', letterSpacing: '-0.5px' }}>
          Analytiqa<span style={{ color: 'var(--text2)', fontWeight: 400 }}>.v0</span>
        </div>
        <div style={{ fontFamily: 'var(--font-mono)', fontSize: 9, background: 'var(--surface3)', border: '1px solid var(--border)', color: 'var(--text3)', padding: '2px 8px', borderRadius: 4 }}>
          E2B + {health?.provider || 'fireworks'}
        </div>
        {health && (
          <div style={{ display: 'flex', gap: 8, marginLeft: 4 }}>
            <StatusDot ok={health.llm} label="LLM" />
            <StatusDot ok={health.e2b} label="E2B" />
          </div>
        )}
        {dataset && (
          <div style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--text2)' }}>
            <div style={{ width: 6, height: 6, borderRadius: '50%', background: 'var(--success)' }} />
            <strong style={{ color: 'var(--text)', fontWeight: 500 }}>{dataset.file_name}</strong>
            <span>{dataset.row_count.toLocaleString()} × {dataset.col_count}</span>
          </div>
        )}
      </header>

      {/* Main split layout */}
      <div style={{ display: 'flex', flex: 1, overflow: 'hidden' }}>
        {/* LEFT — chat panel */}
        <div style={{ width: 380, flexShrink: 0, display: 'flex', flexDirection: 'column', borderRight: '1px solid var(--border)', background: 'var(--surface)' }}>
          <div style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--text3)', textTransform: 'uppercase', letterSpacing: '0.1em', padding: '13px 16px 10px', borderBottom: '1px solid var(--border)' }}>
            Dataset + Chat
          </div>

          {/* Upload zone */}
          {!dataset && (
            <div
              onDragOver={e => { e.preventDefault(); setIsDragging(true) }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={handleDrop}
              onClick={() => fileInputRef.current?.click()}
              style={{
                margin: 16, border: `1.5px dashed ${isDragging ? 'var(--accent)' : 'var(--border2)'}`,
                borderRadius: 10, padding: '28px 16px', textAlign: 'center', cursor: 'pointer',
                background: isDragging ? 'var(--accent-dim)' : 'var(--surface2)', transition: 'all 0.2s'
              }}
            >
              <div style={{ fontSize: 28, marginBottom: 8 }}>📂</div>
              <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--text)', marginBottom: 4 }}>Upload your dataset</div>
              <div style={{ fontSize: 11, color: 'var(--text3)' }}>Drag & drop or click to browse</div>
              <div style={{ marginTop: 8, display: 'flex', gap: 4, justifyContent: 'center', flexWrap: 'wrap' }}>
                {['CSV', 'XLSX', 'SPSS', 'STATA'].map(f => (
                  <span key={f} style={{ fontFamily: 'var(--font-mono)', fontSize: 9, color: 'var(--accent)', background: 'var(--accent-dim)', padding: '2px 6px', borderRadius: 3 }}>{f}</span>
                ))}
              </div>
            </div>
          )}
          <input ref={fileInputRef} type="file" accept=".csv,.xlsx,.xls,.sav,.dta" style={{ display: 'none' }} onChange={e => e.target.files?.[0] && handleFile(e.target.files[0])} />

          {/* Dataset info */}
          {dataset && (
            <div style={{ margin: '8px 16px', background: 'var(--surface3)', borderRadius: 8, border: '1px solid var(--border2)', padding: 12 }}>
              <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--text)', marginBottom: 6, display: 'flex', alignItems: 'center', gap: 6 }}>
                📊 {dataset.file_name}
              </div>
              <div style={{ display: 'flex', gap: 12, marginBottom: 8 }}>
                <span style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--text2)' }}><span style={{ color: 'var(--accent)' }}>{dataset.row_count.toLocaleString()}</span> rows</span>
                <span style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--text2)' }}><span style={{ color: 'var(--accent)' }}>{dataset.col_count}</span> cols</span>
              </div>
              <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                {dataset.columns.slice(0, 8).map(col => (
                  <span key={col.name} style={{
                    fontFamily: 'var(--font-mono)', fontSize: 9, padding: '2px 7px', borderRadius: 4,
                    border: `1px solid ${col.type === 'num' ? 'var(--purple)' : 'var(--border)'}`,
                    color: col.type === 'num' ? 'var(--purple)' : 'var(--text2)',
                    background: col.type === 'num' ? 'var(--purple-dim)' : 'var(--surface2)',
                  }}>
                    {col.name}
                  </span>
                ))}
                {dataset.columns.length > 8 && <span style={{ fontFamily: 'var(--font-mono)', fontSize: 9, color: 'var(--text3)' }}>+{dataset.columns.length - 8}</span>}
              </div>
            </div>
          )}

          {/* Analysis history */}
          {analyses.length > 0 && (
            <div style={{ borderTop: '1px solid var(--border)', padding: '6px 8px', maxHeight: 90, overflowY: 'auto' }}>
              {analyses.map((a, i) => (
                <div key={a.id} onClick={() => { setActiveAnalysis(a); setProgressSteps([]) }}
                  style={{
                    padding: '6px 10px', borderRadius: 6, cursor: 'pointer', fontSize: 11,
                    color: activeAnalysis?.id === a.id ? 'var(--accent)' : 'var(--text2)',
                    background: activeAnalysis?.id === a.id ? 'var(--accent-dim)' : 'transparent',
                    border: `1px solid ${activeAnalysis?.id === a.id ? 'var(--accent)' : 'transparent'}`,
                    marginBottom: 2, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis'
                  }}>
                  {a.question}
                </div>
              ))}
            </div>
          )}

          {/* Messages */}
          <div style={{ flex: 1, overflowY: 'auto', padding: '10px 14px', display: 'flex', flexDirection: 'column', gap: 8 }}>
            {messages.map(msg => (
              <div key={msg.id} className="fade-in" style={{ textAlign: msg.role === 'user' ? 'right' : 'left' }}>
                <div style={{
                  display: 'inline-block', maxWidth: msg.role === 'system' ? '100%' : '92%',
                  padding: '8px 12px', borderRadius: 10, fontSize: 13, lineHeight: 1.55,
                  background: msg.role === 'user' ? 'var(--accent)' :
                    msg.role === 'system' ? 'var(--success-dim)' : 'var(--surface3)',
                  color: msg.role === 'user' ? '#000' : msg.role === 'system' ? 'var(--success)' : 'var(--text2)',
                  border: msg.role === 'system' ? '1px solid rgba(74,222,128,0.2)' :
                    msg.role === 'assistant' ? '1px solid var(--border)' : 'none',
                  borderRadius: msg.role === 'user' ? '10px 10px 2px 10px' :
                    msg.role === 'system' ? 6 : '10px 10px 10px 2px',
                  fontFamily: msg.role === 'system' ? 'var(--font-mono)' : 'var(--font-body)',
                  fontSize: msg.role === 'system' ? 11 : 13,
                  width: msg.role === 'system' ? '100%' : undefined,
                }}>
                  {renderMessageContent(msg)}
                </div>
              </div>
            ))}
            <div ref={messagesEndRef} />
          </div>

          {/* Input */}
          <div style={{ padding: '10px 14px', borderTop: '1px solid var(--border)', background: 'var(--surface)' }}>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--text3)', marginBottom: 6 }}>
              {activeAnalysis && !pendingRec ? 'Ask a follow-up question...' : 'e.g. "Run descriptive stats on all variables"'}
            </div>
            <div style={{ display: 'flex', gap: 8, alignItems: 'flex-end' }}>
              <textarea
                ref={inputRef}
                value={input}
                onChange={e => { setInput(e.target.value); e.target.style.height = 'auto'; e.target.style.height = Math.min(e.target.scrollHeight, 100) + 'px' }}
                onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); handleSend() } }}
                placeholder={dataset ? 'Ask about your data...' : 'Upload a dataset first'}
                disabled={!dataset || isLoading}
                rows={1}
                style={{
                  flex: 1, background: 'var(--surface3)', border: '1px solid var(--border2)', borderRadius: 8,
                  color: 'var(--text)', fontFamily: 'var(--font-body)', fontSize: 13, padding: '9px 12px',
                  resize: 'none', outline: 'none', minHeight: 38, maxHeight: 100,
                }}
              />
              <button onClick={handleSend} disabled={!dataset || isLoading || !input.trim()} style={{
                width: 38, height: 38, background: 'var(--accent)', border: 'none', borderRadius: 8,
                color: '#000', cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center',
                flexShrink: 0, opacity: (!dataset || isLoading || !input.trim()) ? 0.4 : 1,
              }}>
                <svg width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="M14 8L2 2l2.5 6L2 14l12-6z" fill="currentColor" /></svg>
              </button>
            </div>
          </div>
        </div>

        {/* RIGHT — results canvas */}
        <div style={{ flex: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden', background: 'var(--bg)' }}>
          <div style={{ padding: '13px 20px 10px', borderBottom: '1px solid var(--border)', display: 'flex', alignItems: 'center', gap: 10, flexShrink: 0 }}>
            <div style={{ fontFamily: 'var(--font-display)', fontSize: 13, fontWeight: 700, color: 'var(--text2)' }}>Results Canvas</div>
            {activeAnalysis && (
              <div style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--text3)' }}>
                {activeAnalysis.recommendation.method_name}
              </div>
            )}
          </div>
          <div style={{ flex: 1, overflowY: 'auto' }}>
            {renderCanvas()}
          </div>
        </div>
      </div>
    </div>
  )
}

// ── Sub-components ─────────────────────────────────────────────────────────────

function Section({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div style={{ marginBottom: 24 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 10 }}>
        <span style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--text3)', textTransform: 'uppercase', letterSpacing: '0.1em', whiteSpace: 'nowrap' }}>
          {label}
        </span>
        <div style={{ flex: 1, height: 1, background: 'var(--border)' }} />
      </div>
      {children}
    </div>
  )
}

function StatusDot({ ok, label }: { ok: boolean; label: string }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 10, fontFamily: 'var(--font-mono)', color: 'var(--text3)' }}>
      <div style={{ width: 5, height: 5, borderRadius: '50%', background: ok ? 'var(--success)' : 'var(--error)' }} />
      {label}
    </div>
  )
}
