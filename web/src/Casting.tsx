import { useEffect, useMemo, useState } from 'react'
import { Check, ChevronDown, ChevronLeft, ChevronRight, ListChecks, Play, Plus, Users } from 'lucide-react'
import { Dialog } from './common'
import { api, describe, type Book, type Engine, type Profile } from './studio'

export const dialogueExample: Book = {
  title: '末班列車',
  chapters: [
    { title: '第一章 月臺', text: '月臺上只剩最後一盞燈。\n小晴問：「你聽見了嗎？」\n「是火車的聲音。」阿明答道。' },
    { title: '第二章 出發', text: '遠方傳來一聲汽笛。\n阿明：「我們走吧！」\n小晴：「好，一起出發！」' },
  ],
}

const narrator = '旁白'
const unknown = '待確認'
interface Line {
  role: string
  text: string
  source: 'narration' | 'label' | 'explicit' | 'inferred' | 'unknown' | 'manual'
}
type Script = Line[][]
type RoleInfo = { name: string; count: number }
const flagged = (line: Line) => line.role === unknown || line.source === 'inferred'
const readable = (line: Line) => /[\p{L}\p{N}_]/u.test(line.text)
const newRole = '+'

export function useCasting(book: Book, selected: Set<number>, enabled: boolean, engine: Engine | undefined,
  profiles: Profile[], reset: () => void) {
  const [plan, setPlan] = useState<{ book: Book; script: Script }>()
  const [choices, setChoices] = useState(new Map<string, string>())
  const [error, fail] = useState('')
  const [attempt, retry] = useState(0)
  const script = plan?.book === book ? plan.script : undefined

  useEffect(() => {
    if (!enabled || plan?.book === book) return
    let stale = false
    fail('')
    // Keep corrections in untouched chapters even when the user edits a chapter's source.
    const changed = book.chapters.flatMap((chapter, index) => plan?.book.chapters[index]?.text === chapter.text ? [] : [index])
    if (plan && !changed.length) {
      setPlan({ book, script: plan.script })
      return
    }
    api<Script>('dialogue', 'POST', { chapters: changed.map(i => ({ text: book.chapters[i].text })) })
      .then(result => {
        if (stale) return
        const byIndex = new Map(changed.map((index, i) => [index, result[i]]))
        setPlan({ book, script: book.chapters.map((_, index) => byIndex.get(index) ?? plan!.script[index]) })
      }).catch(e => { if (!stale) fail(describe(e)) })
    return () => { stale = true }
  }, [enabled, book, plan, attempt])

  const { roles, names, pending } = useMemo(() => {
    const counts = new Map<string, number>()
    const all = new Set<string>([narrator])
    let pending = 0
    script?.forEach((lines, index) => {
      for (const line of lines) {
        all.add(line.role)
        if (!selected.has(index) || !readable(line)) continue
        counts.set(line.role, (counts.get(line.role) || 0) + 1)
        if (flagged(line)) pending++
      }
    })
    const roles: RoleInfo[] = [...counts].map(([name, count]) => ({ name, count }))
    const weight = (key: string) => key === narrator ? 0 : key === unknown ? 2 : 1
    roles.sort((a, b) => weight(a.name) - weight(b.name))
    all.add(unknown)
    return { roles, names: [...all], pending }
  }, [script, selected])

  const voices = profiles.filter(p => p.family === engine?.family)
  const valid = new Set(voices.map(v => v.id))
  const voiceFor = (name: string) => {
    const id = choices.get(name)
    return id && valid.has(id) ? id : ''
  }
  const assigned = roles.filter(r => !!voiceFor(r.name)).length
  const ready = Boolean(script && roles.length && assigned === roles.length)
  function assign(role: string, id: string) {
    setChoices(prev => new Map(prev).set(role, id))
    reset()
  }
  function revise(chapter: number, index: number, name: string, all: boolean) {
    if (!script) return
    const original = script[chapter][index].role
    const next = script.map((lines, i) => {
      if (!all && i !== chapter) return lines
      return lines.map((line, j): Line => {
        if (all ? line.role !== original : j !== index) return line
        return { ...line, role: name, source: line.source === 'label' ? 'label' : 'manual' }
      })
    })
    setPlan({ book, script: next })
    if (all && name !== original) {
      const merging = script.some(lines => lines.some(line => line.role === name))
      setChoices(prev => {
        const mapped = new Map(prev)
        if (!merging || !mapped.has(name)) {
          mapped.delete(name)
          if (mapped.has(original)) mapped.set(name, mapped.get(original)!)
        }
        mapped.delete(original)
        return mapped
      })
    }
    reset()
  }

  function request(preview: boolean, only?: string) {
    if (!script) throw new Error('請等候角色辨識完成。')
    if (preview) {
      // Send a short sample for each of the first four speakers, never the entire manuscript.
      const samples = new Map<string, { title: string; text: string; lines: Line[] }>()
      for (const [index, lines] of script.entries()) {
        if (!selected.has(index)) continue
        for (const line of lines) {
          if ((only && only !== line.role) || samples.has(line.role) || !readable(line)) continue
          const text = line.text.trim().slice(0, 200).replace(/[\uD800-\uDBFF]$/, '').trim()
          samples.set(line.role, { title: book.chapters[index].title, text, lines: [{ ...line, text }] })
          if (only || samples.size === 4) break
        }
        if ((only && samples.size) || samples.size === 4) break
      }
      if (!samples.size) throw new Error('找不到可試聽的台詞。')
      const cast = Object.fromEntries([...samples.keys()].map(name => [name, voiceFor(name)]))
      return { cast, chapters: [...samples.values()] }
    }
    const cast = Object.fromEntries(roles.map(item => [item.name, voiceFor(item.name)]))
    const chapters = book.chapters.flatMap((chapter, index) =>
      selected.has(index) ? [{ ...chapter, lines: script[index] }] : [])
    return { cast, chapters }
  }

  function clear() {
    setPlan(undefined)
    setChoices(new Map())
    fail('')
  }
  return { book, selected, script, error, retry: () => retry(n => n + 1), pending, roles, names, voices, assigned,
    voiceFor, assign, ready, request, revise, clear }
}

