"""十二人团本。分清小队战、团队地图、切换画面和通关结算。"""
from .gameplay import map_phase


def in_squad_battle(frame):
    """暂停键及倒计时或团队目标必须同时存在，不能仅凭右下角的拳头出招。"""
    if not frame.attack_button or frame.has('confirm') or frame.has('cancel'):
        return False
    return (frame.has('squad_pause', .45)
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
