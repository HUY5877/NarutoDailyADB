"""十二人团本。分清小队战、团队地图、切换画面和通关结算。"""
from .gameplay import map_phase
from .vision import ORIGINS, markers


def waiting_for_result(frame):
    """打完后技能、暂停和倒计时仍在。等待结算字样亮起时停止操作。"""
    return frame.find('squad_settling', (541, 160, 827, 237), .86) is not None


def in_squad_battle(frame):
    """暂停键及倒计时或团队目标必须同时存在，不能仅凭右下角的拳头出招。"""
    if not frame.attack_button or frame.has('confirm') or frame.has('cancel'):
        return False
    return (not waiting_for_result(frame) and frame.has('squad_pause', .45)
            and (frame.has('squad_clock', .47) or frame.has('squad_objective', .52)))


def on_team_map(frame):
    """地图右侧有统计和更换按钮，左侧能看见四支队伍。"""
    if frame.has('confirm') or frame.has('cancel'):
        return False
    # 海面的亮光容易盖住「统计」。同时要求有更换键、四个队号和阶段倒计时。
    return (frame.has('squad_switch', .58) and frame.has('squad_stats', .26)
            and frame.has('squad_column', .65) and map_phase(frame) is not None)


def cleared(frame):
    return bool(frame.has('back') and frame.find('clear_time', (520, 85, 960, 270), .86)
                and not frame.has('challenge'))


def plate_score(frame, key):
    """竖排名牌横向随视角移动，纵向只允许少量偏差。保留分数，用于区分相似的字。"""
    y = ORIGINS[key][1]
    height = markers()[key].shape[0]
    return frame.locate(key, (88, y - 24, 1392, y + height + 24))


def plate(frame, key, minimum=.62):
    score, point = plate_score(frame, key)
    return point if score >= minimum else None
