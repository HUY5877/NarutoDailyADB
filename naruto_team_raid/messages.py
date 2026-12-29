"""扫码服务支持的副本、难度及玩家提示。"""
from typing import Literal


TeamRaidMode = Literal['shinobi_war', 'tailed_beasts', 'ten_tails', 'limbo']
RAID_NAMES = {
    'shinobi_war': '忍界大战',
    'tailed_beasts': '尾兽战场',
    'ten_tails': '十尾人柱力',
    'limbo': '轮墓边狱',
}
SHURA_MODES = ('shinobi_war', 'tailed_beasts')
EXISTING_RAID_MESSAGE = '您有正在进行的团本，脚本无法自动完成本次任务。请等待团本结束后再申请。'
RAID_CARD_COMPLETED_MESSAGE = '今日「消耗团本挑战券」已完成，本次任务已结束。'

MESSAGES = {
    'running_daily': '登录成功，开始执行团队副本「{name}」',
    'completed': '团队副本「{name}」任务已结束，请查看任务记录。',
    'daily_failed': '团队副本「{name}」执行失败，请查看任务记录。',
    'raid_level_missing': '多次核对团本列表后仍未找到「{name}」的挑战选项，请检查角色等级和副本解锁情况。',
    'daily_timeout': '团队副本「{name}」已达到执行时限，任务已停止。',
    'login_finish_timeout': '团队副本登录收尾超时，任务已停止。',
}
