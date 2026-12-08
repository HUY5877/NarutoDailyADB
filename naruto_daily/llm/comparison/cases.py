"""当前日常会调用模型的截图题。题图使用仓库内的原始全帧。"""

from dataclasses import dataclass
from pathlib import Path

from naruto_daily.common.environment import PROJECT_ROOT
from naruto_daily.llm import prompts, scene_choices


@dataclass(frozen=True)
class Case:
    id: str
    scene: str
    image: Path
    prompt: str
    expected: dict


FIXTURES = PROJECT_ROOT / 'tests' / 'fixtures'
LIVE_FRAMES = Path(__file__).with_name('.data') / 'live'
HOME_PROMPT = scene_choices.main_screen_prompt('home')


CASES = (
    Case('home-day', 'main_home', FIXTURES / 'daily_home.png', HOME_PROMPT,
         dict(page='main', target='home', found=True, candidate_id=None)),
    Case('home-evening', 'main_home', FIXTURES / 'main_page_activity_evening.png', HOME_PROMPT,
         dict(page='main', target='home', found=True, candidate_id=None)),
    Case('home-equipment-menu', 'main_home', FIXTURES / 'equipment_submenu.png', HOME_PROMPT,
         dict(page='equipment_menu', target='home', found=False, candidate_id=None)),

    Case('equipment-page-overview', 'equipment_page', FIXTURES / 'equipment_all_ready.png',
         scene_choices.EQUIPMENT_PAGE, dict(page='equipment')),
    Case('equipment-page-material', 'equipment_page', FIXTURES / 'equipment_material.png',
         scene_choices.EQUIPMENT_PAGE, dict(page='material')),
    Case('equipment-page-sweep-setup', 'equipment_page', FIXTURES / 'equipment_sweep_setup.png',
         scene_choices.EQUIPMENT_PAGE, dict(page='sweep_setup')),
    Case('equipment-page-sweep-result', 'equipment_page', FIXTURES / 'equipment_sweep_result.png',
         scene_choices.EQUIPMENT_PAGE, dict(page='sweep_result')),

    Case('equipment-material-sweep-button', 'equipment_material', FIXTURES / 'equipment_material.png',
         scene_choices.EQUIPMENT_MATERIAL, dict(page='material', action='sweep')),
    Case('equipment-material-sweep-result', 'equipment_material', FIXTURES / 'equipment_sweep_result.png',
         scene_choices.EQUIPMENT_MATERIAL, dict(page='sweep_result')),
    Case('equipment-material-sweep-setup', 'equipment_material', FIXTURES / 'equipment_sweep_setup.png',
         scene_choices.EQUIPMENT_MATERIAL, dict(page='unknown')),

    Case('equipment-material-entry-sweep-button', 'equipment_material_entry', FIXTURES / 'equipment_material.png',
         scene_choices.EQUIPMENT_MATERIAL_ENTRY, dict(page='material', action='sweep')),
    Case('equipment-material-entry-sweep-result', 'equipment_material_entry', FIXTURES / 'equipment_sweep_result.png',
         scene_choices.EQUIPMENT_MATERIAL_ENTRY, dict(page='sweep_result')),
    Case('equipment-material-entry-overview', 'equipment_material_entry', FIXTURES / 'equipment_all_ready.png',
         scene_choices.EQUIPMENT_MATERIAL_ENTRY, dict(page='unknown')),

    Case('equipment-advance-slot-five', 'equipment_advance', FIXTURES / 'equipment_all_ready.png',
         scene_choices.EQUIPMENT_ADVANCE, dict(page='equipment', selected_slot=5, can_advance=True)),
    Case('equipment-advance-material-overlay', 'equipment_advance', FIXTURES / 'equipment_material.png',
         scene_choices.EQUIPMENT_ADVANCE, dict(page='unknown')),

    Case('battle-completion-returned-home', 'battle_completion', FIXTURES / 'daily_home.png',
         scene_choices.BATTLE_COMPLETION, dict(finished=True, page='finished', reason='已确认结算或离开战斗')),
    Case('battle-completion-still-fighting', 'battle_completion', FIXTURES / 'secret_flame_battle.png',
         scene_choices.BATTLE_COMPLETION, dict(finished=False, page='battle', reason='仍可确认战斗状态')),
    Case('battle-completion-paused', 'battle_completion', FIXTURES / 'secret_pause_menu.png',
         scene_choices.BATTLE_COMPLETION, dict(finished=False, page='unknown', reason='当前截图无法确认战斗结束')),
    Case('battle-completion-exit-dialog', 'battle_completion', FIXTURES / 'secret_exit_dialog.png',
         scene_choices.BATTLE_COMPLETION, dict(finished=False, page='unknown', reason='当前截图无法确认战斗结束')),

    Case('secret-fallback-reward', 'secret_result_fallback', FIXTURES / 'secret_reward_overlay.png',
         scene_choices.SECRET_RESULT_FALLBACK, dict(page='reward')),
    Case('secret-fallback-failure', 'secret_result_fallback', FIXTURES / 'secret_yinyang_battle.png',
         scene_choices.SECRET_RESULT_FALLBACK, dict(page='failure')),
    Case('secret-fallback-flip-cards', 'secret_result_fallback', FIXTURES / 'secret_result.png',
         scene_choices.SECRET_RESULT_FALLBACK, dict(page='unknown')),
    Case('secret-fallback-paused', 'secret_result_fallback', FIXTURES / 'secret_pause_menu.png',
         scene_choices.SECRET_RESULT_FALLBACK, dict(page='unknown')),

    Case('takeout-available', 'takeout', FIXTURES / 'takeout_live.png',
         scene_choices.TAKEOUT_PROMPT, dict(page='takeout', can_claim=True)),
    Case('takeout-home', 'takeout', FIXTURES / 'daily_home.png',
         scene_choices.TAKEOUT_PROMPT, dict(page='unknown', can_claim=None)),
    Case('takeout-other-purchase-overlay', 'takeout', FIXTURES / 'fortune_page_close.png',
         scene_choices.TAKEOUT_PROMPT, dict(page='unknown', can_claim=None)),

    Case('equipment-menu-expanded', 'equipment_menu', FIXTURES / 'equipment_submenu.png',
         prompts.EQUIPMENT_MENU_EXPANDED, dict(expanded=True)),
    Case('equipment-menu-closed', 'equipment_menu', FIXTURES / 'daily_home.png',
         prompts.EQUIPMENT_MENU_EXPANDED, dict(expanded=False)),
    Case('equipment-menu-overview', 'equipment_menu', FIXTURES / 'equipment_all_ready.png',
         prompts.EQUIPMENT_MENU_EXPANDED, dict(expanded=False)),

    Case('squad-battle-auto-on', 'squad_battle', FIXTURES / 'squad_assault_battle_auto_on.png',
         prompts.SQUAD_BATTLE_STATE, dict(state='auto_on')),
    Case('squad-battle-auto-off', 'squad_battle', FIXTURES / 'squad_assault_battle_auto_off.png',
         prompts.SQUAD_BATTLE_STATE, dict(state='auto_off')),
    Case('squad-battle-still-preparing', 'squad_battle', FIXTURES / 'squad_assault_ready_unchecked.png',
         prompts.SQUAD_BATTLE_STATE, dict(state='not_in_battle')),
    Case('squad-battle-limit', 'squad_battle', FIXTURES / 'squad_assault_limit_unannotated.png',
         prompts.SQUAD_BATTLE_STATE, dict(state='not_in_battle')),
    Case('squad-battle-returned-home', 'squad_battle', FIXTURES / 'main_rewards_right_hud.png',
         prompts.SQUAD_BATTLE_STATE, dict(state='not_in_battle')),
)


