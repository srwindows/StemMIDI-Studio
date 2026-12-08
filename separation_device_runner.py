"""StemMIDI Studio: CPU-only process entry for audio-separator 0.22.

audio-separator's CLI exposes no --device flag. GPU selection is automatic.
This worker runs in the *separate IA Python*, forces PyTorch and ONNX Runtime
to report CPU before their inference classes load, and then invokes the same
built-in or external worker as the normal app. No model or project is modified.
"""
from __future__ import annotations

import os
import sys


def force_cpu():
    # CUDA/HIP/ROCm devices become invisible to the process only.
    for name in ("CUDA_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES",
                 "ROCR_VISIBLE_DEVICES", "GPU_DEVICE_ORDINAL"):
        os.environ[name] = "-1"
    os.environ["PYTORCH_ENABLE_MPS_FALLBACK"] = "1"
    # The stock audio-separator launcher adds the bundled FFmpeg to PATH.
    # Running via Python (to force CPU) must preserve that exact setup.
    from pathlib import Path
    exe=Path(sys.executable)
    for root in (exe.parents[3],exe.parents[4]/"Resources"):
        tools=root/"vendor/native/bin"
        if (tools/"ffmpeg").is_file():
            os.environ["PATH"]=str(tools)+os.pathsep+os.environ.get("PATH","")
            break
    import torch
    torch.cuda.is_available = lambda: False
    # MPS is present on Apple Silicon; explicitly disable it when CPU is
    # selected, instead of silently choosing Apple GPU.
    if hasattr(torch.backends, "mps"):
        torch.backends.mps.is_available = lambda: False
    torch.set_num_threads(max(1, min(8, os.cpu_count() or 4)))
    try:
        import onnxruntime as ort
        ort.get_available_providers = lambda: ["CPUExecutionProvider"]
    except ImportError:
        pass
    print("StemMIDI IA: modo CPU confirmado; GPU CUDA/MPS desactivadas",
          flush=True)


def main(args=None):
    args = list(sys.argv[1:] if args is None else args)
    if not args or args[0] not in ("builtin", "external"):
        raise SystemExit("Uso: separation_device_runner.py builtin|external [args]")
    backend = args.pop(0)
    force_cpu()
    # audio-separator.utils.cli.main() parses sys.argv directly.
    sys.argv = ["audio-separator", *args]
    if backend == "external":
        # This module shares the Resources/workers directory.
        from external_model_runner import main as run
    else:
        from audio_separator.utils.cli import main as run
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
