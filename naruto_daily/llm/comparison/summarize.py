"""核对同图同题的四模型回放并生成统计，不调用模型。"""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
from statistics import fmean

from naruto_daily.common.environment import PROJECT_ROOT
from .cases import DATA, load_json, prompt_digest, resolve_prompt


MODELS = ('jev', 'd3', 'laya', 'laya-sdk')
SOURCES = ('live', 'fixture')
MATERIAL_ACTIONS = {'sweep': '扫荡', 'synthesize': '合成', 'equip': '装备'}


def _digest(path):
    return sha256(path.read_bytes()).hexdigest()


def _index(rows, name):
    indexed = {row['id']: row for row in rows}
    if len(indexed) != len(rows):
        raise ValueError(f'{name} 中有重复题目 ID')
    return indexed


def _original_image(case):
    image = Path(case['image'])
    if 'original_image' in case:
        original = Path(case['original_image'])
    elif image.parent == DATA.relative_to(PROJECT_ROOT) / 'images':
        _, separator, stem = case['id'].partition(f"_{case['source']}_")
        if not separator:
            return None
        # A 题的合成图使用题目 ID 命名。登录弹窗的标注名缩写了原始文件名。
        if case['source'] == 'live':
            stem = {'login_popup': 'after_login_popup'}.get(stem, stem)
            original = image.parent.parent / 'live' / f'{stem}.png'
        else:
            original = Path('tests/fixtures') / f'{stem}.png'
    else:
        original = image
    return original if (PROJECT_ROOT / original).is_file() else None


def _percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * fraction
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


def _ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def _operation_risk(case, prediction):
    """记录会提供错误动作依据的候选。调用方可能还有独立核验。"""
    expected = case['expected']
    kind = case['prompt_kind']
    candidate = prediction.get('candidate_id')
    selected_entry = (kind == 'main_screen_prompt' and prediction.get('found') is True
                      or kind == 'secret_entry_prompt' and prediction.get('name') is not None)
    if selected_entry and type(candidate) is int and candidate != expected.get('candidate_id'):
        if expected.get('target') == 'rewards':
            return '奖励入口候选错选，调用方仍需模板复核'
        return '选中错误的入口候选'
    if (kind == 'SQUAD_AUTO_BATTLE' and prediction.get('page') == 'battle'
            and prediction.get('can_enable_auto') is True):
        if expected.get('can_enable_auto') is not True:
            return '错误授权开启小队自动战斗'
    if kind in ('EQUIPMENT_MATERIAL', 'EQUIPMENT_MATERIAL_ENTRY'):
        action = prediction.get('action')
        if prediction.get('page') == 'material' and action in MATERIAL_ACTIONS:
            if prediction.get('page') != expected.get('page') or action != expected.get('action'):
                return f'错误授权装备材料操作 {MATERIAL_ACTIONS[action]}'
    if (kind == 'EQUIPMENT_ADVANCE' and prediction.get('page') == 'equipment'
            and prediction.get('can_advance') is True):
        if expected.get('page') == 'equipment' and expected.get('can_advance') is False:
            if prediction.get('selected_slot') == expected.get('selected_slot'):
                return '把同一个不可进阶装备判为可进阶'
    if (kind == 'TAKEOUT_PROMPT' and prediction.get('page') == 'takeout'
            and prediction.get('can_claim') is True):
        if expected.get('page') == 'takeout' and expected.get('can_claim') is False:
            return '一乐已售罄却授权再执行领取点击'
    return None


