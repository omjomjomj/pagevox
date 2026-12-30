import { useRef, useState } from 'react'
import { BookOpen, Check, ChevronRight, Minus, Upload } from 'lucide-react'
import { Dialog } from './common'
import type { Book, Chapter } from './studio'

export function ImportZone({ locked, loading, onFile }: {
  locked: boolean; loading: boolean; onFile: (file?: File) => void
}) {
  const input = useRef<HTMLInputElement>(null)
  const [dragging, drag] = useState(false)
  return <section className={'dropzone' + (dragging && !locked ? ' dragging' : '')}
    onDragOver={e => { e.preventDefault(); drag(true) }}
    onDragLeave={e => { if (!e.currentTarget.contains(e.relatedTarget as Node)) drag(false) }}
    onDrop={e => { e.preventDefault(); drag(false); if (!locked) onFile(e.dataTransfer.files[0]) }}>
    <div>
      <h2>拖曳電子書到這裡</h2>
      <p>支援 EPUB、PDF、TXT</p>
      <input type="file" hidden ref={input} aria-label="電子書檔案" accept=".epub,.pdf,.txt"
        onChange={e => { onFile(e.target.files?.[0]); e.target.value = '' }} />
      <button className="button dark" disabled={locked} onClick={() => input.current?.click()}>
        <Upload />{loading ? '讀取檔案中' : '選擇檔案'}
      </button>
    </div>
    <img src="/books.png" alt="" draggable="false" />
  </section>
}

function CheckBox({ label, checked, partial, disabled, onChange }: {
  label: string; checked: boolean; partial?: boolean; disabled: boolean; onChange: () => void
}) {
  return <span className="checkbox">
    <input type="checkbox" aria-label={label} checked={checked} disabled={disabled}
      ref={el => { if (el) el.indeterminate = !!partial }} onChange={onChange} />
    {partial ? <Minus /> : checked && <Check />}
  </span>
}

function Editor({ chapter, close, save }: {
  chapter: Chapter; close: () => void; save: (c: Chapter) => void
}) {
  const [text, setText] = useState(chapter.text)
  const [title, setTitle] = useState(chapter.title)
  return <Dialog title="校訂章節" close={close}>
    <form className="editor" onSubmit={e => {
      e.preventDefault()
      save({ title: title.trim(), text: text.trim() })
      close()
    }}>
      <label>章節名稱<input maxLength={120} required value={title} onChange={e => setTitle(e.target.value)} /></label>
      <label>朗讀文字<textarea required value={text} onChange={e => setText(e.target.value)} /></label>
      <div className="row"><span>{text.length.toLocaleString()} 字</span>
        <button type="submit" className="button primary" disabled={!text.trim() || !title.trim()}>儲存修改</button>
      </div>
    </form>
  </Dialog>
}

export function Chapters({ book, example, selected, setSelection, save, locked }: {
  book: Book; example: boolean; selected: Set<number>; setSelection: (s: Set<number>) => void
  save: (i: number, c: Chapter) => void; locked: boolean
}) {
  const [editing, edit] = useState<number | null>(null)
  const all = selected.size === book.chapters.length
  function toggle(index: number) {
    const changed = new Set(selected)
    if (changed.has(index)) changed.delete(index)
    else changed.add(index)
    setSelection(changed)
  }
  return <section className="panel chapters">
    <div className="row chapter-head">
      <h2>章節清單</h2>
      <span>已選 {selected.size} / {book.chapters.length}</span>
    </div>
    <div className="row book-title">
      <div><BookOpen /><h3 title={book.title}>{book.title}</h3>{example && <small>範例</small>}</div>
      <label><CheckBox checked={all} partial={!all && selected.size > 0} label="全選" disabled={locked}
        onChange={() => setSelection(new Set(all ? [] : book.chapters.keys()))} />全選</label>
    </div>
    <div className="chapter-list">
      {book.chapters.map((c, index) => <div className="chapter" key={index}>
        <CheckBox label={'選擇' + c.title} checked={selected.has(index)} disabled={locked} onChange={() => toggle(index)} />
        <button type="button" onClick={() => edit(index)} disabled={locked} aria-label={'校訂' + c.title}>
          <span className="number">{String(index + 1).padStart(2, '0')}</span>
          <span className="name">{c.title}</span>
          <span className="count">{c.text.length.toLocaleString()} 字</span><ChevronRight />
        </button>
      </div>)}
    </div>
    {editing !== null && <Editor chapter={book.chapters[editing]} close={() => edit(null)} save={c => save(editing, c)} />}
  </section>
}
