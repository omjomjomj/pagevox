import { useEffect, useRef, type ReactNode } from 'react'
import { CircleHelp, X } from 'lucide-react'
import { engineMode, type Studio, type Mode } from './studio'

export function Wave() {
  return <svg viewBox="0 0 44 44" fill="none" className="wave" aria-hidden="true">
    <path d="M3 17v10M12 10v24M22 4v36M32 11v22M41 16v12" stroke="currentColor" strokeWidth="4.8" strokeLinecap="round" />
  </svg>
}

export function Header({ history, navigate, help, studio, mode }: {
  history: boolean; navigate: (value: boolean) => void; help: () => void; studio?: Studio; mode: Mode
}) {
  return <header><div className="container topbar">
    <div className="brand"><Wave />PageVox</div>
    <nav aria-label="主要導覽">
      <button aria-current={!history ? 'page' : undefined} onClick={() => navigate(false)}>工作臺</button>
      <button aria-current={history ? 'page' : undefined} onClick={() => navigate(true)}>生成紀錄</button>
    </nav>
    <div className="utilities">
      <div className={studio?.ready && studio.engines.some(e => e.mode === engineMode(mode)) ? (mode === 'edge' ? 'cloud' : 'online') : 'offline'} role="status">
        <i />{!studio ? '連線中' : !studio.ready ? '引擎尚未就緒' : mode === 'edge' ? '線上朗讀' : studio.engines.some(e => e.mode === engineMode(mode)) ? '本機引擎就緒' : '待設定模型'}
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
  return <dialog ref={ref} aria-labelledby="dialog-title" onCancel={event => { event.preventDefault(); close() }}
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
      <h3>掃描本機模型</h3>
      <p>在「朗讀設定」按「掃描模型」可重讀系統語音與 Qwen3-TTS 權重。可貼上額外的本機資料夾完整路徑。Base 用於聲音複製，其他模型提供預設音色。</p>
      <h3>我的聲音</h3>
      <p>選擇 Qwen3-TTS Base，加入 3 至 30 秒的單人錄音。選填與內容一致的逐字稿有助於保留語氣。錄音只供本機模型使用。切換來源或重新整理會清除未儲存的錄音。</p>
      <h3>本機聲音庫</h3>
      <p>確認錄音後按「存入聲音庫」，命名並儲存。下次在「我的聲音」選擇名稱即可試聽或生成。可重新命名或刪除，已生成的檔案不受影響。音色特徵存放在本機，若有逐字稿，會一併儲存逐字稿及可還原錄音內容的語音編碼。</p>
      <h3>多角色配音</h3>
      <p>先在「我的聲音」儲存角色音色。選擇「多角色」會在本機按書中的引號、說話提示與角色標籤分段。按「校對台詞」可指定或新增說話者。推測結果請核對，未能判斷的「待確認」可逐段修改或統一指派一個聲音。</p>
      <p>同一角色在全書共用音色，所有音色必須與同一個 Base 模型相容。可個別試聽角色或合併試聽前四個聲部。換書或重新整理會清除分角設定，修改章節會重新辨識該章。</p>
      <h3>Edge TTS</h3>
      <p>無需本機模型。確認同意後，試聽或生成時會將要朗讀的文字送往 Microsoft 線上語音服務。私人書稿請選本機模式。</p>
      <h3>下載有聲書</h3>
      <p>MP3 適合一般播放器，M4B 保留章節標記，WAV 則保留未壓縮的聲音。生成時請保持本機程式開啟。重新整理會清除尚未生成的書稿與校訂。</p>
      <h3>本機資料</h3>
      <p>本機模式與聲音複製在這台電腦處理書稿，解碼時可能使用暫存檔。成品存放在 .pagevox-data，可從「生成紀錄」播放、下載或刪除。試聽檔不列入紀錄，超過 24 小時後在下次清理時移除。</p>
      {notes.map(note => <p role="alert" key={note}>{note}</p>)}
    </div>
  </Dialog>
}