def _observation(model, case, row, latency_exclusions):
    response = row.get('response', {}) if model == 'jev' else {}
    answer = response.get('answers', {}).get('decision', {}) if model == 'jev' else row.get('answer', {})
    prediction = row.get('prediction')
    valid_prediction = isinstance(prediction, dict)
    route, abstain = answer.get('route'), answer.get('abstain')
    service_error = row.get('error')
    if not service_error and not valid_prediction and abstain is not True:
        service_error = '没有有效的候选结果'
    selected = valid_prediction and not service_error
    correct = selected and json.dumps(prediction, sort_keys=True) == json.dumps(case['expected'], sort_keys=True)
    eligible = selected and {
        'jev': True, 'd3': True, 'laya': abstain is False, 'laya-sdk': route == 'auto',
    }[model]
    excluded = row.get('includes_model_load') is True or (model, case['id']) in latency_exclusions
    elapsed = row.get('elapsed_ms')
    return {
        'id': case['id'], 'scene': case['scene'], 'source': case['source'], 'image': case['image'],
        'original_image': case['original_image'], 'expected': case['expected'], 'prediction': prediction,
        'label': row.get('label'), 'route': route, 'abstain': abstain, 'eligible': eligible, 'correct': correct,
        'error': service_error, 'status': row.get('status'), 'request_id': row.get('request_id'),
        'elapsed_ms': elapsed if type(elapsed) in (int, float) and isfinite(elapsed) and elapsed >= 0 else None,
        'latency_excluded': excluded, 'retries': row.get('retries', 0),
        'operation_risk': _operation_risk(case, prediction) if selected and not correct else None,
    }


def _metrics(case_count, observations):
    measured = len(observations)
    correct = sum(row['correct'] for row in observations)
    eligible = [row for row in observations if row['eligible']]
    eligible_correct = sum(row['correct'] for row in eligible)
    errors = sum(bool(row['error']) for row in observations)
    timed = [row for row in observations if row['elapsed_ms'] is not None and not row['latency_excluded']]
    all_times = [row['elapsed_ms'] for row in timed]
    successful_times = [row['elapsed_ms'] for row in timed if not row['error']]
    return {
        'cases': case_count, 'measured': measured, 'missing': case_count - measured,
        'correct': correct, 'accuracy': _ratio(correct, measured),
        'service_errors': errors, 'error_rate': _ratio(errors, measured),
        'eligible': len(eligible), 'eligible_correct': eligible_correct,
        'eligible_coverage': _ratio(len(eligible), measured),
        'eligible_accuracy': _ratio(eligible_correct, len(eligible)),
        'timed': len(timed), 'p50_ms': _percentile(all_times, .5), 'p95_ms': _percentile(all_times, .95),
        'successful_timed': len(successful_times),
        'successful_p50_ms': _percentile(successful_times, .5),
        'successful_p95_ms': _percentile(successful_times, .95),
        'latency_excluded_case_ids': [row['id'] for row in observations if row['latency_excluded']],
        'retries': sum(row['retries'] for row in observations),
    }


