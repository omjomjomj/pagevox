import { useEffect, useRef, useState } from 'react'
import { Check, ChevronDown, Cloud, FileAudio, FolderSearch, HardDrive, Library, Mic, Monitor, Pencil, RotateCw, Save, Trash2, Upload, Users, X } from 'lucide-react'
import { Dialog } from './common'
import { api, describe, engineMode, type Engine, type Mode, type Option, type Recording, type Profile, type ScanResult, type Settings } from './studio'

function Select({ label, choices, value, change }: {
  label: string; choices: Option[]; value: string; change: (id: string) => void
}) {
  return <label className="field">{label}
    <span className="select-wrap">
      <select value={value} onChange={event => change(event.target.value)}>
        {choices.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select>
      <ChevronDown />
    </span>
  </label>
}

function ScanDialog({ close, received, choose, path, setPath }: {
  close: () => void; received: (r: ScanResult) => void; choose: (e: Engine) => void
  path: string; setPath: (v: string) => void
}) {
  const [result, setResult] = useState<ScanResult>()
  const [busy, setBusy] = useState(false)
  const [error, warn] = useState('')
  const once = useRef(false)
  async function scan() {
    setBusy(true)
    warn('')
    try {
      const data = await api<ScanResult>('models/scan', 'POST', { path })
      setResult(data)
      received(data)
    } catch (e) { warn(describe(e)) }
    finally { setBusy(false) }
  }
  useEffect(() => {
    if (!once.current) { once.current = true; void scan() }
  }, [])
  const report = result?.scan
  return <Dialog title="掃描本機模型" close={() => { if (!busy) close() }}>
    <p className="muted">自動檢查系統語音、models 資料夾、模型快取與已設定的位置。可額外指定一個資料夾，不會下載模型。</p>
    <form className="scan-form" onSubmit={e => { e.preventDefault(); if (!busy) void scan() }}>
      <label>其他模型資料夾（選填）
        <input value={path} onChange={e => setPath(e.target.value)} placeholder="D:/TTS/models" disabled={busy} />
      </label>
      <button className="button dark" disabled={busy}><RotateCw />{busy ? '掃描中' : '重新掃描'}</button>
    </form>
    {error && <p role="alert">{error}</p>}
    {!busy && report && result && !error && <>
      <p className="scan-summary" role="status">已檢查 {report.visited} 個資料夾，找到 {report.models.length} 個 Qwen3-TTS 模型</p>
      {report.truncated && <p className="muted">已達掃描上限，請改填更接近模型的子資料夾。</p>}
      {report.models.length === 0 && <p className="muted">找不到權重時，仍可用 Edge TTS 生成有聲書。</p>}
      {result.engines.some(e => e.id === 'sapi') && <p className="muted">
        Windows SAPI 已偵測到 {result.engines.find(e => e.id === 'sapi')!.voices.length} 個桌面語音。
      </p>}
      <div className="models">
        {report.models.map(m => {
          const engine = result.engines.find(e => e.id === m.engine)
          return <article key={m.key}>
            <div><h3>{m.name}</h3><p>{m.path}</p></div>
            {engine ? <button className="button secondary" onClick={() => { choose(engine); close() }}>
              {m.kind === 'base' ? '複製聲音' : '使用模型'}
            </button> : <span>{m.complete ? '待設定 Python' : '缺少模型檔'}</span>}
          </article>
        })}
      </div>
      {report.models.length > 0 && <p className="muted">
        {report.runtime ? '已設定推論環境。實際載入與相容性會在合成時確認。' : '請在 .pagevox.json 指定已安裝 qwen-tts 的 Python，然後重新掃描。'}
      </p>}
      {report.skipped > 0 && <p className="muted">有 {report.skipped} 個目錄或設定檔無法讀取，已略過。</p>}
    </>}
  </Dialog>
}

function RecordingDialog({ initial, close, save }: {
  initial?: Recording; close: () => void; save: (clip?: Recording) => void
}) {
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState(initial?.file)
  const [transcript, setTranscript] = useState(initial?.transcript || '')
  const [approved, confirm] = useState(!!initial)
  const [warning, warn] = useState('')
  const [audio, setAudio] = useState('')
  useEffect(() => {
    if (!file) return
    const url = URL.createObjectURL(file)
    setAudio(url)
    return () => URL.revokeObjectURL(url)
  }, [file])
  function choose(next?: File) {
    if (!next) return
    if (next.size === 0 || next.size > 20 * 1024 ** 2) {
      warn('請選擇非空白且不超過 20 MB 的檔案。')
      return
    }
    setTranscript('')
    confirm(false)
    warn('')
    setFile(next)
  }
  return <Dialog title="複製我的聲音" close={close}>
    <div className="record-form">
      <p className="muted">選一段安靜、清晰的單人錄音，建議 5 至 15 秒。試聽或生成時只會交給本機 Qwen3-TTS，所有章節共用同一音色。</p>
      <input type="file" ref={input} hidden accept=".mp3,.wav,.m4a,.aac,.flac,.ogg,.opus,.webm"
        aria-label="選擇參考錄音" onChange={e => { choose(e.target.files?.[0]); e.target.value = '' }} />
      <button className="clip-drop" onClick={() => input.current?.click()}
        onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); choose(e.dataTransfer.files[0]) }}>
        {file ? <FileAudio /> : <Upload />}
        <strong>{file?.name || '選擇或拖入錄音'}</strong>
        <small>{file ? '按一下更換錄音' : 'WAV、MP3、M4A 等 · 3 至 30 秒 · 上限 20 MB'}</small>
      </button>
      {warning && <p role="alert">{warning}</p>}
      {file && audio && <audio controls src={audio} aria-label="播放參考錄音" />}
      <label className="field">錄音逐字稿（選填）
        <textarea placeholder="填入錄音中實際說的話，能幫助模型掌握語氣。留空時只取音色特徵。"
          maxLength={800} value={transcript} onChange={e => setTranscript(e.target.value)} />
      </label>
      <label className="permission">
        <input type="checkbox" checked={approved} onChange={e => confirm(e.target.checked)} />
        我確認這是我的聲音，或已取得聲音本人的授權。
      </label>
      <div className="row">
        {initial && <button className="text-link" onClick={() => { save(); close() }}>移除錄音</button>}
        <button className="button primary" disabled={!file || !approved || !!warning}
          onClick={() => { if (file && approved) { save({ file, transcript: transcript.trim() }); close() } }}>
          <Check />使用這段錄音
        </button>
      </div>
    </div>
  </Dialog>
}

