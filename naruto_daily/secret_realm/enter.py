"""日常从每日奖励卡进入秘境。命令行也可从主界面选择忍界指引。"""
import time
from pathlib import Path

from naruto_daily.common.navigation import navigate_to_card, required_template_tap
from naruto_daily.common.visual import VisualError, find_template_in_png
from naruto_daily.return_to_main import return_to_main


def enter_secret_realm(client, action, *, template_matcher=find_template_in_png,
                       asset_root=Path('.'), sleep=time.sleep):
    if action.get('method') == 'guide':
        from .guide import enter_from_guide
        enter_from_guide(client, action['create_room'], template_matcher=template_matcher,
                         asset_root=asset_root, sleep=sleep)
        return True
    if action.get('method') != 'rewards':
        raise VisualError('不支持的秘境入口方式')
    kwargs = dict(template_matcher=template_matcher, asset_root=asset_root, sleep=sleep)
    return_to_main(client, action['return_to_main'], **kwargs)
    required_template_tap(client, action['reward_button'], **kwargs)
    result = navigate_to_card(client, action['card'], **kwargs)
    return not result.completed
