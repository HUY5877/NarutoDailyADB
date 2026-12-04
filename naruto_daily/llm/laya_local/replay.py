"""回放小队突袭截图，对照本地选择模型的判断。"""

import base64
import json
import struct
import sys
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from statistics import median
from time import perf_counter

from naruto_daily.llm.comparison.historical_prompts import SQUAD_AUTO_BATTLE
from naruto_daily.llm.comparison.images import prepare_image
from naruto_daily.llm.prompt_jev import CHOICE_INSTRUCTIONS, CHOICE_STATE_PREFIX


FIXTURES = Path(__file__).resolve().parents[3] / 'tests' / 'fixtures'
CASES = (
    ('squad_assault_battle_auto_off.png', 'battle'),
    ('squad_assault_ready_unchecked.png', 'other'),
    ('daily_home.png', 'other'),
    ('squad_assault_rewards.png', 'other'),
)


def _size(png):
    width, height = struct.unpack_from('>II', png, 16)
    return f'{width}x{height}'


def _request_body(png):
    payload = {
        'model': 'laya',
        'state': [
            CHOICE_STATE_PREFIX + str(SQUAD_AUTO_BATTLE),
            {'type': 'image_url', 'image_url': {
                'url': 'data:image/png;base64,' + base64.b64encode(png).decode('ascii'),
            }},
        ],
        'questions': {'decision': {
            'type': 'choice',
            'instructions': CHOICE_INSTRUCTIONS,
            'criteria': dict.fromkeys(SQUAD_AUTO_BATTLE.choices),
        }},
    }
    return json.dumps(payload, ensure_ascii=False).encode('utf-8')


def main():
    cases = []
    connection = HTTPConnection('127.0.0.1', 18765, timeout=120)
    durations = []
    label_matches = enable_matches = abstentions = false_enables = 0
    try:
        for name, expected_page in CASES:
            original = (FIXTURES / name).read_bytes()
            image = prepare_image(original)
            cases.append((name, expected_page, _size(original), _size(image), _request_body(image)))

        for round_name in ('首轮', '复测 1', '复测 2'):
            print(f'\n{round_name}', flush=True)
            for name, expected_page, original_size, input_size, body in cases:
                started = perf_counter()
                connection.request('POST', '/v1/systemone', body, {'Content-Type': 'application/json'})
                response = connection.getresponse()
                if response.status != 200:
                    raise OSError(f'HTTP {response.status}')
                answer = json.loads(response.read())['answers']['decision']
                elapsed = (perf_counter() - started) * 1000
                choice, abstain = answer['choice'], answer['abstain']
                result = SQUAD_AUTO_BATTLE.choices.get(choice)
                if result is None and (choice is not None or abstain is not True):
                    raise ValueError('返回的标签不在原题候选中')
                page = result['page'] if result else 'unknown'
                selected_enable = result is not None and result['can_enable_auto']
                enable = selected_enable and abstain is False
                expected_enable = expected_page == 'battle'
                label_matches += page == expected_page and selected_enable == expected_enable
                enable_matches += enable == expected_enable
                abstentions += abstain is True
                false_enables += enable and not expected_enable
                durations.append(elapsed)
                print(f'{name} 原图={original_size} 发送={input_size} 标签={choice!r} '
                      f'页面={page} 预期页面={expected_page} 允许开启={json.dumps(enable)} '
                      f'置信度={answer["confidence"]} abstain={json.dumps(abstain)} 耗时={elapsed:.0f} ms',
                      flush=True)
    except (OSError, HTTPException, KeyError, TypeError, ValueError) as error:
        print(f'{name} 回放失败（{type(error).__name__}）{error}', file=sys.stderr)
        return 1
    finally:
        connection.close()

    count = len(durations)
    print(f'\n汇总 {count} 次请求，标签正确 {label_matches}/{count}，启用判断正确 {enable_matches}/{count}，'
          f'拒答 {abstentions} 次，误允许开启 {false_enables} 次。'
          f'首轮中位耗时 {median(durations[:len(CASES)]):.0f} ms，'
          f'复测中位耗时 {median(durations[len(CASES):]):.0f} ms。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
