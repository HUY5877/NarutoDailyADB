"""所有团本统一从每日奖励卡进入。"""
import logging
from subprocess import TimeoutExpired

from naruto_daily.common.adb_client import AdbError
from naruto_daily.common.execution import PhaseDeadlineExceeded, execution_phase_scope
from naruto_daily.common.navigation import navigate_to_card, required_template_tap
from naruto_daily.common.reward_cards import reward_card_swipe_starts
from naruto_daily.common.visual import NonRetryableVisualError, VisualError, bundled_template
from .capture import retry_raid_capture


LOGGER = logging.getLogger('naruto_daily')
REWARD_BUTTON = dict(name='奖励入口', main_menu='rewards', timeout_seconds=10, post_click_wait_seconds=2)
RAID_CARD = dict(
    name='消耗团本挑战券', template=bundled_template('team_raid_label.png'),
    left=300, top=450, right=1920, bottom=530, threshold=.88,
    button_template=bundled_template('go_now_button.png'), button_threshold=.85,
    completed_template=bundled_template('completed_stamp.png'), completed_threshold=.90,
    button_left_offset=-150, button_right_offset=150, button_top_offset=90, button_bottom_offset=280,
)


def open_raid_card(raid):
    """正式挑战沿用原截止时间。只在同一张卡下确认已完成或立刻前往。"""
    if raid.formal:
        return _select_card(raid)
    try:
        with execution_phase_scope(120, clock=raid.clock, sleep=raid.sleep):
            return _select_card(raid)
    except PhaseDeadlineExceeded as exc:
        raise VisualError('未能确认「消耗团本挑战券」的任务状态，停止进入团本') from exc


def _select_card(raid):
    opened = False
    while True:
        try:
            if not opened:
                required_template_tap(raid.client, REWARD_BUTTON)
            return not navigate_to_card(raid.client, RAID_CARD).completed
        except (AdbError, TimeoutExpired, VisualError) as exc:
            if not raid.formal or isinstance(exc, NonRetryableVisualError):
                raise
            # 奖励页已打开时，不能重新点主页入口或在卡片上空等选关页。
            raid.pause(1)
            if not retry_raid_capture(lambda: reward_card_swipe_starts(raid.client.screenshot())):
                raise
            opened = True
            LOGGER.info('重新确认仍在每日奖励页，继续核对团本挑战券卡片')
