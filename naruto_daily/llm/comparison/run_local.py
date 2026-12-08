"""用日常任务的网关、提示词和截图处理验证当前样例。"""
import argparse
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter

from naruto_daily.common.execution import MODEL_REQUEST_TIMEOUT_SECONDS
from naruto_daily.common.main_screen import button_candidates
from naruto_daily.common.visual import _decode_png
from naruto_daily.llm.client import MultimodalClient
from naruto_daily.llm.comparison.cases import CASES, LOCAL_CASES
from naruto_daily.llm.diagnostics import model_request_context
from naruto_daily.llm.transport import MultimodalError


def evaluate(client, case):
    png = case.image.read_bytes()
    if case.scene == 'main_home':
        png, _ = button_candidates(_decode_png(png), 'home')
    started = perf_counter()
    prediction, error = None, None
    try:
        with model_request_context(case.scene):
            prediction = client.complete_json(png, case.prompt, timeout_seconds=MODEL_REQUEST_TIMEOUT_SECONDS)
    except MultimodalError as exc:
        error = str(exc)
    # JSON 布尔值与数字必须区分，例如菜单展开不能用 1 代替 true。
    correct = json.dumps(prediction, sort_keys=True) == json.dumps(case.expected, sort_keys=True)
    return dict(id=case.id, scene=case.scene, image=case.image.name,
                expected=case.expected, prediction=prediction, error=error,
                correct=correct, elapsed_ms=round((perf_counter() - started) * 1000))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('backend', choices=['gateway'], help='通过当前日常网关发送测试截图')
    parser.add_argument('--output', type=Path, help='结果文件，默认写入 .data/gateway.json')
    args = parser.parse_args()
    output = args.output or Path(__file__).with_name('.data') / 'gateway.json'
    client = MultimodalClient({'timeout_seconds': MODEL_REQUEST_TIMEOUT_SECONDS})
    models = sorted({channel.model for channel in client.gateway.channels})
    print('本次网关配置的模型：' + '、'.join(models), flush=True)
    cases = list(CASES)
    skipped = []
    for case in LOCAL_CASES:
        if case.image.is_file():
            cases.append(case)
        else:
            skipped.append(case.id)
    if skipped:
        print('本机缺少截图，跳过以下题目：' + '、'.join(skipped), flush=True)
    results = []
    for case in cases:
        row = evaluate(client, case)
        results.append(row)
        status = '正确' if row['correct'] else row['error'] or f"误判 {row['prediction']}"
        print(f"{case.id}  {status}", flush=True)
    correct = sum(row['correct'] for row in results)
    errors = sum(row['error'] is not None for row in results)
    report = dict(models=models, total=len(results), correct=correct, errors=errors,
                  skipped=skipped, results=results)
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=output.parent, delete=False) as pending:
        json.dump(report, pending, ensure_ascii=False, indent=2)
        pending.write('\n')
    Path(pending.name).replace(output)
    print(f'答对 {correct}/{len(results)}，请求出错 {errors} 次。结果已保存至 {output}')
    return 0 if correct == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
