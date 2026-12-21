"""六人和十二人团本共用的退队规则。大厅排队不计入进房等待。"""
import numpy as np

from .room_names import names_image, read_promotion


class RoomWait:
    def __init__(self, avoided):
        self.avoided = avoided
        self.code = None
        self.joined = self.full = None
        self.names = None

    def block(self):
        if self.code is not None:
            self.avoided.add(self.code)

    def new_ad(self, frame):
        if frame.advertising:
            return True
        page = names_image(frame)
        # 只记各行的笔画数量。进房或换人时才调用本机文字识别。
        counts = np.count_nonzero(page.reshape(-1, 49, 204) < 126, axis=(1, 2))
        if not counts.any():
            return False
        if self.names is not None and len(counts) == len(self.names) and np.max(abs(counts - self.names)) < 90:
            return False
        self.names = counts
        return read_promotion(page)

    def check(self, frame, now):
        if self.joined is None:
            self.joined = now
        if self.code is None:
            self.code = frame.room_code
        if self.code is not None and self.code in self.avoided:
            return '再次匹配到已退出的房间'
        if self.new_ad(frame):
            return '识别到拉客广告'
        # 公告可能遮住其中一行。满过一次就开始计时，换人不无限重置。
        if self.full is None and (frame.has('full') or frame.has('six', .91) or frame.has('twelve', .91)):
            self.full = now
        if self.full is not None and now - self.full >= 15:
            return '满员后等了 15 秒仍未开团'
        if now - self.joined >= 30:
            return '进房 30 秒仍未开团'
        return None
