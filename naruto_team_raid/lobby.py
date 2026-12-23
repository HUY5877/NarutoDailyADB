"""从主页经忍者挑战大厅进入团队副本。"""
from naruto_daily.common.visual import VisualError
from .member import RaidMember


def _clear_entry(frame):
    # 雾隐村和岩隐村兔年的竖牌可能叠在商城、奖励旁边，先移出右侧按钮区。
    point = frame.ninja
    return point if point and point[0] < 1300 else None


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
            # 人物能挡住大半竖牌。额外挪动前核实主页资料栏，弱匹配永远不能直接点击。
            score, point = frame.small_ninja
            if (shifts == 0 and score >= .25 and 420 <= point[0] <= 800
                    and (score >= .40 or RaidMember.from_home(frame))):
                raid.client.swipe(557, 695, 827, 695, 730)
                shifts = 1
                raid.pause(1.1)
            elif (shifts == 1 and score >= .48 and 830 <= point[0] <= 1060
                  and RaidMember.from_home(frame)):
                raid.client.swipe(557, 695, 704, 695, 600)
                shifts = 2
                raid.pause(1.1)
            else:
                raid.pause(.48)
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
