param([int]$Port)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$icon = New-Object System.Windows.Forms.NotifyIcon
$icon.Icon = [System.Drawing.SystemIcons]::Information
$icon.Text = '知办 · 待办提醒'
$menu = New-Object System.Windows.Forms.ContextMenuStrip
$open = $menu.Items.Add('打开知办')
$stop = $menu.Items.Add('停止托盘提醒')
$icon.ContextMenuStrip = $menu
$script:taskId = 0
function Open-ZhibanTask {
    Start-Process "http://127.0.0.1:$Port/#task-$script:taskId"
}
$icon.add_BalloonTipClicked({ Open-ZhibanTask })
$icon.add_DoubleClick({ Open-ZhibanTask })
$open.add_Click({ Open-ZhibanTask })
$stop.add_Click({ [System.Windows.Forms.Application]::ExitThread() })
$reader = New-Object System.IO.StreamReader([Console]::OpenStandardInput())
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 250
$script:pending = $reader.ReadLineAsync()
$timer.add_Tick({
    if (!$script:pending.IsCompleted) { return }
    $line = $script:pending.Result
    if (!$line) { [System.Windows.Forms.Application]::ExitThread(); return }
    $script:pending = $reader.ReadLineAsync()
    if ($line -eq 'ping') { [Console]::WriteLine('ok'); return }
    try {
        $eventData = ConvertFrom-Json -InputObject $line
        $script:taskId = [int64]$eventData.task
        $icon.ShowBalloonTip(10000,'知办 · 待办提醒',("截止 " + $eventData.date + "（北京时间），点击查看"),[System.Windows.Forms.ToolTipIcon]::Info)
        [Console]::WriteLine('ok')
    } catch { [Console]::WriteLine('failed') }
})
try {
    $icon.Visible = $true
    $timer.Start()
    [Console]::WriteLine('ready')
    [System.Windows.Forms.Application]::Run()
} finally {
    $timer.Dispose()
    $icon.Visible = $false
    $icon.Dispose()
    $menu.Dispose()
    $reader.Dispose()
}