# 已核实的本机实拍原图。仓库之外的截图允许缺失，便于在新环境运行仓库题单。
LOCAL_CASES = (
    Case('home-live', 'main_home', LIVE_FRAMES / 'main_try.png', HOME_PROMPT,
         dict(page='main', target='home', found=True, candidate_id=None)),
    Case('home-start-screen-live', 'main_home', LIVE_FRAMES / 'start.png', HOME_PROMPT,
         dict(page='other', target='home', found=False, candidate_id=None)),
    Case('home-equipment-menu-live', 'main_home', LIVE_FRAMES / 'equip_menu.png', HOME_PROMPT,
         dict(page='equipment_menu', target='home', found=False, candidate_id=None)),

    Case('equipment-page-overview-live', 'equipment_page', LIVE_FRAMES / 'equipment.png',
         scene_choices.EQUIPMENT_PAGE, dict(page='equipment')),
    Case('equipment-page-info-live', 'equipment_page', LIVE_FRAMES / 'equipment_info.png',
         scene_choices.EQUIPMENT_PAGE, dict(page='material_info')),
    Case('equipment-material-sweep-button-live', 'equipment_material', LIVE_FRAMES / 'material.png',
         scene_choices.EQUIPMENT_MATERIAL, dict(page='material', action='sweep')),
    Case('equipment-material-info-live', 'equipment_material', LIVE_FRAMES / 'equipment_info.png',
         scene_choices.EQUIPMENT_MATERIAL, dict(page='unknown')),
    Case('equipment-material-entry-sweep-button-live', 'equipment_material_entry', LIVE_FRAMES / 'material.png',
         scene_choices.EQUIPMENT_MATERIAL_ENTRY, dict(page='material', action='sweep')),
    Case('equipment-material-entry-info-live', 'equipment_material_entry', LIVE_FRAMES / 'equipment_info.png',
         scene_choices.EQUIPMENT_MATERIAL_ENTRY, dict(page='material_info')),
    Case('equipment-advance-info-live', 'equipment_advance', LIVE_FRAMES / 'equipment_info.png',
         scene_choices.EQUIPMENT_ADVANCE, dict(page='unknown')),

    Case('battle-completion-returned-home-live', 'battle_completion', LIVE_FRAMES / 'main_again.png',
         scene_choices.BATTLE_COMPLETION, dict(finished=True, page='finished', reason='已确认结算或离开战斗')),
    Case('takeout-available-live', 'takeout', LIVE_FRAMES / 'activities.png',
         scene_choices.TAKEOUT_PROMPT, dict(page='takeout', can_claim=True)),
    Case('takeout-sold-out-live', 'takeout', LIVE_FRAMES / 'takeout_sold.png',
         scene_choices.TAKEOUT_PROMPT, dict(page='takeout', can_claim=False)),

    Case('equipment-menu-expanded-live', 'equipment_menu', LIVE_FRAMES / 'equip_menu.png',
         prompts.EQUIPMENT_MENU_EXPANDED, dict(expanded=True)),
    Case('equipment-menu-overview-live', 'equipment_menu', LIVE_FRAMES / 'equipment.png',
         prompts.EQUIPMENT_MENU_EXPANDED, dict(expanded=False)),
)