export type Casting = ReturnType<typeof useCasting>

function ScriptEditor({ cast, close }: { cast: Casting; close: () => void }) {
  const { book, script, names, selected, revise } = cast
  const [chapter, jump] = useState(book.chapters.findIndex((_, i) => selected.has(i)))
  const [flaggedOnly, filter] = useState(false)
  const [offset, move] = useState(0)
  const [newIndex, add] = useState<number>()
  const [name, typeName] = useState('')
  const [all, applyAll] = useState(false)
  const current = Math.max(chapter, 0)
  const lines = script![current]
  const review = lines.flatMap((line, i) => !flaggedOnly || flagged(line) ? [i] : [])
  const pageSize = 10
  const page = Math.min(offset, Math.max(0, Math.ceil(review.length / pageSize) - 1))
  const start = page * pageSize
  function update(index: number, role: string) {
    revise(current, index, role, all)
    add(undefined)
    applyAll(false)
    typeName('')
  }
  function resetPage() {
    move(0)
    add(undefined)
    applyAll(false)
  }
  const trimmed = name.trim()
  const invalid = !trimmed || trimmed === newRole
  return <Dialog title="校對台詞" close={close}>
    <div className="script-editor">
      <div className="select-wrap">
        <select aria-label="校對章節" value={current} onChange={event => {
          jump(Number(event.target.value)); resetPage()
        }}>
          {book.chapters.map((c, index) =>
            <option key={index} value={index}>{c.title}{!selected.has(index) && '（未勾選）'}
              {script![index].some(flagged) && ' · 需核對'}</option>)}
        </select><ChevronDown />
      </div>
      <div className="review-options">
        <label className="permission"><input type="checkbox" checked={flaggedOnly} onChange={event => {
          filter(event.target.checked); resetPage()
        }} />只看待確認與推測</label>
        <label className="permission"><input type="checkbox" checked={all}
          onChange={event => applyAll(event.target.checked)} />下次變更套用至全書同名角色</label>
      </div>
      <div className="line-list" key={current + '-' + page + '-' + flaggedOnly}>
        {!review.length && <p className="muted">本章沒有符合條件的台詞。</p>}
        {review.slice(start, start + pageSize).map(i => {
          const line = lines[i]
          return <div key={i} className={'script-line' + (flagged(line) ? ' flagged' : '')}>
            <div className="select-wrap">
              <select aria-label={'第 ' + (i + 1) + ' 段說話者'} value={newIndex === i ? newRole : line.role}
                onChange={event => {
                  if (event.target.value === newRole) { add(i); typeName('') }
                  else update(i, event.target.value)
                }}>
                {names.map(n => <option key={n}>{n}</option>)}
                <option value={newRole}>＋ 新增角色</option>
              </select>
              <ChevronDown />
            </div>
            <div className="line-content">
              {line.source === 'inferred' && <button className="confirm-role" onClick={() => {
                revise(current, i, line.role, false); applyAll(false)
              }}><Check />確認推測</button>}
              {line.source === 'label' && <span>角色標籤</span>}
              {line.text}
            </div>
            {newIndex === i && <form className="add-role" onSubmit={event => {
              event.preventDefault(); if (!invalid) update(i, trimmed)
            }}>
              <input aria-label="角色名稱" placeholder="輸入角色名稱" autoFocus maxLength={40}
                value={name} onChange={event => typeName(event.target.value)} />
              <button className="button dark" disabled={invalid}><Plus />指定</button>
              <button type="button" className="text-link" onClick={() => add(undefined)}>取消</button>
            </form>}
          </div>
        })}
      </div>
      <div className="row script-foot">
        <div className="row">
          <button className="icon-button" aria-label="上一頁" disabled={!page}
            onClick={() => { move(page - 1); add(undefined) }}><ChevronLeft /></button>
          <span>{page + 1} / {Math.max(1, Math.ceil(review.length / pageSize))}</span>
          <button className="icon-button" aria-label="下一頁" disabled={start + pageSize >= review.length}
            onClick={() => { move(page + 1); add(undefined) }}><ChevronRight /></button>
        </div>
        <button className="button primary" onClick={close}><Check />完成校對</button>
      </div>
    </div>
  </Dialog>
}

