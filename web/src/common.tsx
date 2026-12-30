import { useEffect, useRef, type ReactNode } from 'react'
import { CircleHelp, X } from 'lucide-react'
import type { Studio } from './studio'

export function Wave() {
  return <svg viewBox="0 0 44 44" fill="none" className="wave" aria-hidden="true">
    <path d="M3 17v10M12 10v24M22 4v36M32 11v22M41 16v12" stroke="currentColor" strokeWidth="4.8" strokeLinecap="round" />
  </svg>
}

export function Header({ history, navigate, help, studio }: {
  history: boolean; navigate: (value: boolean) => void; help: () => void; studio?: Studio
}) {
  return <header><div className="container topbar">
    <div className="brand"><Wave />PageVox</div>
    <nav aria-label="主要導覽">
      <button aria-current={!history ? 'page' : undefined} onClick={() => navigate(false)}>工作臺</button>
      <button aria-current={history ? 'page' : undefined} onClick={() => navigate(true)}>生成紀錄</button>
    </nav>
    <div className="utilities">
      <div className={studio?.ready ? 'online' : 'offline'} role="status">
        <i />{!studio ? '連線中' : studio.ready ? '本機引擎就緒' : '引擎尚未就緒'}
      </div>
      <button className="icon-button" aria-label="使用說明" onClick={help}><CircleHelp /></button>
    </div>
  </div></header>
}

export function Dialog({ title, close, children }: {
  title: string; close: () => void; children: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return <dialog ref={ref} aria-labelledby="dialog-title" onCancel={close}
    onClick={e => { if (e.target === ref.current) close() }}>
    <section className="dialog-body">
      <div className="row dialog-head">
        <h2 id="dialog-title">{title}</h2>
        <button type="button" className="icon-button" onClick={close} aria-label="關閉"><X /></button>
      </div>
      {children}
    </section>
  </dialog>
}

export function Help({ close, notes }: { close: () => void; notes: string[] }) {
  return <Dialog title="使用說明" close={close}>
    <div className="help">
      <h3>匯入與校訂</h3>
      <p>拖入一本未加密的 EPUB、文字型 PDF 或 TXT，檔案上限 50 MB、200 萬字。PDF 每頁列為一章，掃描檔請先做 OCR。點章名即可校訂要朗讀的文字。</p>
      <h3>挑選聲音</h3>
      <p>試聽會朗讀第一個勾選章節的開頭。Windows SAPI 使用已安裝的系統語音。若已設定 Qwen3-TTS，首次載入模型可能需要幾分鐘。</p>
      <h3>下載有聲書</h3>
      <p>MP3 適合一般播放器，M4B 保留章節標記，WAV 則保留未壓縮的聲音。生成時請保持本機程式開啟。重新整理會清除尚未生成的書稿與校訂。</p>
      <h3>本機資料</h3>
      <p>書稿只交給本機程式處理。成品存放在 .pagevox-data，可從「生成紀錄」播放、下載或刪除。試聽檔不列入紀錄，超過 24 小時後在下次清理時移除。</p>
      {notes.map(note => <p role="alert" key={note}>{note}</p>)}
    </div>
  </Dialog>
}
