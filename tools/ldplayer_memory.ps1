<#
.SYNOPSIS
查看 Windows 和每个雷电 9 虚拟机进程的内存快照。仅读取 list2、本机设置和进程计数器。
#>
param(
    [Parameter(Mandatory)][string]$ConsolePath,
    [switch]$Json
)

$ErrorActionPreference = 'Stop'
$console = Get-Item -LiteralPath $ConsolePath
if ($console.Name -ne 'ldconsole.exe') { throw '请指定雷电安装目录下的 ldconsole.exe' }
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
        $privateMiB = [long][math]::Round($vm.PrivateMemorySize64 / 1MB)
        $residentMiB = [long][math]::Round($vm.WorkingSet64 / 1MB)
        $state = if ($fields[-6] -eq '1') { '运行中' } else { '切换中' }
    } elseif ($vmId -gt 0 -or $fields[-6] -ne '0' -or [int]$fields[-5] -gt 0) {
        $state = '待确认'
    }
    [PSCustomObject]@{
        '实例' = $index
        '状态' = $state
        '安卓配置MiB' = $android
        '虚拟机PID' = $confirmedId
        '私有提交MiB' = $privateMiB
        '驻留物理MiB' = $residentMiB
    }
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
if ($Json) {
    [PSCustomObject]@{ Windows = $hostMemory; LDPlayer = @($instances) } | ConvertTo-Json -Depth 3
} else {
    $hostMemory | Format-Table -AutoSize
    $instances | Format-Table -AutoSize
}
