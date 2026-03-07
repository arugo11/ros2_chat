# ros2_chat

ROS 2 Jazzy から [Chat SDK](https://chat-sdk.dev/) を使ってチャットサービスと送受信するための bridge package です。  
現在は Discord での送受信を実装済みで、ROS 側の interface は Slack / Teams を追加しやすい形にそろえています。

この repository には次の 2 package が入っています。

- `ros2_chat_interfaces`
  - ROS message / service 定義
- `ros2_chat`
  - lifecycle node
  - launch / config
  - Discord sidecar
  - test

## できること

- ROS2 から Discord の channel / thread にメッセージを送る
- Discord で bot を mention したメッセージを ROS2 topic で受ける
- 受け取った `thread_id` に対して ROS2 から返信する
- bridge の状態を ROS2 topic で監視する

今回の実機確認では、以下の round-trip まで通っています。

1. ROS2 -> Discord 送信
2. Discord -> ROS2 受信
3. 受信した `thread_id` へ ROS2 -> Discord 返信

## 全体構成

- ROS2 側
  - `chat_bridge` lifecycle node
  - `~/send_message` service
  - `~/incoming` topic
  - `~/status` topic
- Node.js 側
  - `sidecar/` の TypeScript サーバー
  - Chat SDK + Discord adapter
  - ROS node とはローカル HTTP / SSE で接続

## ROS API

### Service

- `/chat_bridge/send_message`
  - 型: `ros2_chat_interfaces/srv/SendMessage`

### Topic

- `/chat_bridge/incoming`
  - 型: `ros2_chat_interfaces/msg/ChatMessage`
  - Discord から受けたメッセージを publish
- `/chat_bridge/status`
  - 型: `ros2_chat_interfaces/msg/ChatBridgeStatus`
  - bridge の状態を publish

QoS は以下です。

- `/chat_bridge/incoming`
  - reliable + volatile
- `/chat_bridge/status`
  - reliable + transient local

## 前提環境

- ROS 2 Jazzy
- Node.js 20 以上
- `pnpm`
- Discord application / bot
- Discord bot の認証情報を入れた `.env`

Redis は任意です。  
`REDIS_URL` が無い、または接続できない場合は memory backend に自動でフォールバックします。

## Discord 側の事前設定

### 1. Bot を作成する

Discord Developer Portal で application を作成し、bot を有効化してください。

### 2. Message Content Intent を有効化する

Discord で mention された本文を受け取るために、Bot settings で `Message Content Intent` を有効化してください。

### 3. インストール scope を設定する

`Installation` で server install に次を入れてください。

- `bot`
- `applications.commands`

### 4. Bot permissions を設定する

最低限、次の権限を bot に付けてください。

- `View Channels`
- `Send Messages`
- `Read Message History`
- `Create Public Threads`
- `Send Messages in Threads`

### 5. Bot を server に追加する

アプリ連携だけでなく、bot 本体が server に参加している必要があります。  
Discord の member list に `tech-robo-v0` のような bot が見えていれば OK です。

## `.env` の設定

repository root に `.env` を置いてください。

```env
DISCORD_APPLICATION_ID=...
DISCORD_BOT_TOKEN=...
DISCORD_PUBLIC_KEY=...
DISCORD_GUILD_ID=...
DISCORD_CHANNEL_ID=...
REDIS_URL=...
```

注意:

- `.env` は commit しないでください
- `DISCORD_CHANNEL_ID` は最初に送信確認したい channel の ID を入れておくと便利です

## セットアップ

### 1. sidecar の依存関係を入れる

```bash
cd /workspaces/ros2-workspace-template/src/ros2_chat
./scripts/bootstrap_sidecar.sh
```

この script は `sidecar/` の依存関係を install し、TypeScript を build します。

### 2. ROS package を build する

この repository には `ros2_chat_interfaces` が同梱されているので、`--base-paths` を使ってまとめて build します。

```bash
cd /workspaces/ros2-workspace-template/src/ros2_chat
source /opt/ros/jazzy/setup.bash
colcon build --base-paths ros2_chat_interfaces . --packages-select ros2_chat_interfaces ros2_chat --symlink-install
source install/setup.bash
```

## 起動方法

```bash
cd /workspaces/ros2-workspace-template/src/ros2_chat
source /opt/ros/jazzy/setup.bash
source install/setup.bash
ros2 launch ros2_chat discord_bridge.launch.py
```

通常は launch が sidecar も一緒に起動します。

## 使い方

### 1. bridge の状態を確認する

```bash
ros2 topic echo /chat_bridge/status --once
```

`READY` になっていれば、Discord Gateway と sidecar は起動しています。

### 2. ROS2 から Discord に送る

channel に送る例です。

```bash
ros2 service call /chat_bridge/send_message ros2_chat_interfaces/srv/SendMessage \
  "{target: {target_type: 1, adapter_name: 'discord', target_id: 'DISCORD_CHANNEL_ID'}, text: 'Hello from ROS2'}"
```

補足:

- `target_type: 1` は `CHANNEL`
- 最初の channel 送信では Discord の生の channel ID をそのまま使えます
- sidecar 側で `DISCORD_GUILD_ID` を使って内部形式に正規化します

### 3. Discord から ROS2 に送る

Discord の channel で bot を mention してください。

例:

```text
@tech-robo-v0 hello
```

受信確認:

```bash
ros2 topic echo /chat_bridge/incoming --once
```

受信すると、`thread_id` / `channel_id` / `user_name` / `text` などが取れます。

### 4. 受け取った thread に ROS2 から返信する

`/chat_bridge/incoming` で見えた `thread_id` に対して返信します。

```bash
ros2 service call /chat_bridge/send_message ros2_chat_interfaces/srv/SendMessage \
  "{target: {target_type: 0, adapter_name: 'discord', target_id: 'discord:...'}, text: 'ROS received your message'}"
```

補足:

- `target_type: 0` は `THREAD`
- `target_id` には受信した `thread_id` をそのまま入れます

## 動作確認済みのシナリオ

以下を実機で確認済みです。

1. `/chat_bridge/send_message` で Discord channel に送信
2. Discord で bot mention
3. `/chat_bridge/incoming` で受信
4. 受信した `thread_id` に対して `/chat_bridge/send_message` で返信

## ディレクトリ構成

```text
ros2_chat/
├── config/
├── launch/
├── ros2_chat/
├── ros2_chat_interfaces/
├── scripts/
├── sidecar/
└── test/
```

## テスト

### Python 側

```bash
cd /workspaces/ros2-workspace-template/src/ros2_chat
source /opt/ros/jazzy/setup.bash
source install/setup.bash
pytest -q test/test_sidecar_client.py test/test_chat_bridge_node.py
```

### sidecar 側

```bash
cd /workspaces/ros2-workspace-template/src/ros2_chat/sidecar
pnpm build
pnpm typecheck
pnpm test
```

## トラブルシュート

### `403 Missing Access`

bot が対象 channel にアクセスできていません。次を確認してください。

- bot が server に追加されている
- bot に `View Channels` と `Send Messages` がある
- channel 単位の権限上書きで拒否されていない

### `Used disallowed intents`

`Message Content Intent` が無効です。Discord Developer Portal の Bot settings で有効化してください。

### Redis の warning が出る

`REDIS_URL` が未設定、または不正です。  
Redis を使わないならそのままで構いません。memory backend で動作します。

## 今後の拡張

- Slack adapter 追加
- Teams adapter 追加
- slash command / interactive components 対応
- Redis を使った subscription 永続化の改善