const sources = [
  { mode: 'local', label: '本機', Icon: Monitor },
  { mode: 'edge', label: 'Edge TTS', Icon: Cloud },
  { mode: 'clone', label: '我的聲音', Icon: Mic },
  { mode: 'cast', label: '多角色', Icon: Users },
] as const

export interface VoiceProps {
  engines: Engine[]; options: Settings; update: (v: Settings) => void; locked: boolean
  mode: Mode; switchMode: (mode: Mode, engine?: Engine) => void
  clip?: Recording; setClip: (value?: Recording) => void
  profiles: Profile[]; profile?: Profile; selectProfile: (id: string, list?: Profile[]) => void
  saveVoice: (name: string) => Promise<void>; libraryMessage: string
  allowed: boolean; setAllowed: (value: boolean) => void
  scanned: (result: ScanResult) => void
}

export function Scanner({ locked, scanned, switchMode }: VoiceProps) {
  const [visible, show] = useState(false)
  const [path, setPath] = useState('')
  return <>
    <button type="button" className="scanner" disabled={locked} onClick={() => show(true)}>
      <FolderSearch />掃描模型
    </button>
    {visible && <ScanDialog close={() => show(false)} received={scanned} path={path} setPath={setPath}
      choose={engine => switchMode(engine.mode, engine)} />}
  </>
}

type LibraryAction = 'save' | 'rename' | 'remove'

function VoiceEditor({ action, close, voice }: {
  action: LibraryAction; close: () => void; voice: VoiceProps
}) {
  const { profile, clip, saveVoice, selectProfile } = voice
  const [name, setName] = useState(action === 'rename' ? profile?.name || '' : '')
  const [busy, setBusy] = useState(false)
  const [error, warn] = useState('')
  const deleting = action === 'remove'
  const title = { save: '存入本機聲音庫', rename: '重新命名聲音', remove: '刪除聲音' }[action]
  const submit = { save: '儲存並選用', rename: '儲存新名稱', remove: '確定刪除' }[action]
  async function apply() {
    if (busy) return
    setBusy(true)
    warn('')
    try {
      if (action === 'save') await saveVoice(name.trim())
      else if (profile) {
        const list = await api<Profile[]>('voices/' + profile.id, deleting ? 'DELETE' : 'PATCH',
          deleting ? undefined : { name: name.trim() })
        selectProfile(deleting ? '' : profile.id, list)
      }
      close()
    } catch (e) { warn(describe(e)) }
    finally { setBusy(false) }
  }
  return <Dialog title={title} close={() => { if (!busy) close() }}>
    <form className="editor voice-editor" onSubmit={event => { event.preventDefault(); void apply() }}>
      {deleting ? <p>確定要從本機聲音庫永久刪除「{profile?.name}」嗎？已生成的有聲書與試聽檔會保留。</p> :
        <label>聲音名稱
          <input type="text" value={name} placeholder="例如：我的說書聲" required maxLength={40}
            autoComplete="off" onChange={event => setName(event.target.value)} />
        </label>}
      {action === 'save' && <div className="library-note">
        <HardDrive aria-hidden="true" />
        <div><strong>只儲存在這台電腦</strong>
          <p>{clip?.transcript
            ? '儲存音色特徵、語音編碼與逐字稿，語音編碼可還原錄音內容。'
            : '只儲存音色特徵。'}不保留原始錄音檔。下次選擇這個名稱就能直接朗讀。</p>
        </div>
      </div>}
      {error && <p role="alert">{error}</p>}
      <div className="row">
        <button type="button" className="button secondary" disabled={busy} onClick={close}>{deleting ? '保留' : '取消'}</button>
        <button className="button primary" disabled={busy || (!deleting && !name.trim())}>
          {busy ? '處理中…' : submit}
        </button>
      </div>
    </form>
  </Dialog>
}

