"""生成三份键集完全一致的三月七插件词表。"""

import json
from pathlib import Path

base = "plugins.m7a_adapter"
KEY_LABELS: dict[str, tuple[str, str, str]] = {}


def add(key: str, zh: str, en: str, ja: str) -> None:
    KEY_LABELS[f"{base}.{key}"] = (zh, en, ja)


add("name", "三月七小助手", "March7th Assistant", "三月七アシスタント")
add(
    "description",
    "安装更新三月七、绑定上游账号/流程并调度运行。",
    "Install and update March7th Assistant, bind upstream accounts or workflows, and run them on schedule.",
    "三月七をインストール・更新し、アカウントやフローを紐付けて実行します。",
)
# 托管页
# 分组标题放在 ``plugins.<id>.config.<Group>.label``：与字段键
# ``plugins.<id>.<scope>.config.<Group>.<Field>.label`` 不共享节点，
# 否则加载器展开成树时会把同一个节点同时当作叶子和父节点而报结构冲突。
add("config.Info.label", "基本信息", "Basics", "基本情報")
add("config.Action.label", "安装与更新", "Install and update", "インストールと更新")
add("config.Run.label", "运行设置", "Run settings", "実行設定")
add("config.Update.label", "更新设置", "Update settings", "更新設定")
add("script.config.Info.Name.label", "托管名称", "Managed name", "管理名")
add(
    "script.config.Info.Path.label",
    "三月七安装目录",
    "March7th install folder",
    "三月七のインストール先",
)
add(
    "script.config.Info.Path.tip",
    "选择包含 m7a.exe 与三月七启动器的目录。游戏由三月七自己启动，MAS 不校验游戏路径。",
    "Pick the folder containing m7a.exe and the launcher. March7th starts the game itself; MAS does not validate the game path.",
    "m7a.exe とランチャーを含むフォルダーを選びます。ゲームは三月七が起動し、MAS はゲームパスを検証しません。",
)
add(
    "script.config.Info.InstalledVersion.label",
    "已安装版本",
    "Installed version",
    "インストール済みバージョン",
)
add(
    "script.config.Action.Discover.label",
    "查找安装",
    "Find install",
    "インストールを探す",
)
add(
    "script.config.Action.Discover.tip",
    "读取三月七登记的安装位置并自动填入。",
    "Read the install locations registered by March7th and fill one in.",
    "三月七が登録したインストール先を読み取り、自動入力します。",
)
add("script.config.Action.CheckUpdate.label", "检查更新", "Check updates", "更新を確認")
add(
    "script.config.Action.CheckUpdate.tip",
    "只查询是否有新版本，不下载。",
    "Only checks for a newer version without downloading.",
    "新しいバージョンがあるかだけ確認します。",
)
add(
    "script.config.Action.Update.label", "更新三月七", "Update March7th", "三月七を更新"
)
add(
    "script.config.Action.Update.tip",
    "下载并安装更新；有三月七任务运行时会被拒绝。",
    "Downloads and installs the update; refused while March7th is running.",
    "ダウンロードして更新します。三月七の実行中は拒否されます。",
)
add(
    "script.config.Run.RunTimeLimit.label",
    "单次运行超时（分钟）",
    "Run timeout (minutes)",
    "1 回の実行タイムアウト（分）",
)
add(
    "script.config.Run.RunTimeLimit.tip",
    "单次任务超过该时长会被停止。",
    "A single run is stopped after this time.",
    "1 回の実行がこの時間を超えると停止します。",
)
add(
    "script.config.Run.RunTimesLimit.label",
    "失败重试次数",
    "Retry attempts",
    "再試行回数",
)
add(
    "script.config.Run.RunTimesLimit.tip",
    "含首次运行；只有任务失败、超时或上游忙时重试。",
    "Includes the first run; retries only on failure, timeout, or upstream busy.",
    "初回を含みます。失敗・タイムアウト・上流の実行中のみ再試行します。",
)
add(
    "script.config.Run.HardTimeLimit.label",
    "单账号总时限（分钟）",
    "Per-account total limit (minutes)",
    "アカウントごとの総時間（分）",
)
add(
    "script.config.Run.HardTimeLimit.tip",
    "包含全部重试；到时限后不再开始新的尝试。",
    "Covers all retries; no new attempt starts after this limit.",
    "すべての再試行を含みます。超過後は新しい試行を開始しません。",
)
add(
    "script.config.Update.AutoUpdateMode.label",
    "运行前自动更新",
    "Update before running",
    "実行前の自動更新",
)
add(
    "script.config.Update.AutoUpdateMode.tip",
    "任务开始前检查并安装三月七更新；关闭后只做手动更新。",
    "Checks and installs March7th updates before a task starts; off means manual updates only.",
    "タスク開始前に三月七の更新を確認・インストールします。オフなら手動更新のみです。",
)
add(
    "script.config.Update.AutoUpdateMode.options.Off",
    "关闭",
    "Off",
    "オフ",
)
add(
    "script.config.Update.AutoUpdateMode.options.BeforeRun",
    "运行前",
    "Before run",
    "実行前",
)
add("script.config.Update.Source.label", "下载源", "Download source", "ダウンロード元")
add(
    "script.config.Update.Source.tip",
    "版本检查恒走 Mirror 酱免 CDK 接口；这里只决定安装包从哪下载，不会自动换源。",
    "Version checks always use MirrorChyan's CDK-free endpoint; this only decides where the package is downloaded from, never silently switched.",
    "バージョン確認は常に Mirror 酱の CDK 不要 API を使います。ここはパッケージの取得元だけを決め、自動で切り替えません。",
)
add("script.config.Update.Source.options.GitHub", "GitHub", "GitHub", "GitHub")
add(
    "script.config.Update.Source.options.MirrorChyan",
    "Mirror 酱",
    "MirrorChyan",
    "Mirror 酱",
)
add("script.config.Update.Channel.label", "更新渠道", "Update channel", "更新チャネル")
add("script.config.Update.Channel.options.stable", "正式版", "Stable", "安定版")
add("script.config.Update.Channel.options.beta", "公测版", "Beta", "ベータ")
add(
    "script.config.Update.MirrorChyanCDK.label",
    "Mirror 酱 CDK",
    "MirrorChyan CDK",
    "Mirror 酱 CDK",
)
add(
    "script.config.Update.MirrorChyanCDK.tip",
    "选择 Mirror 酱作为下载源时必填。",
    "Required when MirrorChyan is the download source.",
    "Mirror 酱を取得元にする場合に必須です。",
)
add("script.config.Update.LastResult.label", "最近结果", "Last result", "最新の結果")
# 账号页
# 账号页的 Info 与托管页同名：共用一条 config.Info.label，不重复定义。
add("config.Data.label", "运行记录", "Run history", "実行履歴")
add("config.Target.label", "任务与流程", "Task and workflow", "タスクとフロー")
add("config.Manage.label", "托管", "Hosting", "ホスト")
add("config.Notify.label", "通知", "Notifications", "通知")
add("user.config.Info.Name.label", "账号名称", "Account name", "アカウント名")
add("user.config.Info.Status.label", "启用", "Enabled", "有効")
add("user.config.Info.RemainedDay.label", "剩余天数", "Days left", "残り日数")
add("user.config.Info.Notes.label", "备注", "Notes", "メモ")
add("user.config.Info.TargetKind.label", "运行方式", "Run type", "実行種別")
add(
    "user.config.Info.TargetKind.options.Task",
    "运行内置任务",
    "Built-in task",
    "内蔵タスク",
)
add("user.config.Info.TargetKind.options.Workflow", "运行流程", "Workflow", "フロー")
add("user.config.Info.Task.label", "上游任务", "Upstream task", "上流タスク")
add(
    "user.config.Info.Task.tip",
    "从三月七的任务列表选择；main 为完整运行，routine 为日常。",
    "Pick a March7th task; main is a full run and routine is the daily routine.",
    "三月七のタスク一覧から選びます。main は完全実行、routine はデイリーです。",
)
add("user.config.Info.Workflow.label", "上游流程", "Upstream workflow", "上流フロー")
add(
    "user.config.Info.Workflow.tip",
    "从三月七「流程编排」中选择；流程不能按账号轮流运行。",
    "Pick one created in March7th's workflow editor; workflows cannot rotate accounts.",
    "三月七の「フロー編成」で作成したものを選びます。フローはアカウントローテーションできません。",
)
add("user.config.Info.Account.label", "上游账号", "Upstream account", "上流アカウント")
add(
    "user.config.Info.Account.tip",
    "留空使用当前登录账号；all 让三月七按轮流设置依次运行。MAS 不保存账密、不切号。",
    "Leave empty for the signed-in account; all lets March7th rotate. MAS stores no credentials and never switches accounts.",
    "空欄ならログイン中のアカウント、all は三月七のローテーションに従います。MAS は認証情報を保存せず、切り替えません。",
)
add(
    "user.config.Info.InstallPath.label",
    "所属托管的安装目录",
    "Parent installation folder",
    "所属ホストのインストール先",
)
add(
    "user.config.Info.InstallPath.tip",
    "只读：自动跟随所属托管的安装目录，供任务、流程与账号下拉使用。",
    "Read-only: inherited from the parent script's installation folder and used by the task, workflow, and account dropdowns.",
    "読み取り専用：所属ホストのインストール先を自動で反映し、タスク・フロー・アカウントの選択に使います。",
)
add(
    "user.config.Manage.ConfigureClient.label",
    "配置三月七",
    "Configure March7th",
    "三月七を設定",
)
add(
    "user.config.Manage.ConfigureClient.tip",
    "打开三月七图形界面，完成账号、流程与游戏路径配置。",
    "Opens the March7th GUI to configure accounts, workflows, and the game path.",
    "三月七の GUI を開き、アカウント・フロー・ゲームパスを設定します。",
)
add(
    "user.config.Data.LastRunId.label",
    "最近运行编号",
    "Last run id",
    "最新の実行 ID",
)
add("user.config.Data.LastStatus.label", "最近结果", "Last status", "最新の状態")
add("user.config.Data.LastError.label", "最近失败原因", "Last error", "最新のエラー")
add(
    "user.config.Data.LastFinishedAt.label",
    "最近结束时间",
    "Last finished",
    "最新の終了時刻",
)
add(
    "user.config.Notify.Enabled.label",
    "启用通知",
    "Enable notifications",
    "通知を有効化",
)
add(
    "user.config.Notify.IfSendStatistic.label",
    "发送统计",
    "Send statistics",
    "統計を送信",
)
add(
    "user.config.Notify.IfSendMail.label",
    "邮件通知",
    "Email notification",
    "メール通知",
)
add("user.config.Notify.ToAddress.label", "邮件地址", "Email address", "メールアドレス")
add("user.config.Notify.IfServerChan.label", "Server 酱", "ServerChan", "Server 酱")
add(
    "user.config.Notify.ServerChanKey.label",
    "Server 酱密钥",
    "ServerChan key",
    "Server 酱キー",
)
# 插件前端页面文案（panel.* 由宿主按 plugins.<id>.panel.<key> 解析）
add("panel.pickFolder", "选择目录", "Choose folder", "フォルダーを選択")
add(
    "panel.editHostingSettings",
    "编辑托管设置",
    "Edit managed script settings",
    "ホスト設定を編集",
)
add("panel.saveFailed", "保存失败", "Save failed", "保存に失敗しました")
add("panel.actionFailed", "执行失败", "Action failed", "実行に失敗しました")


def render(index: int) -> str:
    """按语言列渲染整份词表。测试直接比对这里的输出，防止生成器与词表脱节。"""

    payload = {key: values[index] for key, values in KEY_LABELS.items()}
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def main() -> None:
    for filename, index in (("zh-CN", 0), ("en-US", 1), ("ja-JP", 2)):
        path = Path(f"src/m7a_adapter/i18n/{filename}.json")
        path.write_text(render(index), encoding="utf-8")
    print("keys:", len(KEY_LABELS))


if __name__ == "__main__":
    main()