export function CastPanel({ cast, library, audition, example }: {
  cast: Casting; library: () => void; audition: (role: string) => void; example?: () => void
}) {
  const [review, show] = useState(false)
  if (cast.error) return <div role="alert">{cast.error} <button className="text-link" onClick={cast.retry}>重試辨識</button></div>
  if (!cast.script) return <div role="status" className="muted">正在本機辨識角色與對話…</div>
  return <section className="casting">
    <div className="row cast-head">
      <strong><Users />角色配音</strong>
      <button onClick={() => show(true)}><ListChecks />校對台詞</button>
    </div>
    {example && <button className="text-link cast-example" onClick={example}>載入多角色範例《末班列車》</button>}
    {cast.pending > 0 && <button className="cast-warning" onClick={() => show(true)}>
      有 {cast.pending} 段待確認或推測的台詞，請核對說話者。</button>}
    {cast.roles.length === 0 && <p className="muted">請先勾選要朗讀的章節。</p>}
    {cast.voices.length ? <>
      <div className="cast-rows">
        {cast.roles.map(({ name, count }, i) => <div className="cast-row" key={name}>
          <span className={'role-tag role-' + (name === narrator ? 'n' : i % 4)} title={name}>{name}</span>
          <div className="select-wrap">
            <select aria-label={name + '的聲音'} value={cast.voiceFor(name)}
              onChange={event => cast.assign(name, event.target.value)}>
              <option value="">選擇音色</option>
              {cast.voices.map(v => <option key={v.id} value={v.id}>{v.name}</option>)}
            </select>
            <ChevronDown />
          </div>
          <button className="icon-button" disabled={!cast.voiceFor(name)} title={'試聽' + name + '（共 ' + count + ' 段）'}
            aria-label={'試聽' + name} onClick={() => audition(name)}><Play /></button>
        </div>)}
      </div>
      <div className="row cast-summary">
        <span>已指派 {cast.assigned} / {cast.roles.length} 個聲部</span>
        <button className="text-link" onClick={library}>管理聲音庫</button>
      </div>
    </> : <div className="unavailable">
      {cast.roles.length > 0 && <div className="role-list">
        {cast.roles.slice(0, 10).map(({ name }, i) =>
          <span key={name} className={'role-tag role-' + (name === narrator ? 'n' : i % 4)}>{name}</span>)}
        {cast.roles.length > 10 && <span>共 {cast.roles.length} 個聲部</span>}
      </div>}
      <p>目前模型沒有可用音色。請先把錄音存入本機聲音庫，再回來指派配音。</p>
      <button className="text-link" onClick={library}>前往我的聲音</button>
    </div>}
    {review && <ScriptEditor cast={cast} close={() => show(false)} />}
  </section>
}
