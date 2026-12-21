"""用固定的 list2 输出验证内存工具。测试不访问真实实例或 Windows 进程。"""
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


TOOL = Path(__file__).parents[1] / 'tools' / 'ldplayer_memory.ps1'
SHELLS = [exe for name in ('powershell.exe', 'pwsh') if (exe := shutil.which(name))]
SAMPLE = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
function Get-Item {
    [pscustomobject]@{ Name='ldconsole.exe'; FullName='Read-TestList'; DirectoryName=$PWD.Path }
}
function Read-TestList {
    if ($args.Count -ne 1 -or $args[0] -ne 'list2') { throw 'unexpected command' }
    $global:LASTEXITCODE = 0
    '0,with,comma,0,0,1,121,201,1920,1080,240'
    '1,stopped,0,0,0,-1,-1,1920,1080,240'
    '2,stale,0,0,1,123,202,1920,1080,240'
    '3,starting,0,0,0,124,-1,1920,1080,240'
}
function Get-Process($Id) {
    if ($Id -notin 201,202) { throw 'unexpected pid' }
    $name = if ($Id -eq 201) { 'Ld9BoxHeadless' } else { 'unrelated' }
    [pscustomobject]@{ ProcessName=$name; Id=$Id; PrivateMemorySize64=6GB; WorkingSet64=3GB }
}
function Get-CimInstance {
    [pscustomobject]@{ TotalVisibleMemorySize=64MB; AvailableMBytes=11015; CommitLimit=80GB; CommittedBytes=(80GB - 469MB) }
}
& $env:MEMORY_TOOL -ConsolePath 'ldconsole.exe' -Json
"""


@pytest.mark.parametrize('shell', SHELLS)
def test_memory_snapshot_distinguishes_commit_ram_and_android(tmp_path, shell):
    config = tmp_path / 'vms' / 'config'
    config.mkdir(parents=True)
    (config / 'leidian0.config').write_text('{"advancedSettings.memorySize":4096,"other":"private"}')
    (config / 'leidian2.config').write_text('{"incomplete":')
    data = subprocess.check_output(
        [shell, '-NoProfile', '-NonInteractive', '-Command', SAMPLE],
        cwd=tmp_path, env=dict(os.environ, MEMORY_TOOL=str(TOOL)), timeout=15,
    )
    assert b'private' not in data
    result = json.loads(data)
    assert set(result) == {'Windows', 'LDPlayer'}
    host = result['Windows']
    assert host['物理总量MiB'] == 65536 and host['物理可用MiB'] == 11015
    assert host['提交余量MiB'] == 469
    live, off, stale, starting = result['LDPlayer']
    assert live == {'实例': 0, '状态': '运行中', '安卓配置MiB': 4096, '虚拟机PID': 201,
                    '私有提交MiB': 6144, '驻留物理MiB': 3072}
    assert off['状态'] == '未启动'
    assert stale['状态'] == starting['状态'] == '待确认'
    for row in (off, stale, starting):
        assert row['虚拟机PID'] is row['私有提交MiB'] is row['驻留物理MiB'] is None

# 同一实例换了 PID、同一 PID 被复用、无法读取启动时间、漏报或重复的行都不能计算差值。
COMPARE = r"""
$global:sampleNumber = 0
function Start-Sleep($Seconds) {
    if ($Seconds -ne 30 -or $global:sampleNumber -ne 1) { throw 'unexpected wait' }
}
function Read-TestList {
    if ($args.Count -ne 1 -or $args[0] -ne 'list2') { throw 'unexpected command' }
    $global:LASTEXITCODE = 0
    $global:sampleNumber++
    if ($global:sampleNumber -eq 1) {
        '1,first,0,0,1,120,202,1920,1080,240'
        '4,closed,0,0,1,124,206,1920,1080,240'
        '6,duplicate,0,0,1,126,208,1920,1080,240'
    } elseif ($global:sampleNumber -eq 2) {
        '1,second,0,0,1,120,203,1920,1080,240'
        '5,new,0,0,1,125,207,1920,1080,240'
        '7,duplicate,0,0,1,127,209,1920,1080,240'
    } else { throw 'read twice only' }
    '0,with,comma,0,0,1,121,201,1920,1080,240'
    '2,reused,0,0,1,122,204,1920,1080,240'
    '3,unknown,0,0,1,123,205,1920,1080,240'
    '6,six,0,0,1,126,208,1920,1080,240'
    '7,seven,0,0,1,127,209,1920,1080,240'
}
function Get-Process($Id) {
    $birth = if ($Id -eq 204) { [datetime]::new(2026,12,20,0,0,$global:sampleNumber) }
             elseif ($Id -ne 205) { [datetime]::new(2026,12,20) }
    [pscustomobject]@{
        ProcessName = 'Ld9BoxHeadless'
        Id = $Id
        StartTime = $birth
        PrivateMemorySize64 = 6GB + 200MB * $global:sampleNumber
        WorkingSet64 = 3GB - 50MB * $global:sampleNumber
    }
}
function Get-CimInstance {
    [pscustomobject]@{
        TotalVisibleMemorySize = 64MB
        AvailableMBytes = [uint64](10000 - 7 * $global:sampleNumber)
        CommitLimit = 80GB + 256MB * $global:sampleNumber
        CommittedBytes = 79GB + 512MB * $global:sampleNumber
    }
}
& $env:MEMORY_TOOL -ConsolePath 'ldconsole.exe' -Json -CompareSeconds 30
"""


@pytest.mark.parametrize('shell', SHELLS)
def test_memory_comparison_matches_instance_pid_and_start_time(tmp_path, shell):
    prelude = SAMPLE.split('function Read-TestList')[0]
    data = subprocess.check_output(
        [shell, '-NoProfile', '-NonInteractive', '-Command', prelude + COMPARE],
        cwd=tmp_path, env=dict(os.environ, MEMORY_TOOL=str(TOOL)), timeout=15,
    )
    result = json.loads(data)
    assert result['Windows']['提交余量MiB'] == 512
    assert [r['实例'] for r in result['LDPlayer']] == [1, 5, 7, 0, 2, 3, 6, 7]
    assert result['Change']['Windows'] == {
        '物理可用变化MiB': -7, '已提交变化MiB': 512, '提交上限变化MiB': 256, '提交余量变化MiB': -256,
    }
    assert result['Change']['LDPlayer'] == [
        {'实例': 0, '虚拟机PID': 201, '私有提交变化MiB': 200, '驻留物理变化MiB': -50},
    ]


# 用内存中的假窗口核对 list2 的顶层句柄、播放器 PID 和四种窗口状态。
WINDOWS = r"""
Add-Type -Namespace NarutoDaily -Name LDPlayerWindow -MemberDefinition @'
public static uint GetWindowThreadProcessId(IntPtr hwnd, out uint processId) {
    int i = hwnd.ToInt32();
    processId = (uint)(i == 15 ? 777 : 121);
    return i == 16 ? 0u : 1u;
}
public static bool IsWindowVisible(IntPtr hwnd) { return hwnd.ToInt32() < 13; }
public static bool IsIconic(IntPtr hwnd) { return hwnd.ToInt32() % 2 == 0; }
'@
function Read-TestList {
    if ($args.Count -ne 1 -or $args[0] -ne 'list2') { throw 'unexpected command' }
    $global:LASTEXITCODE = 0
    foreach ($i in 11..16) { "$i,with,comma,$i,900,1,121,201,1920,1080,240" }
    '1,closed,0,0,0,-1,-1,1920,1080,240'
    '2,wrong,11,900,1,121,202,1920,1080,240'
    '3,missing,0,900,1,121,201,1920,1080,240'
    '4,bad,broken,900,1,121,201,1920,1080,240'
}
& $env:MEMORY_TOOL -ConsolePath 'ldconsole.exe' -WindowState -Json
"""


@pytest.mark.parametrize('shell', SHELLS)
def test_window_state_uses_player_pid_and_top_window(tmp_path, shell):
    script = SAMPLE.split('& $env:MEMORY_TOOL')[0] + WINDOWS
    data = subprocess.check_output(
        [shell, '-NoProfile', '-NonInteractive', '-Command', script],
        cwd=tmp_path, env=dict(os.environ, MEMORY_TOOL=str(TOOL)), timeout=15,
    )
    rows = json.loads(data)['LDPlayer']
    assert [row['主窗口'] for row in rows] == [
        '未隐藏', '最小化', '隐藏', '隐藏且最小化', '待确认', '待确认', '未启动', '待确认', '待确认', '待确认',
    ]
    assert all(row['状态'] == '运行中' and row['虚拟机PID'] == 201 for row in rows[:6])
