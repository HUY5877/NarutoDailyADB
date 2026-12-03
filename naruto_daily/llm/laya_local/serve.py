"""用 Laya 的 Vega 视觉后端在本机回放项目的截图选择题。"""

import base64
import json
import os
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
from pathlib import Path
from time import perf_counter

from PIL import Image


MODELS = Path(__file__).resolve().parent / '.data' / 'models'
ADDRESS = ('127.0.0.1', 18765)


def unpack(payload):
    text, part = payload['state']
    url = part['image_url']['url']
    if not isinstance(text, str) or part['type'] != 'image_url' or not url.startswith('data:image/png;base64,'):
        raise ValueError('state 需包含场景说明和内嵌 PNG 截图')
    questions = payload['questions']
    if not questions or any(q['type'] != 'choice' or not q['criteria'] for q in questions.values()):
        raise ValueError('需要带候选项的选择题')
    data = base64.b64decode(url.split(',', 1)[1], validate=True)
    with Image.open(BytesIO(data), formats=['PNG']) as image:
        return text, questions, image.convert('RGB')


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, body):
        data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/health':
            self.send_json(200, self.server.stats)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != '/v1/systemone':
            self.send_error(404)
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 24 * 1024 * 1024:
                raise ValueError('请求大小超过限制或为空')
            text, questions, image = unpack(json.loads(self.rfile.read(size)))
        except (KeyError, ValueError, TypeError, AttributeError, OSError) as error:
            self.send_json(400, {'error': str(error)})
            return
        try:
            result = self.server.decide(text, questions, image)
        except Exception as error:
            traceback.print_exc()
            self.send_json(500, {'error': str(error)})
            return
        self.send_json(200, result)


def main():
    os.environ['HF_HUB_OFFLINE'] = '1'
    import torch
    from vegaml._vision import VegaVision

    if not torch.cuda.is_available():
        raise RuntimeError('当前 Python 环境中的 PyTorch 无法使用 CUDA')
    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    with HTTPServer(ADDRESS, Handler) as server:
        started = perf_counter()
        vision = VegaVision(str(MODELS / 'vega-U'), str(MODELS / 'Qwen3.5-0.8B'),
                            device='cuda', dtype=dtype)
        torch.cuda.synchronize()
        server.stats = {
            'gpu': torch.cuda.get_device_name(), 'dtype': str(dtype),
            'load_seconds': round(perf_counter() - started, 2),
            'loaded_mib': round(torch.cuda.memory_allocated() / 2**20),
            'peak_allocated_mib': 0, 'peak_reserved_mib': 0, 'requests': 0,
        }

        @torch.inference_mode()
        def decide(text, questions, image):
            start = perf_counter()
            # 此入口同时读取截图与原题的长场景说明，只加载一份视觉基座。
            out = vision.decide_image_text(text, questions, image)
            torch.cuda.synchronize()
            stats = server.stats
            stats['last_inference_ms'] = round((perf_counter() - start) * 1000, 1)
            stats['peak_allocated_mib'] = round(torch.cuda.max_memory_allocated() / 2**20)
            stats['peak_reserved_mib'] = round(torch.cuda.max_memory_reserved() / 2**20)
            stats['requests'] += 1
            out['usage'] = {'input_tokens': out['n_tokens'], 'output_tokens': 0}
            return out

        server.decide = decide
        torch.cuda.reset_peak_memory_stats()
        print(json.dumps(server.stats, ensure_ascii=False), flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
