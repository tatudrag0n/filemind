# FileMind をタスクスケジューラに登録する (Windows)
#   .\register-task.ps1                     # 10分ごとに1回走査
#   .\register-task.ps1 -IntervalMinutes 5
#   .\register-task.ps1 -Remove             # 登録解除
param(
    [int]$IntervalMinutes = 10,
    [string]$TaskName = "FileMindWatch",
    [string]$Model = "",
    [switch]$Remove
)

$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$python = (Get-Command python).Source

if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    "削除しました: $TaskName"
    return
}

$modelArg = if ($Model) { "--model $Model " } else { "" }
$args = "-m filemind watch --once --ai auto $modelArg".Trim()
$action = New-ScheduledTaskAction -Execute $python -Argument $args -WorkingDirectory $project
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes) `
    -RepetitionDuration ([TimeSpan]::MaxValue)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopOnIdleEnd `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "FileMind: ローカルAIでダウンロードフォルダを整理" -Force | Out-Null

"登録しました: $TaskName ($IntervalMinutes 分ごと)"
"実行: $python $args  (作業ディレクトリ: $project)"
