# 💬 Vault Chat Memo（スマホ専用チャット風メモ＆Obsidianビューア）

スマホから **LINE やチャットに送る感覚** で音声入力・テキストメモ・URL・写真を投稿し、GitHub 経由で **PC の Obsidian Vault（元データ）へ安全に蓄積・閲覧** するための専用 Web アプリです。

---

## 🔄 全体構成（同期トラブルを防ぐ仕組み）

スマホ版 Obsidian と PC のクラウドドライブ（OneDrive 等）にある Vault を直接双方向同期すると、競合ファイル（コンフリクト）が発生しやすくなります。そこで本システムは役割を明確に分離しています。

```
[スマホ: 本Webアプリ] ──(1) メモ & 写真送信──▶ [GitHub: Vault同期リポジトリ]
       ▲                                       (Issue + mobile-uploads ブランチ)
       │                                                       │
       │                                           (2) PCで「スマホメモ取り込んで」
       │                                                       ▼
       └───(4) 最新ノート・画像を閲覧 ◀──(3) 自動バックアップ── [PC: Obsidian Vault (正本)]
```

1. **スマホ（外出先）**: 本アプリから音声入力・テキスト・写真を送ると、テキストは `mobile-memo` ラベル付き Issue、写真は `mobile-uploads` ブランチへ安全に保存されます（PCが電源オフでも送信可能）。
   - `🟡 PC取込待ち` のメモは「🗑️ 送信を取り消す」から2段階確認でキャンセルでき、誤送信した写真も自動削除されます（サイドバーの「🚫 取り消し済みメモも表示」から履歴確認や取り込み待ちへの復元も可能です）。
2. **PC（帰宅後・作業時）**: PC で AI エージェントに「**スマホメモ取り込んで**」と指示すると、未処理の Issue を清書・`[[ウィキリンク]]` 付与してメモ送信日のデイリーノート（`2_殴り書き/YYYY-MM-DD.md` の「適当メモ」「今日のToDo・予定」）へ反映し、添付写真も `01_画像・添付ファイル/` へ取り込みます。
3. **GitHub へ自動バックアップ**: PC の正本が Vault同期リポジトリの `vault/` 配下へ一方向ミラーされ、スマホの本アプリ「📚 ノート閲覧」タブからいつでも最新ノートと埋め込み画像を検索・閲覧できます。

---

## 💻 ローカル PC での起動方法

専用ポート **`8503`** で起動します。

```powershell
cd <プロジェクトフォルダ>
uv sync
.\start_local.ps1
```

- 起動URL: `http://localhost:8503`
- ローカル起動時は `.streamlit/secrets.toml` に `GITHUB_REPO` を設定しておけば、`LOCAL_DEV_MODE=1` により PC にログイン済みの GitHub CLI (`gh auth token`) を使って即座に動作確認できます。

### 単体テストの実行
```powershell
uv run pytest -v
```

---

## 📱 スマホから使うための公開手順（Streamlit Community Cloud）

Obsidian のデータが入っている Vault同期リポジトリを Private（非公開）のまま保ちつつ、スマホ専用URLを発行できます。

### ステップ 1：GitHub で自分専用トークン（Fine-grained PAT）を発行する
1. GitHub の [Settings → Developer settings → Personal access tokens → Fine-grained tokens](https://github.com/settings/tokens?type=beta) を開きます。
2. **Generate new token** を押し、以下を設定します：
   - **Token name**: `vault-chat-memo`
   - **Repository access**: `Only select repositories` → **`<your-username>/<your-vault-repo>`** を選択
   - **Permissions（Repository permissions）**:
     - `Contents`: **Read and write**（ノート閲覧＆写真アップロード用）
     - `Issues`: **Read and write**（メモ送信・履歴表示用）
     - `Metadata`: **Read-only**（自動選択）
3. 生成された `github_pat_...` トークンをコピーします。

### ステップ 2：Streamlit Community Cloud でデプロイする
1. [share.streamlit.io](https://share.streamlit.io/) に GitHub アカウントでログインし、**Create app** をクリックします。
2. 以下を選択・入力します：
   - **Repository**: `<your-username>/<your-app-repo>`
   - **Branch**: `main`
   - **Main file path**: `app.py`
3. **Advanced settings → Secrets** に以下を貼り付けて保存し、**Deploy!** を押します（`.streamlit/secrets.toml.example` も参照）：

```toml
GITHUB_TOKEN = "github_pat_ここにコピーしたトークンを貼り付け"
GITHUB_REPO = "<your-username>/<your-vault-repo>"
APP_PASSWORD = "自分だけのPINまたはパスワード"
```

### ステップ 3：スマホのホーム画面に追加する
1. 発行された URL（`https://xxxx.streamlit.app`）をスマホの Safari / Chrome で開きます。
2. 共有メニューから **「ホーム画面に追加」** を選ぶと、アプリアイコンから1タップで開けるようになります。

---

## 🛡️ スマホの Obsidian 同期トラブル対策まとめ

- **PC のローカルフォルダを唯一の「正本（元データ）」** に保ちます。
- スマホ版 Obsidian で双方向同期プラグインを同時に動かすとクラウドドライブと衝突して重複ファイルが発生しやすいため、スマホからの新規メモ・写真送信は本アプリに一本化し、閲覧も本アプリの「📚 ノート閲覧」を使うことで競合ゼロで運用できます。
