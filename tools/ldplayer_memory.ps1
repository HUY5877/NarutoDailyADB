<#
.SYNOPSIS
查看 Windows 和每个雷电 9 虚拟机进程的内存快照。仅读取 list2、本机设置和进程计数器。
.PARAMETER WindowState
额外显示雷电主窗口的隐藏和最小化状态，不操作窗口。
.PARAMETER CompareSeconds
先读一次，等待指定秒数后再读一次。只比较两次都能确认身份、期间未重启的虚拟机。
#>
param(
    [Parameter(Mandatory)][string]$ConsolePath,
    [switch]$Json,
    [switch]$WindowState,
    [ValidateRange(0, 3600)][int]$CompareSeconds = 0
)

$ErrorActionPreference = 'Stop'
$console = Get-Item -LiteralPath $ConsolePath
if ($console.Name -ne 'ldconsole.exe') { throw '请指定雷电安装目录下的 ldconsole.exe' }

if ($WindowState -and -not ('NarutoDaily.LDPlayerWindow' -as [type])) {
    Add-Type -Namespace NarutoDaily -Name LDPlayerWindow -MemberDefinition @'
[DllImport("user32.dll")]
public static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint processId);
[DllImport("user32.dll")]
public static extern bool IsWindowVisible(IntPtr hwnd);
[DllImport("user32.dll")]
public static extern bool IsIconic(IntPtr hwnd);
'@
}

function Get-LDPlayerWindowState([string[]]$Fields) {
    # 用 list2 的顶层窗口和播放器 PID 核对。隐藏后，Get-Process 可能把辅助窗口列为主窗口。
    $idValue = $Fields[-8] -as [long]
    $playerId = $Fields[-5] -as [int]
    if ($idValue -le 0 -or $playerId -le 0) { return '待确认' }
    $handle = [IntPtr]$idValue
    $visible = [NarutoDaily.LDPlayerWindow]::IsWindowVisible($handle)
    $minimized = [NarutoDaily.LDPlayerWindow]::IsIconic($handle)
    $owner = [uint32]0
    $thread = [NarutoDaily.LDPlayerWindow]::GetWindowThreadProcessId($handle, [ref]$owner)
    if (-not $thread -or $owner -ne $playerId) { return '待确认' }
    if (-not $visible -and $minimized) { return '隐藏且最小化' }
    if (-not $visible) { return '隐藏' }
    if ($minimized) { return '最小化' }
    return '未隐藏'
}