function VoiceLibrary({ voice, current }: { voice: VoiceProps; current?: Engine }) {
  const { profiles, profile, selectProfile, clip, setClip, libraryMessage } = voice
  const [dialog, open] = useState(false)
  const [action, edit] = useState<LibraryAction>()
  return <div className="voice-library">
    <div className="row library-head">
      <strong><Library aria-hidden="true" />本機聲音庫</strong>
      {profile ? <div className="library-tools">
        <button onClick={() => edit('rename')}><Pencil />重新命名</button>
        <button onClick={() => edit('remove')}><Trash2 />刪除</button>
      </div> : clip && current ? <button onClick={() => edit('save')}><Save />存入聲音庫</button> : null}
    </div>
    {profiles.length > 0 && <div className="select-wrap">
      <select aria-label="本機聲音庫" value={profile?.id || ''} onChange={event => selectProfile(event.target.value)}>
        <option value="">選擇已儲存的聲音</option>
        {profiles.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select>
      <ChevronDown />
    </div>}
    {profile && profile.family !== current?.family &&
      <p className="muted" role="alert">這個聲音需要 {profile.model}，請選擇或重新掃描相容模型。</p>}
    {libraryMessage && <p className="library-success" role="status"><Check />{libraryMessage}</p>}
    {current && <div className="clip-buttons">
      <button className="clip-trigger" onClick={() => open(true)}>
        {clip ? <FileAudio /> : <Upload />}<span>{clip ? clip.file.name : '上傳我的錄音'}</span>
        {!clip && <small>3–30 秒</small>}
      </button>
      {clip && <button aria-label="移除錄音" className="icon-button" onClick={() => setClip()}><X /></button>}
    </div>}
    {!clip && !profiles.length && current &&
      <p className="muted">上傳後可直接試聽，或命名儲存，下次從這裡選用。</p>}
    {dialog && <RecordingDialog initial={clip} save={setClip} close={() => open(false)} />}
    {action && <VoiceEditor action={action} close={() => edit(undefined)} voice={voice} />}
  </div>
}

export function VoiceSource(voice: VoiceProps) {
  const { engines, options, update, mode, switchMode, allowed, setAllowed } = voice
  const choices = engines.filter(e => e.mode === engineMode(mode))
  const current = choices.find(e => e.id === options.engine)
  return <>
    <div className="sources" role="group" aria-label="朗讀來源">
      {sources.map(({ mode: id, label, Icon }) =>
        <button key={id} type="button" aria-pressed={mode === id} onClick={() => switchMode(id)}>
          <Icon />{label}
        </button>)}
    </div>
    {!current ? <div className="unavailable">
      <strong>{engineMode(mode) === 'clone' ? '需要 Qwen3-TTS Base 模型' : '尚未找到本機語音'}</strong>
      <p>請按上方「掃描模型」檢查資料夾，或選用 Edge TTS 線上朗讀。</p>
      <button className="text-link" onClick={() => switchMode('edge')}>改用 Edge TTS</button>
    </div> : <>
      {mode !== 'edge' && <Select label="本機模型" value={options.engine} choices={choices} change={id =>
        update({ ...options, engine: id, voice: choices.find(e => e.id === id)!.voices[0].id })} />}
      {engineMode(mode) !== 'clone' && <Select label="朗讀聲音" value={options.voice} choices={current.voices}
        change={voice => update({ ...options, voice })} />}
      {mode === 'edge' && <div className="consent">
        <label className="permission"><input type="checkbox" checked={allowed} onChange={e => setAllowed(e.target.checked)} />
          我同意試聽與生成時，將要朗讀的文字傳送至 Microsoft 線上語音服務。
        </label>
      </div>}
    </>}
    {mode === 'clone' && (current || voice.profiles.length > 0) &&
      <VoiceLibrary voice={voice} current={current} />}
  </>
}
