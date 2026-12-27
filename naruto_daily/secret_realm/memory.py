"""出战前及战斗取图前，分别检查 Windows 和安卓的内存余量。"""
import ctypes
import logging
import sys

from naruto_daily.common.visual import NonRetryableVisualError, clear_frame_cache


LOGGER = logging.getLogger('naruto_daily')


class _PerformanceInfo(ctypes.Structure):
    # psapi.h 的 PERFORMANCE_INFORMATION，页数和页大小跟随进程位数。
    _fields_ = [('cb', ctypes.c_uint32)] + [(name, ctypes.c_size_t) for name in (
        'CommitTotal', 'CommitLimit', 'CommitPeak', 'PhysicalTotal', 'PhysicalAvailable',
        'SystemCache', 'KernelTotal', 'KernelPaged', 'KernelNonpaged', 'PageSize',
    )] + [('counts', ctypes.c_uint32 * 3)]


def _windows_memory_mib() -> tuple[int, int] | None:
    if sys.platform != 'win32':
        return None
    info = _PerformanceInfo()
    info.cb = ctypes.sizeof(info)
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(info), info.cb):
        return None
    physical = info.PhysicalAvailable * info.PageSize
    commit = (info.CommitLimit - info.CommitTotal) * info.PageSize
    return physical // (1024 ** 2), commit // (1024 ** 2)


def wait_for_windows_memory(sleep, *, fighting=False) -> bool:
    """若等过内存恢复，返回 True，提醒调用方重新核对画面。"""
    # 即使还有空闲物理内存，系统提交量接近上限时也可能无法分配新位图。
    min_ram, min_commit = (256, 512) if fighting else (512, 1536)
    sample = _windows_memory_mib()
    if sample is None or (sample[0] >= min_ram and sample[1] >= min_commit):
        return False
    clear_frame_cache()
    LOGGER.warning('Windows 物理可用 %d MiB，提交余量 %d MiB，已清理截图缓存，暂停输入复查', *sample)
    sleep(1 if fighting else 2)
    again = _windows_memory_mib()
    if again and again[0] >= min_ram and again[1] >= min_commit:
        return True
    detail = '物理可用 %d MiB，提交余量 %d MiB' % again if again else '复查未能确认恢复'
    action = '已停止战斗输入，未退出游戏' if fighting else '未点击出战'
    raise NonRetryableVisualError(f'Windows 内存不足，{detail}，{action}。请释放电脑内存后重试')


def check_memory(client, sleep, *, fighting=False):
    wait_for_windows_memory(sleep, fighting=fighting)
    read = getattr(client, 'android_memory_mib', None)
    if read is None:
        return
    sample = read()
    if sample is None:
        if not fighting:
            LOGGER.warning('未读取到安卓可用内存，本次出战无法预判内存余量')
        return
    total, available = sample
    if not fighting:
        if available < 512:
            LOGGER.warning('秘境出战前安卓可用内存仅 %d MiB，总计 %d MiB，继续出战流程', available, total)
        else:
            LOGGER.info('秘境出战前安卓可用内存 %d MiB，总计 %d MiB', available, total)
        return

    # 局内只在余量已很低时停手，避免正常波动打断战斗。
    minimum = 192
    if available >= minimum:
        return
    LOGGER.warning('安卓可用内存仅 %d MiB，暂停输入，等待回收后复查', available)
    sleep(1)
    again = read()
    if again is not None and again[1] >= minimum:
        return
    detail = f'复查剩余 {again[1]} MiB' if again is not None else '复查未能确认恢复'
    raise NonRetryableVisualError(f'安卓内存不足，{detail}，已停止战斗输入，未退出游戏。请释放设备内存或调高模拟器内存后再试')
