"""确认当前画面的二级装备菜单是否已展开。"""
from pathlib import Path

from naruto_daily.llm.client import MultimodalClient
from naruto_daily.llm.diagnostics import model_request_context
from naruto_daily.llm.prompts import EQUIPMENT_MENU_EXPANDED
from naruto_daily.llm.transport import MultimodalError


def equipment_menu_is_expanded(screenshot: bytes, *, timeout_seconds: float,
                               refresh_image=None, model=None, asset_root=Path('.')) -> bool:
    """用普通生成模型读取一帧。请求失败或返回格式有误时，将异常交给调用者。"""
    if model is None:
        model = MultimodalClient({'timeout_seconds': timeout_seconds}, asset_root=asset_root)
    with model_request_context('装备子菜单展开确认'):
        reply = model.complete_json(screenshot, EQUIPMENT_MENU_EXPANDED,
                                    timeout_seconds=timeout_seconds, refresh_image=refresh_image)
    if not isinstance(reply, dict) or reply.keys() != {'expanded'} or type(reply['expanded']) is not bool:
        raise MultimodalError('装备子菜单识别结果格式错误，需要 expanded 布尔值')
    return reply['expanded']
