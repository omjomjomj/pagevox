# PageVox 有聲書工作臺

把 EPUB、文字型 PDF 或 TXT 轉成有聲書。用瀏覽器校訂章節、試聽聲音，再用電腦上的語音引擎輸出 MP3、M4B 或 WAV。內附三章繁中短篇《海風來信》，啟動後就能試做。

[下載已建置介面的版本](https://github.com/omjomjomj/pagevox/releases/latest) · [設定 Qwen3-TTS](#qwen3-tts) · [從原始碼執行](#development)

![工作臺的電子書匯入、章節清單與朗讀設定](docs/studio.png)

*Image: P1 · PageVox 在 Windows 上使用涵涵桌面語音。*

## Windows 快速開始

需要 **Python 3.11 或更新版**，以及可用的 SAPI 桌面語音或已配置的本機 Qwen3-TTS。Windows 版優先選用涵涵。使用其他語言書稿時，請切換至對應的語音。

1. 下載 Releases 裡的 **PageVox-1.0.0.zip**，解壓縮到有寫入權限的資料夾。
2. 雙擊 **Start.cmd**。第一次執行會建立專案專用的 Python 環境並連網安裝相依套件。如果系統找不到 FFmpeg，啟動器會安裝 imageio-ffmpeg。已建置的下載包無須 Node.js。
3. 瀏覽器會開啟 [本機工作臺](http://127.0.0.1:8791/)。保持啟動視窗開啟。先用內建範例或拖入一本電子書，勾選章節。點章名可以分別修改章節標記與朗讀文字。
4. 選模型、聲音、語速及格式。**試聽聲音**會取第一個勾選章節開頭最多 48 字。按 **生成有聲書** 後可查看進度及取消。完成後即可播放或下載，也能在 **生成紀錄** 找到成品。

本機安裝好相依套件與權重後，朗讀不需要雲端語音服務或 API 金鑰。第一次啟動若遇到連接埠衝突，可改用 `python start.py --port 8792`。從 GitHub 的 **Code → Download ZIP** 取得的是原始碼，還需要 Node.js。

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

將 `pagevox.example.json` 複製成專案根目錄的 `.pagevox.json`，填入自己電腦上的絕對路徑，重新啟動程式。設定檔只應指定自己信任的本機 Python 和模型。Windows 的 JSON 路徑可使用正斜線。

```json
{
  "python": "D:/TTS/venv/Scripts/python.exe",
  "model": "D:/TTS/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
  "base": "D:/TTS/Qwen3-TTS-12Hz-1.7B-Base",
  "device": "cuda:0"
}
```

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

需要 Python 3.11+、Node.js 22.12+ 與 npm。Windows 可使用 SAPI。其他系統需要先配置 Qwen，尚未做跨平台驗證。

```shell
git clone https://github.com/omjomjomj/pagevox.git
cd pagevox
python start.py
```

第一次執行時，啟動器會在 web 目錄執行 npm ci 與 npm run build。前端變更後請重新建置。以下為 Windows PowerShell 的檢查方式。

```powershell
python start.py --check
npm --prefix web ci
npm --prefix web run build
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

測試使用動態產生的小型電子書。格式測試使用固定 PCM，Windows 上另有實際桌面語音合成檢查。FFprobe 可用時另核對 M4B 標記。Qwen 整合需要另外備妥模型實測。

技術參考見 [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS)、[Microsoft SAPI Speak](https://learn.microsoft.com/en-us/previous-versions/windows/desktop/ms723609%28v%3Dvs.85%29) 與 [FFmpeg 檔案格式與章節中繼資料](https://ffmpeg.org/ffmpeg-formats.html#Metadata-1)。
