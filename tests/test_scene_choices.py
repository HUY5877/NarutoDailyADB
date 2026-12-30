"""有限选择恢复原场景协议；坐标和任意 OCR 继续由原路径处理。"""
from copy import deepcopy

import pytest

from naruto_daily.common.main_screen import parse_main_screen
from naruto_daily.common.visual import VisualError
from naruto_daily.equipment.handler import _can_advance, _material, _material_entry
from naruto_daily.ichiraku import _takeout
from naruto_daily.llm.scene_choices import ChoicePrompt, TAKEOUT_PROMPT, main_screen_prompt
from naruto_daily.llm import prompts, scene_choices


def test_choice_prompt_is_string_and_copies_local_candidates():
    candidates = {'完成': {'finished': True, 'buttons': [{'x': 10, 'y': 20}]}}
    prompt = ChoicePrompt('判断是否完成', candidates)
    candidates['完成']['buttons'][0]['x'] = 999
    assert isinstance(prompt, str) and prompt == '判断是否完成'
    assert prompt.choices['完成']['buttons'][0]['x'] == 10
    assert deepcopy(prompt) == prompt


@pytest.mark.parametrize('choices', [{}, [], {'': {}}, {'选项': []}, {123: {}}])
def test_choice_prompt_rejects_invalid_candidates(choices):
    with pytest.raises(ValueError):
        ChoicePrompt('选择', choices)


def test_home_choices_only_confirm_the_full_main_foreground_without_candidates():
    prompt = main_screen_prompt('home', {99: (100, 200)})
    assert all(result['candidate_id'] is None for result in prompt.choices.values())
    found = [result for result in prompt.choices.values() if result['found']]
    assert found == [dict(page='main', target='home', found=True, candidate_id=None)]
    assert parse_main_screen(found[0], 'home', 1920, 1080, {}) == ((960, 540), 1.0)
    for result in prompt.choices.values():
        if result['page'] != 'main':
            assert parse_main_screen(result, 'home', 1920, 1080, {})[0] is None


def test_home_question_checks_the_second_row_of_equipment_categories_before_accepting_home():
    prompt = main_screen_prompt('home')
    menu_label = next(label for label, result in prompt.choices.items() if result['page'] == 'equipment_menu')
    assert menu_label in prompt.guidance
    assert all(clue in prompt.guidance for clue in ('第二排', '勾玉', '饰品', '忍具', '主栏'))
    assert prompt.choices[menu_label]['found'] is False


def test_battle_completion_has_only_confirmed_end_battle_and_safe_unknown():
    results = list(scene_choices.BATTLE_COMPLETION.choices.values())
    assert {(result['finished'], result['page']) for result in results} == {
        (True, 'finished'), (False, 'battle'), (False, 'unknown'),
    }
    assert all(isinstance(result['reason'], str) and result['reason'] for result in results)


def test_abundance_choices_only_allow_confirmed_result_abundance_home_and_unknown():
    assert {result['page'] for result in scene_choices.ABUNDANCE_AFTER_BATTLE.choices.values()} == {
        'abundance', 'home', 'result', 'unknown',
    }


def test_equipment_choices_preserve_actions_page_guards_and_selected_slot():
    assert {_material(result) for result in scene_choices.EQUIPMENT_MATERIAL.choices.values()
            if result.get('action') in ('sweep', 'synthesize', 'equip')} == {'sweep', 'synthesize', 'equip'}
    info = next(result for result in scene_choices.EQUIPMENT_MATERIAL_ENTRY.choices.values()
                if result['page'] == 'material_info')
    assert _material_entry(info) == 'material_info'
    with pytest.raises(VisualError):
        _material(info)
    assert {result['page'] for result in scene_choices.EQUIPMENT_PAGE.choices.values()} == {
        'equipment', 'material', 'material_info', 'sweep_setup', 'sweep_result', 'unknown',
    }
    advance = [result for result in scene_choices.EQUIPMENT_ADVANCE.choices.values() if result['page'] == 'equipment']
    assert {(result['selected_slot'], _can_advance(result, result['selected_slot']))
            for result in advance} == {(slot, can) for slot in range(1, 7) for can in (False, True)}
    with pytest.raises(VisualError):
        _can_advance(advance[0], 6)
    with pytest.raises(VisualError):
        _can_advance({'page': 'unknown'}, 1)