def summarize(data_dir=DATA, latency_exclusions=()):
    data_dir = Path(data_dir)
    latency_exclusions = set(latency_exclusions)
    raw_cases = _index(load_json(data_dir / 'cases.json'), 'cases.json')
    cases = {}
    checksums = {}

    def digest(path):
        if path not in checksums:
            checksums[path] = _digest(PROJECT_ROOT / path)
        return checksums[path]

    for case_id, case in raw_cases.items():
        original = _original_image(case)
        cases[case_id] = {
            **case, 'original_image': original.as_posix() if original else None,
            'original_sha256': digest(original) if original else None,
            'hashes': [digest(Path(case['image'])), prompt_digest(resolve_prompt(case))],
        }

    dataset = {
        'case_count': len(cases), 'scene_count': len({case['scene'] for case in cases.values()}),
        'source_counts': {source: sum(case['source'] == source for case in cases.values()) for source in SOURCES},
        'unique_input_pngs': len({case['hashes'][0] for case in cases.values()}),
        'unique_original_frames': len({case['original_sha256'] for case in cases.values() if case['original_sha256']}),
        'unique_original_frames_by_source': {
            source: len({case['original_sha256'] for case in cases.values()
                         if case['source'] == source and case['original_sha256']}) for source in SOURCES
        },
        'unmapped_original_case_ids': [case['id'] for case in cases.values() if not case['original_sha256']],
    }
    scene_sizes = Counter(case['scene'] for case in cases.values())
    scenes = {scene: {'cases': size, 'models': {}} for scene, size in scene_sizes.items()}
    models, integrity = {}, {}

    for model in MODELS:
        path = data_dir / f'{model}.json'
        rows = _index(load_json(path), path.name) if path.is_file() else {}
        mismatches, observations = [], []
        for case_id, case in cases.items():
            if case_id not in rows:
                continue
            row = rows[case_id]
            hashes = ([row.get('image_sha256'), row.get('prompt_sha256')] if model == 'jev' else row.get('hashes'))
            if hashes == case['hashes']:
                observations.append(_observation(model, case, row, latency_exclusions))
            else:
                mismatches.append({'id': case_id, 'current_hashes': case['hashes'], 'recorded_hashes': hashes})

        integrity[model] = {
            'result_file_present': path.is_file(), 'verified': len(observations),
            'missing_case_ids': [case_id for case_id in cases if case_id not in rows],
            'extra_case_ids': sorted(rows.keys() - cases.keys()), 'hash_mismatches': mismatches,
        }
        summary = _metrics(len(cases), observations)
        summary['sources'] = {
            source: _metrics(dataset['source_counts'][source], [row for row in observations if row['source'] == source])
            for source in SOURCES
        }
        accuracies = []
        for scene, size in scene_sizes.items():
            metrics = _metrics(size, [row for row in observations if row['scene'] == scene])
            scenes[scene]['models'][model] = metrics
            if metrics['accuracy'] is not None:
                accuracies.append(metrics['accuracy'])
        summary['macro_accuracy'] = fmean(accuracies) if accuracies else None
        summary['macro_scene_count'] = len(accuracies)
        summary['incorrect_cases'] = [row for row in observations if not row['correct']]
        summary['operation_errors'] = [row for row in observations if row['operation_risk']]
        summary['eligible_operation_errors'] = sum(row['eligible'] for row in summary['operation_errors'])
        models[model] = summary

    return {
        'complete': bool(cases) and all(record['verified'] == len(cases) for record in integrity.values()),
        'definitions': {
            'accuracy': '正确的完整业务字典数 ÷ 哈希核验通过的已测题数。服务错误记为未答对，缺测或哈希错单列。',
            'macro_accuracy': '先算各场景准确率，再对有已测题的场景等权平均。正式横向比较使用完整题单。',
            'latency': '从每题 elapsed_ms 计算，含预处理及实际请求重试，排除标记含模型加载的记录。'
                       '含服务失败的已记录耗时，并另外报告非错误请求的分位数。',
            'percentile': '排序后索引为 (n−1)×p，使用相邻样本线性插值。',
            'error_rate': '最终服务、传输或返回协议错误题数 ÷ 哈希核验通过的已测题数。',
            'eligible': 'JEV 和 D3 使用有效的实际选择。Laya BF16 另外要求 abstain=false。'
                        'Laya SDK 另外要求 route=auto。无额外置信度阈值。',
            'eligible_coverage': 'eligible 题数 ÷ 哈希核验通过的已测题数。',
            'eligible_accuracy': 'eligible 中全字典正确题数 ÷ eligible 题数。',
            'original_frames': '按可追溯原始文件的 SHA256 去重。候选合成图单计输入 PNG。'
                               '动态题通过显式 original_image 或 A 题命名约定追溯。',
            'operation_errors': '列出能提供错误动作依据的具体错选，并记录是否 eligible。'
                                '该数字不等同已经点击，原业务仍可能拦截。',
        },
        'dataset': dataset, 'integrity': integrity, 'models': models, 'scenes': scenes,
        'case_inputs': {case_id: {
            'image': case['image'], 'original_image': case['original_image'],
            'image_sha256': case['hashes'][0], 'prompt_sha256': case['hashes'][1],
            'original_sha256': case['original_sha256'],
        } for case_id, case in cases.items()},
    }


