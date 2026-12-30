export interface Chapter { title: string; text: string }
export interface Book { title: string; chapters: Chapter[]; skipped?: number }
export interface Option { id: string; name: string }
export type Mode = 'local' | 'edge' | 'clone' | 'cast'
export const engineMode = (mode: Mode) => mode === 'cast' ? 'clone' : mode
export interface Engine extends Option { voices: Option[]; mode: Mode; family?: string }
export interface Profile extends Option { family: string; model: string; created: number }
export interface Recording { file: File; transcript: string }
export interface DetectedModel {
  key: string; kind: string; name: string; path: string; complete: boolean; engine?: string
}
export interface ScanResult extends Studio {
  scan: { visited: number; skipped: number; truncated: boolean; runtime: boolean; models: DetectedModel[] }
}
export interface Settings { engine: string; voice: string; speed: number; format: string }
export interface Job extends Settings {
  mode?: Mode
  kind?: 'save'
  profile?: Profile
  id: string; title: string; model: string; speaker: string; total: number; size?: number
  progress: number; preview: boolean; created: number; message: string
  status: 'running' | 'failed' | 'cancelled' | 'done'
}
export interface Studio { engines: Engine[]; notes: string[]; ready: boolean; active: Job | null }

export const sample: Book = {
  title: '海風來信',
  chapters: [
    { title: '海邊的小站', text: '早班車在海邊的小站停了兩分鐘。我提著一只舊皮箱走下月臺，迎面吹來的風裡，有鹽的味道。站長正在替窗邊的薄荷澆水，抬頭看了我一眼，像是認出一個離開很久的朋友。他從抽屜裡拿出一封淡藍色的信，信封上只有我的名字，沒有郵票，也沒有寄件人的地址。信紙上有一點曬乾的鹽。' },
    { title: '退潮之後', text: '潮水退去，礁石之間留下許多小小的水窪。孩子們捲起褲管，蹲在水邊看寄居蟹搬家。我沿著防波堤往南走，照信上畫的地圖，找到了那座廢棄的燈塔。鐵門早就生了鏽，門旁卻放著一雙乾淨的雨鞋。遠處有人喊我的小名，那聲音穿過一整片銀白色的浪花，和記憶裡一樣清亮。我轉過身，看見外婆的老鄰居朝我揮手。她笑著說，大家都等你一起吃晚飯。' },
    { title: '寄往明天的信', text: '回程的火車上，我把信紙翻到背面，寫下今天看見的海。寫給明天的自己，也寫給多年後，可能會在同一座小站下車的人。我說，如果你來得早，記得帶一把傘。如果你來得晚，就沿著燈塔的方向走，總會有人為你留一盞燈。車窗上映出我的笑臉。這一次，我終於知道信該寄往哪裡了。我在信封上寫了那座小車站的名字。' },
  ],
}

export async function api<T>(url: string, method = 'GET', data?: unknown): Promise<T> {
  const form = data instanceof FormData
  const response = await fetch('/api/' + url, {
    method,
    headers: { 'X-PageVox': '1', ...(!form && data ? { 'Content-Type': 'application/json' } : {}) },
    body: form ? data : JSON.stringify(data),
  }).catch(() => { throw new Error('無法連線到本機工作臺，請確認程式仍在執行。') })
  const result = await response.json().catch(() => { throw new Error('伺服器無法處理請求，請再試一次。') })
  if (!response.ok) {
    const error = new Error(result.error || '請求失敗，請再試一次。')
    if (response.status === 404) error.name = 'MissingJob'
    throw error
  }
  return result
}

export function recordingForm(clip: Recording, payload: object) {
  const form = new FormData()
  const info = JSON.stringify({ ...payload, ownVoice: true, transcript: clip.transcript })
  form.set('payload', new Blob([info], { type: 'application/json' }), 'request.json')
  form.set('reference', clip.file, 'reference.' + clip.file.name.split('.').pop())
  return form
}

export function describe(error: unknown) {
  return error instanceof Error ? error.message : '發生錯誤，請再試一次。'
}

export function audioUrl(job: Job) {
  return '/api/jobs/' + job.id + '/audio'
}
