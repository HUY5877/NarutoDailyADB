"""新挑战走每日奖励卡。原局续打、补领时仍可从忍者挑战大厅进入。"""
from naruto_daily.common.execution import PhaseDeadlineExceeded, execution_phase_scope
from naruto_daily.common.navigation import navigate_to_card, required_template_tap
from naruto_daily.common.visual import VisualError, bundled_template
from .member import RaidMember


REWARD_BUTTON = dict(name='奖励入口', main_menu='rewards', timeout_seconds=10, post_click_wait_seconds=2)
RAID_CARD = dict(
    name='消耗团本挑战券', template=bundled_template('team_raid_label.png'),
    left=300, top=450, right=1920, bottom=530, threshold=.88,
    button_template=bundled_template('go_now_button.png'), button_threshold=.85,
    completed_template=bundled_template('completed_stamp.png'), completed_threshold=.90,
    button_left_offset=-150, button_right_offset=150, button_top_offset=90, button_bottom_offset=280,
)


def open_raid_card(raid):
    """只在同一张卡下确认已完成或立刻前往。找不到卡时不耗尽团本的整场时限。"""
    try:
        with execution_phase_scope(120, clock=raid.clock, sleep=raid.sleep):
            required_template_tap(raid.client, REWARD_BUTTON)
            return not navigate_to_card(raid.client, RAID_CARD).completed
    except PhaseDeadlineExceeded as exc:
        raise VisualError('未能确认「消耗团本挑战券」的任务状态，未发起挑战') from exc


def _clear_entry(frame):
    # 雾隐村和岩隐村兔年的竖牌可能叠在商城、奖励旁边，先移出右侧按钮区。
    point = frame.ninja
    return point if point and point[0] < 1300 else None


def _reveal_entry(frame, shifts):
    # 弱匹配只用来挪动画面。角色遮住竖牌大半时，必须同时认出主页资料栏。
    score, point = frame.small_ninja
    if not point or score < .25 or shifts >= 2:
        return
    x = point[0]
    if not shifts and 420 <= x <= 800 and score >= .40:
        return 827, 730
    if not RaidMember.from_home(frame):
        return
    # 夜景中同一个入口可能停在人物左侧或正后方，后者需要再挪一整段。
    if (830 if shifts else 420) <= x <= 925:
        return 827, 730
    if shifts and 925 < x <= 1060 and score >= .48:
        return 704, 600


def open_challenge_hall(raid, frame):
    """主页滑动后，待机动作可能挡住忍者挑战。等标牌重现再点。"""
    if frame.page != 'home':
        raise VisualError('未确认游戏主页')
    if not _clear_entry(frame):
        raid.client.swipe(1450, 695, 470, 695, 550)
        raid.pause(1)
        frame = raid.wait('home')
        end = raid.clock() + 6
        shifts = 0
        while not _clear_entry(frame) and raid.clock() < end:
            move = _reveal_entry(frame, shifts)
            if move:
                x, duration = move
                raid.client.swipe(557, 695, x, 695, duration)
                shifts += 1
                raid.pause(1.1)
            else:
                raid.pause(.48)
            frame = raid.frame()
            if move and frame.page is None and frame.has('rewards', .70):
                # 挪动结束时，货币栏偶尔晚于奖励按钮恢复，先换一帧再决定。
                raid.pause(.45)
                frame = raid.frame()
            if frame.page != 'home':
                raise VisualError('等待忍者入口时离开主页')
    point = _clear_entry(frame)
    if not point:
        raise VisualError('主界面未找到忍者挑战')
    raid.tap(*point, delay=1.6)
    return raid.wait('hall')


def _settled_hall(raid, frame):
    # 镜头先向上再向右。按实际时间等待，每张新图都先检查是否已经到达固定位置。
    end = raid.clock() + 8
    previous = None
    while True:
        point = frame.hall
        if not point or frame.has('hall', .74):
            return frame
        # 入场时镜头可能在 y=282 暂停，尚未移到可点击的高度。
        if previous and point[1] <= 255 and max(abs(a - b) for a, b in zip(previous, point)) <= 5:
            return frame
        if raid.clock() + .45 >= end:
            raise VisualError(f'团队副本入口仍在移动，停止点击（最后两次位置 {previous}、{point}）')
        previous = point
        raid.pause(.45)
        frame = raid.wait('hall', timeout=end - raid.clock())


def open_team_menu(raid, frame):
    """大厅里的其他玩家能挡住入口。挪开后重读牌子，不按旧坐标猜。"""
    for step in range(3):
        if frame.page != 'hall':
            raise VisualError('未确认忍者挑战大厅')
        frame = _settled_hall(raid, frame)
        if frame.hall:
            raid.tap(*frame.hall)
            return
        if step == 2:
            break
        # 排行榜已移到屏幕左边时，人物在大厅右侧。向左回到中间。
        on_right = (frame.hall_board and frame.hall_board[0] < 417) or frame.find(
            'hall_detail', (0, 52, 462, 138), .72)
        raid.client.swipe(328, 826, 48 if on_right else 617, 828, 930 if on_right else 1150)
        raid.pause(1.2)
        frame = raid.wait('hall')
        if not frame.hall:
            raid.pause(1)
            frame = raid.wait('hall')
    raise VisualError('忍者挑战大厅未找到团队副本入口')
