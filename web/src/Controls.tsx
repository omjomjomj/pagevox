import { useEffect, useRef, useState } from 'react'
import { ArrowDownToLine, ChevronDown, Play, Trash2, X } from 'lucide-react'
import { api, audioUrl, describe, type Engine, type Job, type Option, type Settings } from './studio'
import { Dialog, Wave } from './common'

function Select({ label, choices, value, change }: {
  label: string; choices: Option[]; value: string; change: (id: string) => void
}) {
  return <label className="field">{label}
    <span className="select-wrap">
      <select value={value} onChange={event => change(event.target.value)}>
        {!choices.length && <option value="">尚未偵測到</option>}
        {choices.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select>
      <ChevronDown />
    </span>
  </label>
}

function Player({ job }: { job: Job }) {
  const audio = useRef<HTMLAudioElement>(null)
  useEffect(() => {
    if (job.preview) audio.current?.play().catch(() => {})
  }, [job.id, job.preview])
  return <div className="player">
    <audio ref={audio} controls preload="metadata" src={audioUrl(job)} aria-label={job.title}
      onPlay={e => document.querySelectorAll('audio').forEach(el => {
        if (el !== e.currentTarget) el.pause()
      })} />
    {!job.preview && <a className="button primary" href={audioUrl(job) + '?download'} download>
      <ArrowDownToLine />下載 {job.format.toUpperCase()}
    </a>}
  </div>
}

export function Controls({ engines, options, update, canStart, locked, start, cancel, job, dismiss }: {
  engines: Engine[]; options: Settings; update: (v: Settings) => void; canStart: boolean; locked: boolean
  start: (preview: boolean) => void; cancel: () => void; job: Job | null; dismiss: () => void
}) {
  const engine = engines.find(e => e.id === options.engine)
  const { speed } = options
  return <section className="panel settings">
    <h2>
      <svg viewBox="0 0 28 28" fill="none" stroke="currentColor" strokeLinecap="round" aria-hidden="true">
        <path d="M1 6h5m6 0h15M1 14h15m6 0h5M1 22h8m6 0h12" />
        <circle cx="9" cy="6" r="3"/><circle cx="19" cy="14" r="3"/><circle cx="12" cy="22" r="3"/>
      </svg>朗讀設定
    </h2>
    <fieldset disabled={locked || !engine}>
      <Select label="本機模型" value={options.engine} choices={engines} change={id =>
        update({ ...options, engine: id, voice: engines.find(e => e.id === id)!.voices[0].id })} />
      <Select label="朗讀聲音" value={options.voice} choices={engine?.voices || []}
        change={voice => update({ ...options, voice })} />
      <label className="field speed">
        <span className="row">語速<output>{speed.toFixed(1)} ×</output></span>
        <input type="range" aria-label="語速" min="0.6" max="1.5" step="0.1" value={speed}
          style={{ backgroundSize: ((speed - .6) / .9 * 100) + '% 100%' }}
          onChange={e => update({ ...options, speed: e.target.valueAsNumber })} />
      </label>
      <div className="field formats">
        <span id="format-label">輸出格式</span>
        <div className="segments" role="group" aria-labelledby="format-label">
          {['mp3', 'm4b', 'wav'].map(format =>
            <button key={format} aria-pressed={format === options.format}
              onClick={() => update({ ...options, format })}>{format.toUpperCase()}</button>)}
        </div>
      </div>
    </fieldset>
    <div className="actions" aria-live="polite">
      {job?.status === 'running' ? <div className="progress">
        <div className="row"><strong>{job.message}</strong><span>{job.progress}%</span></div>
        <progress value={job.progress} max="100" />
        <button className="button secondary" onClick={cancel} disabled={job.message === '正在取消'}>取消生成</button>
      </div> : <>
        {job?.status === 'done' && <div className="result">
          <div className="row"><strong>{job.preview ? '試聽片段' : job.title + ' · 已完成'}</strong>
            <button aria-label="收起播放器" className="icon-button" onClick={dismiss}><X /></button>
          </div>
          <Player job={job} key={job.id} />
        </div>}
        {(!job || job.status !== 'done') && <button className="button secondary" disabled={!canStart}
          onClick={() => start(true)}><Play />試聽聲音</button>}
        {(!job || job.preview || job.status !== 'done') &&
          <button className="button primary" disabled={!canStart} onClick={() => start(false)}>
            <Wave />生成有聲書
          </button>}
      </>}
    </div>
  </section>
}

export function History({ back, removed, active }: {
  back: () => void; removed: (id: string) => void; active: boolean
}) {
  const [items, setItems] = useState<Job[]>()
  const [error, fail] = useState('')
  const [deleting, ask] = useState<Job | null>(null)
  useEffect(() => {
    const controller = { stale: false }
    api<Job[]>('history').then(list => { if (!controller.stale) setItems(list) })
      .catch(e => fail(describe(e)))
    return () => { controller.stale = true }
  }, [active])
  async function remove(job: Job) {
    ask(null)
    try {
      await api('jobs/' + job.id, 'DELETE')
      setItems(prev => prev?.filter(item => item.id !== job.id))
      removed(job.id)
      fail('')
    } catch (e) { fail(describe(e)) }
  }
  return <section className="panel history-list">
    {active && <button className="text-link" onClick={back}>有工作正在生成，返回工作臺查看</button>}
    {error && <p role="alert">{error}</p>}
    {!items && !error && <p>載入中…</p>}
    {items?.length === 0 && <div className="empty">
      <Wave /><h2>還沒有完成的有聲書</h2>
      <button className="button dark" onClick={back}>返回工作臺</button>
    </div>}
    {items?.map(job => <article className="history-item" key={job.id}>
      <div className="metadata">
        <h2>{job.title}</h2>
        <p>{new Date(job.created * 1000).toLocaleString('zh-TW')} · {job.total} 章 · {job.speed.toFixed(1)}×</p>
        <p>{job.speaker} · {((job.size || 0) / 1048576).toFixed(2)} MB</p>
      </div>
      <Player job={job} />
      <button className="icon-button" aria-label={'刪除' + job.title} onClick={() => ask(job)}><Trash2 /></button>
    </article>)}
    {deleting && <Dialog title="刪除音檔" close={() => ask(null)}>
      <p>確定要從本機永久刪除《{deleting.title}》及這筆生成紀錄嗎？已下載的副本會保留。</p>
      <div className="row confirm">
        <button className="button secondary" onClick={() => ask(null)}>保留</button>
        <button className="button primary" onClick={() => remove(deleting)}>確定刪除</button>
      </div>
    </Dialog>}
  </section>
}