function Get-LDPlayerMemorySnapshot([hashtable]$started) {
    $listing = & $console.FullName list2
    if ($LASTEXITCODE -ne 0) { throw '雷电 list2 调用失败，请稍后重试' }

    $instances = foreach ($line in $listing) {
        if (-not $line.Trim()) { continue }
        # 实例名称可能包含逗号，从右边取状态和虚拟机 PID。前一个 PID 对应播放器窗口。
        $fields = $line.Split(',')
        if ($fields.Length -lt 10 -or $fields[0] -notmatch '^[0-9]+$') { throw '无法读取雷电 9 实例列表' }
        $index = [int]$fields[0]
        $vmId = [int]$fields[-4]
        $config = Join-Path $console.DirectoryName "vms\config\leidian$index.config"
        $android = $null
        if (Test-Path -LiteralPath $config) {
            try {
                $android = (Get-Content -LiteralPath $config -Raw -Encoding UTF8 | ConvertFrom-Json).'advancedSettings.memorySize'
            } catch { if (-not $Json) { Write-Warning "未能读取 $index 号的安卓内存配置" } }
        }
        $vm = if ($vmId -gt 0) { Get-Process -Id $vmId -ErrorAction SilentlyContinue }
        $confirmedId = $privateMiB = $residentMiB = $null
        $state = '未启动'
        if ($vm -and $vm.ProcessName -eq 'Ld9BoxHeadless') {
            $confirmedId = $vm.Id
            if ($CompareSeconds) { $started[$index] = $vm.StartTime }
            $privateMiB = [long][math]::Round($vm.PrivateMemorySize64 / 1MB)
            $residentMiB = [long][math]::Round($vm.WorkingSet64 / 1MB)
            $state = if ($fields[-6] -eq '1') { '运行中' } else { '切换中' }
        } elseif ($vmId -gt 0 -or $fields[-6] -ne '0' -or [int]$fields[-5] -gt 0) {
            $state = '待确认'
        }
        $row = [ordered]@{
            '实例' = $index
            '状态' = $state
            '安卓配置MiB' = $android
            '虚拟机PID' = $confirmedId
            '私有提交MiB' = $privateMiB
            '驻留物理MiB' = $residentMiB
        }
        if ($WindowState) {
            $row['主窗口'] = if ($confirmedId) { Get-LDPlayerWindowState $fields } else { $state }
        }
        [PSCustomObject]$row
    }
    $os = Get-CimInstance -ClassName Win32_OperatingSystem -Property TotalVisibleMemorySize
    $memory = Get-CimInstance -ClassName Win32_PerfFormattedData_PerfOS_Memory -Property AvailableMBytes,CommitLimit,CommittedBytes
    $hostMemory = [PSCustomObject]@{
        '物理总量MiB' = [long][math]::Round($os.TotalVisibleMemorySize / 1024)
        '物理可用MiB' = $memory.AvailableMBytes
        '已提交MiB' = [long][math]::Round($memory.CommittedBytes / 1MB)
        '提交上限MiB' = [long][math]::Round($memory.CommitLimit / 1MB)
        '提交余量MiB' = [long][math]::Round(($memory.CommitLimit - $memory.CommittedBytes) / 1MB)
    }
    [PSCustomObject]@{ Windows = $hostMemory; LDPlayer = @($instances) }
}

$firstStart = @{}
$lastStart = @{}
if ($CompareSeconds) {
    $first = Get-LDPlayerMemorySnapshot $firstStart
    Start-Sleep -Seconds $CompareSeconds
}
$last = Get-LDPlayerMemorySnapshot $lastStart
if ($CompareSeconds) {
    $hostChange = [PSCustomObject]@{
        '物理可用变化MiB' = [long]$last.Windows.物理可用MiB - $first.Windows.物理可用MiB
        '已提交变化MiB' = $last.Windows.已提交MiB - $first.Windows.已提交MiB
        '提交上限变化MiB' = $last.Windows.提交上限MiB - $first.Windows.提交上限MiB
        '提交余量变化MiB' = $last.Windows.提交余量MiB - $first.Windows.提交余量MiB
    }
    $vmChanges = foreach ($group in ($last.LDPlayer | Group-Object -Property 实例)) {
        if ($group.Count -ne 1) { continue }
        $current = $group.Group[0]
        $index = $current.实例
        # 实例号会复用，Windows 也可能重复分配 PID。
        if (-not $lastStart[$index] -or $lastStart[$index] -ne $firstStart[$index]) { continue }
        $prior = @($first.LDPlayer | Where-Object { $_.实例 -eq $index })
        if ($prior.Count -ne 1 -or $prior[0].虚拟机PID -ne $current.虚拟机PID) { continue }
        [PSCustomObject]@{
            '实例' = $index
            '虚拟机PID' = $current.虚拟机PID
            '私有提交变化MiB' = $current.私有提交MiB - $prior[0].私有提交MiB
            '驻留物理变化MiB' = $current.驻留物理MiB - $prior[0].驻留物理MiB
        }
    }
    $change = [PSCustomObject]@{ Windows = $hostChange; LDPlayer = @($vmChanges) }
    $last | Add-Member -NotePropertyName Change -NotePropertyValue $change
}
if ($Json) {
    $last | ConvertTo-Json -Depth 4
} else {
    $last.Windows | Format-Table -AutoSize
    $last.LDPlayer | Format-Table -AutoSize
    if ($CompareSeconds) {
        "两次读数的变化（间隔 $CompareSeconds 秒，仅列两次均确认的同一进程）"
        $change.Windows | Format-Table -AutoSize
        $change.LDPlayer | Format-Table -AutoSize
    }
}
