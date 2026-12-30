import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { X } from 'lucide-react'
import { Chapters, ImportZone } from './BookPanel'
import { Controls, History } from './Controls'
import { Header, Help } from './common'
import { api, describe, sample, type Book, type Engine, type Job, type Settings, type Studio, type Recording, type Mode, type ScanResult } from './studio'
import './style.css'

function App() {
  const [studio, setStudio] = useState<Studio>()
  const [history, navigate] = useState(false)
  const [help, showHelp] = useState(false)
  const [book, setBook] = useState(sample)
  const [selected, select] = useState(() => new Set(sample.chapters.keys()))
  const [options, setOptions] = useState<Settings>({ engine: '', voice: '', speed: 1, format: 'mp3' })
  const [mode, setMode] = useState<Mode>('local')
  const [clip, setClip] = useState<Recording>()
  const [allowed, setAllowed] = useState(false)
  const [job, setJob] = useState<Job | null>(null)
  const [pending, setPending] = useState<'import' | 'start' | null>(null)
  const [message, notify] = useState('')
  const active = job?.status === 'running'
  const locked = pending !== null || active

  useEffect(() => {
    api<Studio>('studio').then(data => {
      const engine = data.engines.find(e => e.id === data.active?.engine)
        || data.engines.find(e => e.mode === 'local') || data.engines.find(e => e.mode === 'edge') || data.engines[0]
      if (engine) {
        setMode(engine.mode)
        setOptions(v => ({ ...v, engine: engine.id, voice: engine.voices[0].id }))
      }
      setStudio(data)
      setJob(data.active)
      if (data.notes.length) notify(data.notes.join(' '))
    }).catch(e => notify(describe(e)))
  }, [])

  useEffect(() => {
    if (!active || !job?.id) return
    const key = job.id
    let stale = false
    let timer: number
    async function poll() {
      try {
        const next = await api<Job>('jobs/' + key)
        if (stale) return
        setJob(next)
        if (next.status === 'failed' || next.status === 'cancelled') notify(next.message)
        if (next.status === 'running') timer = window.setTimeout(poll, 650)
      } catch (e) {
        if (!stale) {
          notify(describe(e))
          if (e instanceof Error && e.name === 'MissingJob') setJob(null)
          else timer = window.setTimeout(poll, 3000)
        }
      }
    }
    timer = window.setTimeout(poll, 350)
    return () => { stale = true; clearTimeout(timer) }
  }, [active, job?.id])

  function reset() { setJob(null); notify('') }

  function chooseMode(next: Mode, engine?: Engine) {
    if (locked || (next === mode && !engine)) return
    const chosen = engine || studio?.engines.find(e => e.mode === next)
    setOptions(prev => ({ ...prev, engine: chosen?.id || '', voice: chosen?.voices[0].id || '' }))
    if (next !== mode) {
      setAllowed(false)
      setClip(undefined)
    }
    setMode(next)
    reset()
  }

  function scanComplete(data: ScanResult) {
    setStudio(data)
    if (!data.engines.some(e => e.id === options.engine)) {
      const first = data.engines.find(e => e.mode === mode)
      setOptions(prev => ({ ...prev, engine: first?.id || '', voice: first?.voices[0].id || '' }))
      reset()
    }
    notify(data.notes.join(' '))
  }

  const canStart = Boolean(studio?.ready && selected.size && !locked && options.engine
    && (mode !== 'clone' || clip) && (mode !== 'edge' || allowed))

  async function importFile(file?: File) {
    if (locked || !file) return
    if (file.size > 50 * 1024 ** 2) return notify('檔案超過 50 MB，請分冊匯入。')
    setPending('import')
    const data = new FormData()
    data.set('book', file)
    try {
      const next = await api<Book>('import', 'POST', data)
      setBook(next)
      setAllowed(false)
      select(new Set(next.chapters.keys()))
      reset()
      if (next.skipped) notify('已略過 ' + next.skipped + ' 頁沒有文字的 PDF 頁面。')
    } catch (e) { notify(describe(e)) }
    finally { setPending(null) }
  }

  async function start(preview: boolean) {
    if (!canStart) return
    setPending('start')
    reset()
    try {
      const chapters = book.chapters.filter((_, i) => selected.has(i))
      const payload = { ...options, preview, title: book.title, chapters: preview ? chapters.slice(0, 1) : chapters }
      if (mode === 'clone' && clip) {
        const form = new FormData()
        const info = JSON.stringify({ ...payload, ownVoice: true, transcript: clip.transcript })
        form.set('payload', new Blob([info], { type: 'application/json' }), 'book.json')
        form.set('reference', clip.file, 'reference.' + clip.file.name.split('.').pop())
        setJob(await api<Job>('jobs', 'POST', form))
      } else {
        setJob(await api<Job>('jobs', 'POST', mode === 'edge' ? { ...payload, allowOnline: allowed } : payload))
      }
    } catch (e) { notify(describe(e)) }
    finally { setPending(null) }
  }

  async function cancel() {
    if (!active) return
    try { await api('jobs/' + job.id + '/cancel', 'POST') }
    catch (e) { notify(describe(e)) }
  }

  return <>
    <Header mode={mode} history={history} navigate={navigate} studio={studio} help={() => showHelp(true)} />
    <main className="container">
      <h1>{history ? '生成紀錄' : '有聲書工作臺'}</h1>
      {message && <div className="notice row" role="alert">{message}
        <button aria-label="關閉訊息" className="icon-button" onClick={() => notify('')}><X /></button>
      </div>}
      {history ? <History active={active} back={() => navigate(false)}
        removed={id => { if (job?.id === id) reset() }} /> :
        <div className="workspace">
          <div className="manuscript">
            <ImportZone locked={locked} loading={pending === 'import'} onFile={importFile} />
            <Chapters book={book} selected={selected} example={book === sample} locked={locked}
              setSelection={next => { select(next); reset() }} save={(i, c) => {
                setBook({ ...book, chapters: book.chapters.map((v, index) => index === i ? c : v) })
                reset()
              }} />
          </div>
          <Controls engines={studio?.engines || []} options={options} locked={locked}
            mode={mode} switchMode={chooseMode} scanned={scanComplete}
            clip={clip} setClip={next => { setClip(next); reset() }}
            allowed={allowed} setAllowed={next => { setAllowed(next); reset() }}
            update={next => { setOptions(next); reset() }} canStart={canStart}
            start={start} job={job} cancel={cancel} dismiss={reset} />
        </div>}
    </main>
    {help && <Help close={() => showHelp(false)} notes={studio?.notes || []} />}
  </>
}

createRoot(document.getElementById('root')!).render(<App />)