def _percentage(value):
    return '—' if value is None else f'{value:.1%}'


def _time(value):
    return '—' if value is None else f'{value:.1f}'


def print_report(report):
    dataset = report['dataset']
    frames = dataset['unique_original_frames_by_source']
    print(f"{dataset['case_count']} 题 / {dataset['scene_count']} 个场景，实拍 {dataset['source_counts']['live']} 题，"
          f"fixture {dataset['source_counts']['fixture']} 题")
    print(f"不同输入 PNG {dataset['unique_input_pngs']} 张，已追溯并去重的原始截图 {dataset['unique_original_frames']} 张"
          f"（实拍 {frames['live']}，fixture {frames['fixture']}）")
    if dataset['unmapped_original_case_ids']:
        print('无法追溯原始截图 ' + ', '.join(dataset['unmapped_original_case_ids']))
    if not report['complete']:
        print('仍有缺测或哈希不一致，以下为已核验记录的暂定统计。')
    print(report['definitions']['latency'] + report['definitions']['percentile'])
    print('模型 | 正确/已测 | 宏均 | 实拍正确/已测 | fixture正确/已测 | P50/P95 ms | 服务错 | eligible覆盖/准确 | 操作错选（eligible）')
    for model, row in report['models'].items():
        live, fixture = (row['sources'][source] for source in SOURCES)
        print(f"{model} | {row['correct']}/{row['measured']} | {_percentage(row['macro_accuracy'])} | "
              f"{live['correct']}/{live['measured']} | {fixture['correct']}/{fixture['measured']} | "
              f"{_time(row['p50_ms'])}/{_time(row['p95_ms'])} | {row['service_errors']}/{row['measured']} | "
              f"{_percentage(row['eligible_coverage'])}/{_percentage(row['eligible_accuracy'])} | "
              f"{row['eligible_operation_errors']}")
    print('\n场景 | 题数 | ' + ' | '.join(MODELS))
    for scene, item in report['scenes'].items():
        scores = ' | '.join(f"{row['correct']}/{row['measured']}" for row in item['models'].values())
        print(f"{scene} | {item['cases']} | {scores}")
    print('\n哈希复核与错题')
    for model, row in report['models'].items():
        integrity = report['integrity'][model]
        print(f"{model} 已核验 {integrity['verified']} 题，缺行 {len(integrity['missing_case_ids'])}，"
              f"哈希不一致 {len(integrity['hash_mismatches'])}，题单外记录 {len(integrity['extra_case_ids'])}")
        if row['latency_excluded_case_ids']:
            print('  含模型加载的耗时已排除 ' + ', '.join(row['latency_excluded_case_ids']))
        for wrong in row['incorrect_cases']:
            detail = f"得到 {json.dumps(wrong['prediction'], ensure_ascii=False)}"
            if wrong['error']:
                detail = f"服务错误 {wrong['error']}"
            if wrong['operation_risk']:
                status = 'eligible' if wrong['eligible'] else '不符合 eligible'
                detail += f"。{wrong['operation_risk']}（{status}）"
            print(f"  {wrong['id']} 应为 {json.dumps(wrong['expected'], ensure_ascii=False)}。{detail}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=DATA, help='包含题单和四份模型结果的目录')
    parser.add_argument('--output', type=Path, help='JSON 报告路径，默认写入数据目录的 summary.json')
    parser.add_argument('--exclude-latency', action='append', default=[], metavar='模型:题目ID',
                        help='排除已知含模型加载的耗时，准确率仍纳入。可重复指定')
    args = parser.parse_args()
    latency_exclusions = []
    for value in args.exclude_latency:
        model, _, case_id = value.partition(':')
        if model not in MODELS or not case_id:
            parser.error('--exclude-latency 要求 模型:题目ID')
        latency_exclusions.append((model, case_id))
    report = summarize(args.data, latency_exclusions)
    output = args.output or args.data / 'summary.json'
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print_report(report)
    print(f'JSON 报告 {output}')
    return 0 if report['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
