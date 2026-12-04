"""有限选择恢复原场景协议；坐标和任意 OCR 继续由原路径处理。"""
from pathlib import Path
from types import SimpleNamespace

import pytest

from naruto_daily.common import main_screen
from naruto_daily.common.main_screen import parse_main_screen
from naruto_daily.common.visual import VisualError
from naruto_daily.equipment.handler import _can_advance, _material, _material_entry
from naruto_daily.ichiraku import _takeout
from naruto_daily.llm.scene_choices import ChoicePrompt, TAKEOUT_PROMPT, main_screen_prompt
from naruto_daily.llm import prompts, scene_choices


ROOT = Path(__file__).parents[1]


def test_historical_squad_replay_uses_the_original_choice_prompt():
    from naruto_daily.llm.comparison.cases import prompt_digest, resolve_prompt
    from naruto_daily.llm.d3_nano import replay as d3_replay
    from naruto_daily.llm.laya_local import replay as laya_replay

    prompt = resolve_prompt({
        'prompt_kind': 'SQUAD_AUTO_BATTLE',
        'args': [],
        'expected': {'page': 'battle', 'can_enable_auto': True},
    })
    assert prompt_digest(prompt) == '7f9400c7f092b2f46c5a246b4e713320dda4e58aa0ded34e48909439bb6b329a'
    assert d3_replay.SQUAD_AUTO_BATTLE is laya_replay.SQUAD_AUTO_BATTLE is prompt


@pytest.mark.parametrize('target,page', [
    ('equipment', 'main'), ('activities', 'main'), ('rewards', 'main'),
    ('equipment_submenu', 'equipment_menu'),
])
def test_main_choices_only_restore_current_frame_candidates_and_safe_pages(target, page):
    centers = {2: (111, 222), 7: (333, 444)}
    prompt = main_screen_prompt(target, centers)
    assert isinstance(prompt, ChoicePrompt)
    found = [result for result in prompt.choices.values() if result['found']]
    assert {result['candidate_id'] for result in found} == set(centers)
    assert all(result['page'] == page and result['target'] == target for result in found)
    assert {parse_main_screen(result, target, 1920, 1080, centers)[0] for result in found} == set(centers.values())
    missing = [result for result in prompt.choices.values() if not result['found']]
    assert {result['page'] for result in missing} == {'unknown', 'other', 'equipment_menu', 'main'}
    assert all(result['candidate_id'] is None for result in missing)
    assert all(parse_main_screen(result, target, 1920, 1080, centers)[0] is None for result in missing)
    assert not any(result['found'] for result in main_screen_prompt(target).choices.values())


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
    from naruto_daily.llm.comparison.cases import prompt_digest

    prompt = main_screen_prompt('home')
    menu_label = next(label for label, result in prompt.choices.items() if result['page'] == 'equipment_menu')
    assert menu_label in prompt.guidance
    assert all(clue in prompt.guidance for clue in ('第二排', '勾玉', '饰品', '忍具', '主栏'))
    assert prompt.choices[menu_label]['found'] is False
    assert not main_screen_prompt('equipment_submenu', [1, 2]).guidance
    assert prompt_digest(prompt) == 'b8c5143c82118f067c7f6d66ef3095d76aa67e967a63e5ff97d67859666f5928'


def test_main_recognition_passes_the_same_frame_candidate_ids_to_choice_prompt(monkeypatch):
    centers = {11: (110, 220), 23: (330, 440)}
    monkeypatch.setattr(main_screen, 'button_candidates', lambda *a: (b'candidate-preview', centers))

    def complete(png, prompt, **kwargs):
        assert png == b'candidate-preview'
        found = [result for result in prompt.choices.values() if result['found']]
        assert {result['candidate_id'] for result in found} == set(centers)
        return next(result for result in found if result['candidate_id'] == 23)

    monkeypatch.setattr(main_screen, 'MultimodalClient',
                        lambda *a, **kw: SimpleNamespace(complete_json=complete))
    recognizer = main_screen.MainScreenRecognition({'timeout_seconds': 30}, ROOT)
    png = (ROOT / 'tests/fixtures/main_rewards_right_hud.png').read_bytes()
    assert recognizer.match(png, {'name': '装备', 'main_menu': 'equipment'}) == ((330, 440), 1.0)


@pytest.mark.parametrize('page,name,ids,expected_hash', [
    ('main', '忍者挑战', [1, 4], 'c256e3cb4ec52c6c3eabc8fdf510c25f34c589cbd6fde4f09c12349aa1548111'),
    ('ninja_challenge', '秘境探险', [2, 9], 'cde74180cc8850ca3b32a00ed3a6c51d33bc92c057c9273661d2ebdc57887c80'),
])
def test_historical_secret_entry_replay_uses_original_questions(monkeypatch, page, name, ids, expected_hash):
    from naruto_daily.llm.comparison.cases import prompt_digest, resolve_prompt

    from naruto_daily.llm import prompt_jev

    monkeypatch.delattr(prompt_jev, 'secret_entry_prompt', raising=False)
    case = {'id': 'historical', 'prompt_kind': 'secret_entry_prompt', 'args': [page, name, ids],
            'expected': {'page': page, 'name': name, 'candidate_id': ids[0]}}
    assert prompt_digest(resolve_prompt(case)) == expected_hash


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


@pytest.mark.parametrize('candidate_id', [True, False, 0, -1, '2', 2.0])
def test_candidate_choices_reject_invalid_ids(candidate_id):
    with pytest.raises(ValueError):
        main_screen_prompt('equipment', [candidate_id])
