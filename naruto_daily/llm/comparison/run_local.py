"""用同一份 JEV 题单串行测本地模型。从原始输入 PNG 开始计时。"""
import argparse
import base64
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path

from PIL import Image

from naruto_daily.common.environment import PROJECT_ROOT
from naruto_daily.llm import prompt_jev
from naruto_daily.llm.comparison.images import prepare_image
from naruto_daily.llm.laya_local.serve import MODELS
from .cases import DATA, load_json, prompt_digest, resolve_prompt


def rpc(port, method, path, body=None):
    conn = HTTPConnection('127.0.0.1', port, timeout=180)
    try:
        conn.request(method, path, body, {'Content-Type': 'application/json'} if body else {})
        response = conn.getresponse()
        result = json.loads(response.read())
        if response.status != 200:
            raise RuntimeError(f'HTTP {response.status}: {result.get("error")}')
        return result
    finally:
        conn.close()


@contextmanager
def http_backend(name):
    module, port = ('d3_nano', 18766) if name == 'd3' else ('laya_local', 18765)
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', port))
    with (DATA / f'{name}-server.log').open('ab') as log:
        cmd = [sys.executable, '-u', '-m', f'naruto_daily.llm.{module}.serve']
        with subprocess.Popen(cmd, cwd=PROJECT_ROOT, stdout=log, stderr=log) as child:
            try:
                for _ in range(90):
                    if child.poll() is not None:
                        raise RuntimeError(f'{module} 启动失败，请检查服务日志')
                    try:
                        health = rpc(port, 'GET', '/health')
                        break
                    except OSError:
                        time.sleep(1)
                else:
                    raise TimeoutError(f'{module} 启动超时')

                def predict(image, state, questions):
                    url = 'data:image/png;base64,' + base64.b64encode(image).decode('ascii')
                    payload = {'model': health.get('model', 'laya'), 'questions': questions,
                               'state': [state, {'type': 'image_url', 'image_url': {'url': url}}]}
                    raw = rpc(port, 'POST', '/v1/systemone', json.dumps(payload, ensure_ascii=False).encode())
                    return raw['answers']['decision'], raw.get('metrics', {}).get('cuda')

                yield predict, health
                health.update(rpc(port, 'GET', '/health'))
            finally:
                # Windows 的 venv 启动器会再启动一个 Python 进程。
                import psutil
                if child.poll() is None:
                    descendants = psutil.Process(child.pid).children(recursive=True)
                    for worker in descendants:
                        worker.terminate()
                    psutil.wait_procs(descendants, timeout=8)
                child.terminate()


@contextmanager
def sdk_backend():
    import laya
    import torch

    t = time.perf_counter()
    agent = laya.Agent(vegaml=str(MODELS/'vega-U'), backbone=str(MODELS/'Qwen3.5-0.8B'), device='cuda')
    health = {'init_seconds': time.perf_counter()-t, 'gpu': torch.cuda.get_device_name()}

    def predict(image, state, questions):
        questions['decision']['instructions'] = state + '\n' + questions['decision']['instructions']
        with Image.open(BytesIO(image)) as frame:
            output = agent.predict(image=frame.convert('RGB'), questions=questions)
        torch.cuda.synchronize()
        health['peak_allocated_mib'] = round(torch.cuda.max_memory_allocated()/2**20, 1)
        health['peak_reserved_mib'] = round(torch.cuda.max_memory_reserved()/2**20, 1)
        return output['answers']['decision'], None

    yield predict, health


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('model', choices=('d3', 'laya', 'laya-sdk'))
    parser.add_argument('--output', type=Path, help='独立复测的结果路径，默认保存到 .data')
    args = parser.parse_args()
    os.environ['HF_HUB_OFFLINE'] = '1'
    cases = load_json(DATA/'cases.json')
    path = args.output or DATA/f'{args.model}.json'
    cache = {r['id']: r for r in load_json(path)} if path.exists() else {}
    ids = {case['id'] for case in cases}
    cache = {cid: row for cid, row in cache.items() if cid in ids}
    backend = sdk_backend() if args.model == 'laya-sdk' else http_backend(args.model)
    with backend as (predict, health):
        first_call = True
        for case in cases:
            cid = case['id']
            raw = (PROJECT_ROOT / case['image']).read_bytes()
            prompt = resolve_prompt(case)
            hashes = [hashlib.sha256(raw).hexdigest(), prompt_digest(prompt)]
            if cid in cache and cache[cid].get('hashes') == hashes:
                continue
            row = {'id': cid, 'hashes': hashes, 'prediction': None, 'error': None}
            if args.model == 'laya-sdk':
                row['includes_model_load'] = first_call
            first_call = False
            t = time.perf_counter()
            try:
                image = prepare_image(raw)
                state = prompt_jev.CHOICE_STATE_PREFIX + str(prompt)
                questions = {'decision': {'type':'choice', 'instructions': prompt_jev.CHOICE_INSTRUCTIONS,
                                          'criteria': dict.fromkeys(prompt.choices)}}
                answer, cuda = predict(image, state, questions)
                row.update(label=answer['choice'], prediction=prompt.choices[answer['choice']], answer=answer)
                if cuda is not None:
                    row['cuda'] = cuda
            except (OSError, ValueError, RuntimeError, KeyError) as exc:
                row['error'] = f'{type(exc).__name__}: {exc}'
            row['elapsed_ms'] = round((time.perf_counter()-t)*1000, 2)
            cache[cid] = row
            tmp = path.with_suffix('.tmp')
            tmp.write_text(json.dumps(list(cache.values()), ensure_ascii=False, indent=2), encoding='utf8')
            tmp.replace(path)
            print(cid, row['elapsed_ms'], row['error'] or '', flush=True)
    path.with_name(path.stem+'-health.json').write_text(json.dumps(health, ensure_ascii=False, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()
