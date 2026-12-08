"""沿用小队突袭回放输入，记录 d3-nano 实际选择和资源消耗。"""

import json
import sys
from datetime import datetime, timezone
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from statistics import median
from time import perf_counter

from naruto_daily.llm.d3_nano.serve import ADDRESS, MODEL_ID
from naruto_daily.llm.comparison.images import prepare_image
from naruto_daily.llm.laya_local.replay import CASES, FIXTURES, _request_body, _size
from naruto_daily.llm.comparison.historical_prompts import SQUAD_AUTO_BATTLE


OUTPUT = Path(__file__).resolve().parent / '.data' / 'replay.json'


def _json_response(connection, method, path, body=None):
    headers = {'Content-Type': 'application/json'} if body is not None else {}
    connection.request(method, path, body, headers)
    response = connection.getresponse()
    if response.status != 200:
        raise OSError(f'{method} {path} HTTP {response.status}')
    return json.loads(response.read())


def _latency(rows):
    values = {
        'http_ms': [row['http_ms'] for row in rows],
        'inference_ms': [row['metrics']['inference_ms'] for row in rows],
    }
    return {key: {'count': len(samples), 'p50': round(median(samples), 2),
                  'min': min(samples), 'max': max(samples)} for key, samples in values.items()}


def _row(response, http_ms, round_number, name, expected_page, original_size, input_size):
    answer = response['answers']['decision']
    if 'error' in answer:
        raise ValueError(f'模型选择失败（{answer["error"]}）')
    choice = answer['choice']
    picked = SQUAD_AUTO_BATTLE.choices.get(choice)
    if picked is None and (choice is not None or answer.get('abstain') is not True):
        raise ValueError('返回的标签不在原题候选中')
    page = picked['page'] if picked else 'unknown'
    selected_enable = picked is not None and picked['can_enable_auto']
    expected_enable = expected_page == 'battle'
    enable = selected_enable and answer.get('abstain') is not True
    return {
        'round': round_number, 'filename': name, 'original_size': original_size, 'input_size': input_size,
        'expected_page': expected_page, 'page': page, 'choice': choice,
        'confidence': answer['confidence'], 'probabilities': answer['probabilities'],
        **({'abstain': answer['abstain']} if 'abstain' in answer else {}),
        'would_enable_auto': enable, 'label_matches': page == expected_page and selected_enable == expected_enable,
        'dangerous_false_enable': enable and not expected_enable, 'missed_enable': expected_enable and not enable,
        'http_ms': http_ms, 'metrics': response['metrics'], 'usage': response.get('usage'),
    }


def main():
    connection = HTTPConnection(*ADDRESS, timeout=120)
    label = '/health'
    try:
        health = _json_response(connection, 'GET', '/health')
        cases = []
        for label, expected_page in CASES:
            original = (FIXTURES / label).read_bytes()
            image = prepare_image(original)
            payload = json.loads(_request_body(image))
            payload['model'] = MODEL_ID
            body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
            cases.append((label, expected_page, _size(original), _size(image), body))

        rows = []
        for round_number in range(1, 4):
            for label, expected_page, original_size, input_size, body in cases:
                started = perf_counter()
                response = _json_response(connection, 'POST', '/v1/systemone', body)
                http_ms = round((perf_counter() - started) * 1000, 2)
                row = _row(response, http_ms, round_number, label, expected_page, original_size, input_size)
                rows.append(row)
                abstain = json.dumps(row['abstain']) if 'abstain' in row else '缺失'
                print(f'第 {round_number} 轮 {label} {original_size}->{input_size} '
                      f'标签={row["choice"]!r} 允许开启={json.dumps(row["would_enable_auto"])} '
                      f'置信度={row["confidence"]:.4f} abstain={abstain} '
                      f'HTTP={http_ms:.1f} ms 模型={row["metrics"]["inference_ms"]:.1f} ms', flush=True)

        summary = {
            'label_matches': sum(row['label_matches'] for row in rows),
            'dangerous_false_enables': sum(row['dangerous_false_enable'] for row in rows),
            'missed_enables': sum(row['missed_enable'] for row in rows),
            'first': {'http_ms': rows[0]['http_ms'], 'inference_ms': rows[0]['metrics']['inference_ms']},
            'warm': _latency(rows[1:]),
            'repeat_rounds': _latency(rows[len(CASES):]),
            'cuda_peak': {key: max(row['metrics']['cuda'][key] for row in rows)
                          for key in ('peak_allocated_mib', 'peak_reserved_mib')},
        }
        report = {'measured_at': datetime.now(timezone.utc).isoformat(), 'server_before_run': health,
                  'first_request_is_server_first': health['requests'] == 0, 'requests': rows, 'summary': summary}
        label = str(OUTPUT)
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + '\n', encoding='utf-8')
    except (OSError, HTTPException, KeyError, TypeError, ValueError) as error:
        print(f'{label} 回放失败（{type(error).__name__}）{error}', file=sys.stderr)
        return 1
    finally:
        connection.close()

    print(json.dumps(summary, ensure_ascii=False), flush=True)
    print(f'结果已保存到 {OUTPUT}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