@pytest.mark.parametrize(('prompt', 'parse'), [
    (scene_choices.EQUIPMENT_MATERIAL_ENTRY, _material_entry),
    (scene_choices.EQUIPMENT_MATERIAL, _material),
])
def test_material_sweep_accepts_both_button_texts_and_rejects_uncertain_actions(prompt, parse):
    for button in ('扫荡', '一键扫荡'):
        assert parse(prompt.choices[f'前景是材料详情，底部{button}按钮明确可用']) == 'sweep'
    for result in prompt.choices.values():
        if result.get('action') == 'unknown' or result['page'] in ('sweep_result', 'unknown'):
            with pytest.raises(VisualError):
                parse(result)


def test_material_without_synthesis_tree_is_distinct_from_read_only_card():
    prompt = scene_choices.EQUIPMENT_PAGE
    material = next(label for label, result in prompt.choices.items() if result['page'] == 'material')
    assert '底部操作按钮' in material and '获取途径' in material
    for scene in (prompt, scene_choices.EQUIPMENT_MATERIAL, scene_choices.EQUIPMENT_MATERIAL_ENTRY):
        assert '没有合成树' in scene


def test_equipment_choices_distinguish_centered_equip_from_left_button_and_read_only_card():
    for scene in (scene_choices.EQUIPMENT_MATERIAL_ENTRY, scene_choices.EQUIPMENT_MATERIAL):
        labels = {result.get('action'): label for label, result in scene.choices.items()}
        assert '居中' in labels['equip_center'] and '装备' in labels['equip_center']
        assert '左侧' in labels['equip']
        assert _material(scene.choices[labels['equip_center']]) == 'equip_center'
    assert any('居中' in label and item['page'] == 'material'
               for label, item in scene_choices.EQUIPMENT_PAGE.choices.items())


def test_takeout_choices_only_decide_whether_to_continue_or_confirm_the_foreground():
    assert set(TAKEOUT_PROMPT.choices) == {'仍可领取', '已无可领取', '奖励弹层', '无法确认'}
    takeout = [result for result in TAKEOUT_PROMPT.choices.values() if result['page'] == 'takeout']
    assert {_takeout(result) for result in takeout} == {True, False}
    reward = next(result for result in TAKEOUT_PROMPT.choices.values() if result['page'] == 'reward')
    assert _takeout(reward) is None
    unknown = next(result for result in TAKEOUT_PROMPT.choices.values() if result['page'] == 'unknown')
    with pytest.raises(VisualError):
        _takeout(unknown)


@pytest.mark.parametrize('can_claim', [None, 0, 1, 'true', 'false', [], {}])
def test_takeout_requires_an_explicit_boolean_before_claiming_or_finishing(can_claim):
    with pytest.raises(VisualError, match='领取状态不明确'):
        _takeout({'page': 'takeout', 'can_claim': can_claim})


def test_takeout_missing_claim_state_cannot_be_treated_as_finished():
    with pytest.raises(VisualError, match='领取状态不明确'):
        _takeout({'page': 'takeout'})


def test_free_text_numbers_and_coordinate_prompts_keep_the_generation_path():
    for prompt in (
        prompts.FREE_RECRUIT, prompts.SECRET_REALM_TICKETS,
        prompts.SECRET_BATTLE_REALM, prompts.SURVIVAL_RESET_COUNT,
        prompts.EQUIPMENT, prompts.EQUIPMENT_STAMINA, prompts.EQUIPMENT_SWEEP_RESULT,
    ):
        assert type(prompt) is str
