"""秘境出战和战斗期间检查安卓内部的可用内存。"""
import logging

from naruto_daily.common.visual import NonRetryableVisualError


LOGGER = logging.getLogger('naruto_daily')


def check_android_memory(client, sleep, *, fighting=False):
    read = getattr(client, 'android_memory_mib', None)
    if read is None:
        return
    sample = read()
    if sample is None:
        if not fighting:
            LOGGER.warning('未读取到安卓可用内存，本次出战无法预判内存余量')
        return
    total, available = sample
    # 进图还要加载角色和场景。局内只在余量已很低时停手，避免正常波动打断战斗。
    minimum = 192 if fighting else 512
    if available >= minimum:
        if not fighting:
            LOGGER.info('秘境出战前安卓可用内存 %d MiB，总计 %d MiB', available, total)
        return
    LOGGER.warning('安卓可用内存仅 %d MiB，暂停输入，等待回收后复查', available)
    sleep(1 if fighting else 2)
    again = read()
    if again is not None and again[1] >= minimum:
        return
    detail = f'复查剩余 {again[1]} MiB' if again is not None else '复查未能确认恢复'
    action = '已停止战斗输入，未退出游戏' if fighting else '未点击出战'
    raise NonRetryableVisualError(f'安卓内存不足，{detail}，{action}。请释放设备内存或调高模拟器内存后再试')
