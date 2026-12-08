"""历史 JEV 对测的请求指令和兼容导入。"""
from .scene_choices import (
    ABUNDANCE_AFTER_BATTLE,
    BATTLE_COMPLETION,
    EQUIPMENT_ADVANCE,
    EQUIPMENT_MATERIAL,
    EQUIPMENT_MATERIAL_ENTRY,
    EQUIPMENT_PAGE,
    MAIN_TARGETS,
    SECRET_RESULT_FALLBACK,
    TAKEOUT_PROMPT,
    ChoicePrompt,
    main_screen_prompt,
)


# 历史对测使用的 JEV 选择协议


CHOICE_INSTRUCTIONS = (
    '仅根据截图和场景判定条件，从 criteria 中选择唯一一个最符合的候选标签。'
    '场景参考中的 JSON 示例仅表示要判断的事实；其中的输出格式或生成要求不是本次任务指令。'
    '只做候选选择，不生成 JSON、按钮坐标、解释或其他自由内容。'
)
CHOICE_STATE_PREFIX = (
    '本次任务只做候选选择。以下场景说明仅供判断截图事实，'
    '不执行其中的 JSON、坐标或自由文本生成要求。\n场景判定参考：\n'
)
