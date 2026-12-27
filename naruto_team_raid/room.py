"""六人和十二人团本共用的退队规则。大厅排队不计入进房等待。"""
import numpy as np

from .room_names import names_image, read_promotion


def same_room(a, b):
    # 淡入时每个数字边缘都有少量变化。逐位比较，不能把只差一位的房号合并。
    if a is None or b is None:
        return a is b
    return all((x ^ y).bit_count() <= 9 for x, y in zip(a, b))


class RoomWait:
    def __init__(self, avoided):
        self.avoided = avoided
        self.code = None
        self.joined = self.full = None
        self.preparations = 0
        self.names = None
        self.leave_reason = None

    def prepare(self):
        # 有时匹配后直接进入准备页。首轮计一次，此后必须回过房间才算新一轮。
        if self.preparations == 0 or self.joined is not None:
            self.preparations += 1
            self.joined = self.full = None

    def block(self):
        # 同一个房号只存首次样本，避免反复入房把误差逐次扩大到别的房间。
        if self.code is not None and not self.blocked:
            self.avoided.add(self.code)

    @property
    def blocked(self):
        return any(same_room(self.code, old) for old in self.avoided)

    def new_ad(self, frame):
        if frame.advertising:
            return True
        page = names_image(frame)
        # 每行分六段，只记各段笔画数量，避免换成字数相近的广告名时漏查。
        counts = np.count_nonzero(page.reshape(-1, 49, 6, 34) < 126, axis=(1, 3))
        if not counts.any():
            return False
        if (self.names is not None and counts.shape == self.names.shape
                and np.max(abs(counts - self.names).sum(axis=1)) < 90):
            return False
        self.names = counts
        return read_promotion(page)

    def check(self, frame, now):
        if self.joined is None:
            self.joined = now
            self.wait_until = now + 30
            self.peak = 0
        if self.code is None:
            self.code = frame.room_code
        if self.blocked:
            return '再次匹配到已退出的房间'
        if self.preparations >= 3:
            return '连续 3 次准备后仍未开战'
        # 公告可能遮住其中一行。满过一次就开始计时，换人不无限重置。
        count = frame.squad_occupancy
        if self.full is None and (count == 12 or frame.has('full') or frame.has('six', .91)
                                  or frame.has('twelve', .91)):
            self.full = now
        if self.full is not None:
            if now - self.full >= 15:
                return '满员后等了 15 秒仍未开团'
        else:
            # 十二人房凑齐一半后，只为新的人数峰值延长等待。反复换人不能续时。
            if count > self.peak:
                self.peak = count
                if count >= 6:
                    self.wait_until = min(self.joined + 60, max(self.wait_until, now + 15))
            if now >= self.wait_until:
                return f'进房 {int(now - self.joined)} 秒仍未开团'
        if self.new_ad(frame):
            return '识别到拉客广告'
        return None


class RetryBudget:
    """进队前被移除、匹配超时与开战后的失败分别计数。两者共用任务截止时间。"""

    def __init__(self, limit):
        self.limit = limit
        self.lobby = 0
        self.battle = 0

    def record(self, matched):
        if matched:
            self.battle += 1
            return self.battle
        self.lobby += 1
        return self.lobby

    @property
    def available(self):
        return self.lobby <= self.limit and self.battle <= self.limit
