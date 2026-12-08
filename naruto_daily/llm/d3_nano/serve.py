"""在回环地址提供官方 d3-nano 截图选择接口。"""

import hashlib
import json
import os
from http.server import HTTPServer
from pathlib import Path
from time import perf_counter

from naruto_daily.llm.laya_local.serve import Handler


ADDRESS = ('127.0.0.1', 18766)
DEVICE = 'cuda:0'
MODEL_ID = 'vllm-sr/d3-nano'
MODEL_DIR = Path(__file__).resolve().parent / '.data' / 'model'
REVISION = '8198c9f763b046605b2f4827b4999971fa2c92c4'
MANIFEST_SHA256 = 'db2139c5b5b7060f8f95150ec70ca2fe7e69e6bf4249e5766df5388bf35977f2'


def _cuda_memory(cuda):
    return {
        'allocated_mib': round(cuda.memory_allocated(DEVICE) / 2**20, 1),
        'reserved_mib': round(cuda.memory_reserved(DEVICE) / 2**20, 1),
        'peak_allocated_mib': round(cuda.max_memory_allocated(DEVICE) / 2**20, 1),
        'peak_reserved_mib': round(cuda.max_memory_reserved(DEVICE) / 2**20, 1),
    }


def _make_decider(model, cuda, stats):
    def decide(text, questions, image):
        cuda.synchronize(DEVICE)
        cuda.reset_peak_memory_stats(DEVICE)
        started = perf_counter()
        result = model.system_one(state=text, questions=questions, images=[image])
        cuda.synchronize(DEVICE)
        metrics = {'inference_ms': round((perf_counter() - started) * 1000, 2),
                   'cuda': _cuda_memory(cuda)}
        stats['requests'] += 1
        stats['last_request'] = metrics
        return {**result, 'metrics': metrics}

    return decide


def main():
    manifest = MODEL_DIR / 'MODEL_MANIFEST.json'
    if not manifest.is_file() or hashlib.sha256(manifest.read_bytes()).hexdigest() != MANIFEST_SHA256:
        raise RuntimeError(f'请将 {MODEL_ID}@{REVISION} 的完整快照放入 {MODEL_DIR}')
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['HF_MODULES_CACHE'] = str(MODEL_DIR.parent / 'hf-modules')
    import torch
    from transformers import AutoModel

    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported(including_emulation=False):
        raise RuntimeError('本地 d3-nano 需要原生支持 BF16 的 CUDA 设备')

    with HTTPServer(ADDRESS, Handler) as server:
        torch.cuda.synchronize(DEVICE)
        torch.cuda.reset_peak_memory_stats(DEVICE)
        started = perf_counter()
        model = AutoModel.from_pretrained(
            str(MODEL_DIR), trust_remote_code=True, local_files_only=True,
            device=DEVICE, dtype=torch.bfloat16, batch_size=1, verify='fast',
        )
        torch.cuda.synchronize(DEVICE)
        if model.runtime.processor is None:
            raise RuntimeError(f'快照未启用视觉塔（{model.runtime.image_unavailable}）')
        server.stats = {
            'model': MODEL_ID, 'revision': REVISION, 'gpu': torch.cuda.get_device_name(DEVICE),
            'device': DEVICE, 'backbone_dtype': 'bfloat16', 'readout_dtype': model.runtime.readout_dtype,
            'batch_size': 1, 'fast_path': model.runtime.fast is not None,
            'fast_path_skip_reason': model.runtime.fast_skipped,
            'load_ms': round((perf_counter() - started) * 1000, 2),
            'load_cuda': _cuda_memory(torch.cuda), 'requests': 0,
        }
        server.decide = torch.inference_mode()(_make_decider(model, torch.cuda, server.stats))
        print(json.dumps(server.stats, ensure_ascii=False), flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
