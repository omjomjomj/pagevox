# PageVox 有聲書工作臺

把 EPUB、文字型 PDF 或 TXT 轉成有聲書。用瀏覽器校訂章節、試聽聲音，選用本機語音、自己的聲音或 Edge TTS，輸出 MP3、M4B 或 WAV。內附三章繁中短篇《海風來信》，啟動後就能試做。

[下載已建置介面的版本](https://github.com/omjomjomj/pagevox/releases/latest) · [選擇朗讀來源](#voices) · [掃描模型](#scan) · [複製自己的聲音](#clone) · [本機聲音庫](#library) · [設定 Qwen3-TTS](#qwen3-tts) · [從原始碼執行](#development)

![工作臺的電子書匯入、章節清單與朗讀設定](docs/studio.png)

*Image: P1 · PageVox 在 Windows 上使用涵涵桌面語音。*

## Windows 快速開始

需要 **Python 3.11 或更新版** 和首次安裝套件的網路連線。沒有本機模型時，選 **Edge TTS** 即可試做。

1. 下載 [PageVox-1.2.0.zip](https://github.com/omjomjomj/pagevox/releases/download/v1.2.0/PageVox-1.2.0.zip)，解壓縮到有寫入權限的資料夾。
2. 雙擊 **Start.cmd**。第一次執行會建立專案專用的 Python 環境並連網安裝相依套件。如果系統找不到 FFmpeg，啟動器會安裝 imageio-ffmpeg。已建置的下載包無須 Node.js。
3. 瀏覽器會開啟 [本機工作臺](http://127.0.0.1:8791/)。保持啟動視窗開啟。先用內建範例或拖入一本電子書，勾選章節。點章名可以分別修改章節標記與朗讀文字。
4. 選擇朗讀來源、語速及格式。**試聽聲音**會取第一個勾選章節開頭最多 48 字。按 **生成有聲書** 後可查看進度及取消。完成後即可播放或下載，也能在 **生成紀錄** 找到成品。

第一次啟動若遇到連接埠衝突，可改用 `python start.py --port 8792`。從 GitHub 的 **Code → Download ZIP** 取得的是原始碼，還需要 Node.js。

升級時先完成舊工作並關閉舊版，將新版解壓縮至新資料夾。若想保留設定、聲音庫與成品，可複製舊版的 `.pagevox.json` 與 `.pagevox-data` 到新版目錄。請勿把這兩項加入公開倉庫。

<a id="voices"></a>
## 選擇朗讀來源

| 朗讀設定 | 適合情境 | 朗讀時的資料處理 |
| --- | --- | --- |
| 本機 | 使用 Windows SAPI 桌面語音或本機 Qwen3-TTS 預設音色 | 安裝好相依套件與權重後，可離線合成。 |
| Edge TTS | 沒有本機模型，或需要台灣華語、粵語、普通話、英語、日語、韓語等現成聲音 | 需要連網。勾選同意後才會將試聽或選取章節的朗讀文字傳給 Microsoft。 |
| 我的聲音 | 已有 Qwen3-TTS Base，想用自己的錄音朗讀整本書 | 在本機處理參考錄音與書稿，所有章節重複使用同一份音色特徵。 |

**線上朗讀** 使用社群維護的 [edge-tts](https://github.com/rany2/edge-tts)，提供 13 個聲音選項，無須 API 金鑰。服務可能遇到限流或連線中斷。換書或切換朗讀來源後須重新同意。合成失敗時不會自動改用線上服務，機密書稿請使用本機模式。

<a id="scan"></a>
## 掃描模型

啟動時會尋找 Windows 桌面語音與 Qwen3-TTS 的 Base、VoiceDesign 和 CustomVoice。按 **掃描模型** 可以查看結果、指定其他模型資料夾的完整路徑，或按 **重新掃描**。選 **使用模型** 朗讀預設音色，選 Base 旁的 **複製聲音** 進入錄音模式。

- 預設檢查設定中的模型和上層資料夾、專案與使用者目錄下的 `models`、Hugging Face 和 ModelScope 常用快取。介面指定的額外位置只影響本次掃描結果，重新啟動後會重設。固定位置可用環境變數 `PAGEVOX_MODEL_DIRS`，Windows 用分號分隔。
- 每次最多檢查 1,600 個資料夾，往下最多五層。避免選擇整個磁碟、網路位置或目錄連結。若找不到，直接填入包含 `config.json` 的模型目錄。
- 掃描只檢查模型種類及必要檔案，不安裝推論環境、不下載權重。出現「待設定 Python」時請參考下方設定。實際能否載入與顯示記憶體需求，以試聽結果為準。

<a id="clone"></a>
## 複製自己的聲音

1. 安裝 [Qwen3-TTS Base](https://github.com/QwenLM/Qwen3-TTS#voice-clone) 和推論環境，掃描後開啟 **我的聲音 → 上傳我的錄音**。使用 Base 即可，無須 VoiceDesign。
2. 選擇或拖入一段清楚、無背景音樂的單人錄音。建議 5 至 15 秒，限 3 至 30 秒、20 MB 以內，支援 WAV、MP3、M4A、AAC、FLAC、OGG、Opus、WebM。
3. 可填寫錄音實際說出的文字。留空時模型僅提取音色特徵，相似程度可能降低。只使用自己的聲音或已取得本人授權的錄音，確認後按 **使用這段錄音**。
4. 匯入電子書，全選章節，先 **試聽聲音**，再按 **生成有聲書**。需要章節導覽時選 M4B。長篇建議先試做一章，確認音色、讀音與時間。

參考錄音與逐字稿只在本機處理，不送往 Edge，也不加入生成紀錄。解碼時可能使用本機暫存檔。切換來源、重新整理或按移除可清除頁面中的錄音。生成的試聽與有聲書仍含合成聲音，請妥善保管。

<a id="library"></a>
## 本機聲音庫

**第一次儲存**　在「我的聲音」確認錄音後，可以先試聽。按 **存入聲音庫**，輸入 1 至 40 個字的名稱，再按 **儲存並選用**。可用不同名稱儲存多個音色，例如「海風旁白」和「睡前故事」。建立時會載入 Qwen3-TTS Base，請等候完成提示。若只想使用一次，直接試聽或生成即可。

**下次使用**　開啟 **我的聲音 → 本機聲音庫**，從下拉選單選擇名稱，即可試聽或產生整本有聲書。換書也會保留目前的選擇。可以重新命名或刪除選定的聲音，已產生的試聽檔和有聲書不會被刪除，既有生成紀錄保留當時的名稱。

![選用海風旁白並準備生成有聲書](docs/library.png)

*Image: P2 · 選用本機聲音庫裡的示範音色。*

### 儲存內容與備份

- 使用 [Qwen3-TTS 的聲音複製功能](https://github.com/QwenLM/Qwen3-TTS#voice-clone) 建立可重複使用的音色特徵，不保存原始錄音檔。若有填逐字稿，會額外儲存模型使用的逐字稿及語音編碼。編碼可以還原錄音內容。若希望只儲存音色特徵，請留空逐字稿。
- 聲音庫位於 `.pagevox-data/voice-library.sqlite3`，只在本機使用，未另行加密。請選用私人資料夾，勿將資料庫或其備份上傳到公開倉庫。備份或搬移前先關閉工作臺，再複製整個 `.pagevox-data`。刪除音色不會清除外部備份。
- 使用既有音色仍需要相容的本機 Base 模型。標準 12Hz 模型請使用建立時相同的規模（1.7B 或 0.6B）。若缺少模型，請先按 **掃描模型**。聲音庫無法用於 Edge TTS。
- 1.1 版沒有保留個人音色。第一次在 1.2 版使用時，需選擇一次原錄音並命名儲存。

## 匯入與輸出

| 格式 | 工作臺如何處理 |
| --- | --- |
| EPUB | 依套件的 spine 順序讀取 XHTML，每份有文字的內容文件形成一章。略過導覽文件與註音標記。 |
| PDF | 每個有文字的頁面列為一章。無文字的頁面會略過。掃描檔需先做 OCR，雙欄或直排建議先校訂。 |
| TXT | 辨識 UTF-8、帶 BOM 的 UTF-16 及常見 Big5。支援「第一章」、Chapter、Markdown 標題等分章方式。 |
| MP3 | 96 kbps 單聲道，適合一般播放器。 |
| M4B | AAC 單聲道，帶章節名稱與時間點。請使用支援章節的播放器查看目錄。 |
| WAV | 16-bit PCM，適合後製，占用空間較大。 |

每次一本，上限 50 MB、200 萬字、3,000 章或 PDF 頁。預設速度 1.0 倍，可調整為 0.6 至 1.5 倍。依照勾選的原始順序合成，章間保留停頓。標題是否朗讀由章節文字決定。請使用有權處理的無加密檔案。

<a id="qwen3-tts"></a>
## 本機 Qwen3-TTS

Qwen 在獨立的 Python 環境執行。需要本機模型資料夾及相容的 PyTorch、torchaudio、soundfile 和 qwen-tts。請先依 [Qwen3-TTS 官方說明](https://github.com/QwenLM/Qwen3-TTS) 安裝推論環境並下載完整權重，包含 speech_tokenizer。PageVox 不會自動下載模型。

在專案根目錄建立 `.pagevox.json`，填入信任的本機 Python 與模型絕對路徑，按 **掃描模型**。使用 Windows 時可用正斜線。以下為單獨使用 Base 的設定範例。

```json
{
  "python": "D:/TTS/venv/Scripts/python.exe",
  "model": "D:/TTS/Qwen3-TTS-12Hz-1.7B-Base",
  "device": "cuda:0"
}
```

也可以複製 `pagevox.example.json` 為 `.pagevox.json`，同時指定 VoiceDesign 與 Base，兩種朗讀方式都能使用。

```json
{
  "python": "D:/TTS/venv/Scripts/python.exe",
  "model": "D:/TTS/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
  "base": "D:/TTS/Qwen3-TTS-12Hz-1.7B-Base",
  "device": "cuda:0"
}
```

- **Base** 支援 1.7B 和 0.6B 的聲音複製。本次實測使用 1.7B。
- **VoiceDesign + Base** 提供溫暖女聲與沉穩男聲。先合成固定的華語參考句，後續章節共用這個音色。首次使用某個聲音會花較久時間。使用華語預設時，僅送往模型的文字副本會經過 OpenCC 繁轉簡，避免模型將繁體中文誤讀為粵語。書稿、檔名與章節標記維持原文。
- **CustomVoice** 可改將 `model` 指向本機的 Qwen3-TTS-12Hz-1.7B-CustomVoice 或 0.6B-CustomVoice，移除 `base`。此模式需另備權重，未在此次硬體測試中實跑。
- **運算裝置** 可在具備相容環境時使用 `cuda:0`，或指定 `cpu`。神經模型逐段生成會比 SAPI 慢，建議先選一章試聽。長書可分批勾選。每個工作限用一個模型，完成後釋放程序。不同硬體和模型的讀音與速度會有差異。
- **進階路徑** 若 CUDA PyTorch 已裝在指定的 Python 中，而 Qwen 套件裝在另一個相容環境，可用選填的 `packages` 字串陣列提供額外的本機 Python 套件搜尋路徑。一般安裝不需要此欄位。

### 本機檔案與限制

- 只監聽 `127.0.0.1`，供個人在本機使用。未提供多人帳戶或遠端存取。請勿透過反向代理對外開放。
- 不把原始電子書加入書庫。重新整理或重新匯入會失去未儲存的文字校訂。上傳處理與合成可能使用暫存檔。
- 成品及書名、聲音等紀錄保存在 `.pagevox-data/`。刪除紀錄會一併刪除其中的成品，已下載的副本不受影響。試聽檔超過 24 小時後，在啟動程式或查看生成紀錄時清理。合成的固定參考音色保存在 `.pagevox-data/.voices/`。
- 每次只開一個生成工作。關閉程式會中止工作，沒有斷點續傳。請先確認磁碟空間，必要時使用「取消生成」。音訊下載與試聽使用瀏覽器內建播放器，個別格式的播放能力取決於瀏覽器。
- 專案不包含任何模型權重。Microsoft 桌面語音、Qwen 模型及其他相依套件各有使用條款。前端套件聲明見 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

<a id="development"></a>
## 從原始碼執行

需要 Python 3.11+、Node.js 22.12+ 與 npm。目前已驗證 Windows。其他系統可嘗試 Edge TTS 或配置 Qwen，尚未做跨平台驗證。

```shell
git clone https://github.com/omjomjomj/pagevox.git
cd pagevox
python start.py
```

第一次執行時，啟動器會在 web 目錄執行 npm ci 與 npm run build。從舊版更新原始碼後，請用下方 npm 指令重新建置前端，再重啟工作臺。以下為 Windows PowerShell 的檢查方式。

```powershell
python start.py --check
npm --prefix web ci
npm --prefix web run build
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

測試使用動態產生的小型電子書。格式測試使用固定 PCM，Windows 上另有實際桌面語音合成檢查。FFprobe 可用時另核對 M4B 標記。測試以替身驗證 Edge 文字傳輸與錄音隔離。實際合成須另外連線至 Edge 或備妥 Qwen 模型。

技術參考見 [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS)、[Microsoft SAPI Speak](https://learn.microsoft.com/en-us/previous-versions/windows/desktop/ms723609%28v%3Dvs.85%29) 與 [FFmpeg 檔案格式與章節中繼資料](https://ffmpeg.org/ffmpeg-formats.html#Metadata-1)。
