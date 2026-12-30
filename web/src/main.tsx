import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { X } from 'lucide-react'
import { dialogueExample, useCasting } from './Casting'
import { Chapters, ImportZone } from './BookPanel'
import { Controls, History } from './Controls'
import { Header, Help } from './common'
import { api, describe, engineMode, recordingForm, sample, type Profile, type Book, type Engine, type Job, type Settings, type Studio, type Recording, type Mode, type ScanResult } from './studio'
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
  const [profiles, setProfiles] = useState<Profile[]>([])
  const [libraryRevision, refreshLibrary] = useState(0)
  const [profileId, setProfileId] = useState('')
  const [libraryMessage, libraryNotice] = useState('')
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
        setMode(data.active?.mode === 'cast' ? 'cast' : engine.mode)
        setOptions(v => ({ ...v, engine: engine.id, voice: engine.voices[0].id }))
      }
      setStudio(data)
      setJob(data.active)
      if (data.notes.length) notify(data.notes.join(' '))
    }).catch(e => notify(describe(e)))
  }, [])

  useEffect(() => {
    if (engineMode(mode) !== 'clone') return
    let stale = false
    api<Profile[]>('voices').then(items => {
      if (!stale) setProfiles(items)
    }).catch(e => { if (!stale) notify(describe(e)) })
    return () => { stale = true }
  }, [mode, libraryRevision])

  useEffect(() => {
    if (!active || !job?.id) return
    const key = job.id
    let stale = false
    let timer: number
    async function poll() {
      try {
        const next = await api<Job>('jobs/' + key)
        if (stale) return
        if (next.kind === 'save' && next.status === 'done' && next.profile) {
          const saved = next.profile
          setProfiles(all => [saved, ...all.filter(item => item.id !== saved.id)])
          setClip(undefined)
          setProfileId(saved.id)
          refreshLibrary(v => v + 1)
          libraryNotice('已儲存並選用「' + saved.name + '」')
          setJob(null)
          return
        }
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

  function reset() { setJob(null); notify(''); libraryNotice('') }

  async function saveVoice(name: string) {
    if (!clip || mode !== 'clone' || locked) throw new Error('請先選擇參考錄音。')
    setPending('start')
    try {
      const task = await api<Job>('voices', 'POST', recordingForm(clip, { name, engine: options.engine }))
      reset()
      setJob(task)
    } finally { setPending(null) }
  }

  function selectProfile(id: string, list = profiles) {
    const item = list.find(p => p.id === id)
    const match = studio?.engines.find(e => e.mode === 'clone' && e.family === item?.family)
    if (list !== profiles) {
      setProfiles(list)
      refreshLibrary(v => v + 1)
    }
    setProfileId(id)
    if (item) setClip(undefined)
    if (match && !studio?.engines.some(e => e.id === options.engine && e.family === item?.family)) {
      setOptions(prev => ({ ...prev, engine: match.id, voice: match.voices[0].id }))
    }
    reset()
  }

  function chooseMode(next: Mode, engine?: Engine) {
    if (locked || (next === mode && !engine)) return
    const chosen = engine || studio?.engines.find(e => e.mode === engineMode(next) && e.id === options.engine)
      || studio?.engines.find(e => e.mode === engineMode(next))
    setOptions(prev => ({ ...prev, engine: chosen?.id || '', voice: chosen?.voices[0].id || '' }))
    if (next !== mode) {
      setAllowed(false)
      setClip(undefined)
      setProfileId('')
    }
    setMode(next)
    reset()
  }

  function scanComplete(data: ScanResult) {
    setStudio(data)
    if (!data.engines.some(e => e.id === options.engine)) {
      const first = data.engines.find(e => e.mode === engineMode(mode))
      setOptions(prev => ({ ...prev, engine: first?.id || '', voice: first?.voices[0].id || '' }))
      reset()
    }
    notify(data.notes.join(' '))
  }

  const profile = profiles.find(p => p.id === profileId)
  const engine = studio?.engines.find(e => e.mode === engineMode(mode) && e.id === options.engine)
  const casting = useCasting(book, selected, mode === 'cast', engine, profiles, reset)
  const compatible = profile && engine?.family === profile.family
  const canStart = Boolean(studio?.ready && selected.size && !locked && engine
    && (mode !== 'clone' || clip || compatible) && (mode !== 'edge' || allowed)
    && (mode !== 'cast' || casting.ready))

  function loadBook(next: Book) {
    casting.clear()
    setBook(next)
    setAllowed(false)
    select(new Set(next.chapters.keys()))
    reset()
  }

  async function importFile(file?: File) {
    if (locked || !file) return
    if (file.size > 50 * 1024 ** 2) return notify('檔案超過 50 MB，請分冊匯入。')
    setPending('import')
    const data = new FormData()
    data.set('book', file)
    try {
      const next = await api<Book>('import', 'POST', data)
      loadBook(next)
      if (next.skipped) notify('已略過 ' + next.skipped + ' 頁沒有文字的 PDF 頁面。')
    } catch (e) { notify(describe(e)) }
    finally { setPending(null) }
  }

  async function start(preview: boolean, role?: string) {
    if (!canStart && !(role && preview && mode === 'cast' && !locked && studio?.ready && casting.voiceFor(role))) return
    setPending('start')
    reset()
    try {
      const chapters = book.chapters.filter((_, i) => selected.has(i))
      const payload = { ...options, preview, title: book.title, chapters: preview ? chapters.slice(0, 1) : chapters }
      if (mode === 'cast') {
        const body = { ...payload, ...casting.request(preview, role), ownVoice: true }
        setJob(await api<Job>('jobs', 'POST', body))
      } else if (mode === 'clone') {
        const body = clip ? recordingForm(clip, payload) : { ...payload, ownVoice: true, profileId }
        setJob(await api<Job>('jobs', 'POST', body))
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
            <Chapters book={book} selected={selected} example={book === sample || book === dialogueExample} locked={locked}
              setSelection={next => { select(next); reset() }} save={(i, c) => {
                setBook({ ...book, chapters: book.chapters.map((v, index) => index === i ? c : v) })
                reset()
              }} />
          </div>
          <Controls casting={casting} example={book === sample ? () => loadBook(dialogueExample) : undefined}
            engines={studio?.engines || []} options={options} locked={locked}
            mode={mode} switchMode={chooseMode} scanned={scanComplete}
            profiles={profiles} profile={profile} selectProfile={selectProfile}
            saveVoice={saveVoice} libraryMessage={libraryMessage}
            clip={clip} setClip={next => { setClip(next); setProfileId(''); reset() }}
            allowed={allowed} setAllowed={next => { setAllowed(next); reset() }}
            update={next => { setOptions(next); reset() }} canStart={canStart}
            start={start} job={job} cancel={cancel} dismiss={reset} />
        </div>}
    </main>
    {help && <Help close={() => showHelp(false)} notes={studio?.notes || []} />}
  </>
}

createRoot(document.getElementById('root')!).render(<App />)
