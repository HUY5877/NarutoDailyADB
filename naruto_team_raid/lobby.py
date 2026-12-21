"""进入团队副本选择页。只在确认忍者挑战大厅时移动。"""
from naruto_daily.common.visual import VisualError


def _settled_hall(raid, frame):
    # 进场镜头先向上再向右移动。入口不在固定位置时，用新画面确认已停稳。
    for _ in range(5):
        before = frame.hall
        if not before or frame.has('hall', .74):
            return frame
        raid.pause(.45)
        frame = raid.wait('hall')
        if frame.hall and max(abs(a - b) for a, b in zip(before, frame.hall)) <= 5:
            return frame
    raise VisualError('团队副本入口仍在移动，停止点击')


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
        on_right = frame.find('hall_detail', (0, 52, 462, 138), .72)
        raid.client.swipe(328, 826, 48 if on_right else 617, 828, 930 if on_right else 1150)
        raid.pause(1.2)
        frame = raid.wait('hall')
        if not frame.hall:
            raid.pause(1)
            frame = raid.wait('hall')
    raise VisualError('忍者挑战大厅未找到团队副本入口')
