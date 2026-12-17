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
