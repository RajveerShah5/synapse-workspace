"""Pinned local sentence encoder. Only setup downloads weights."""

import os
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

ROOT = Path(
    os.environ.get("SYNAPSE_MODELS")
    or (Path(__file__).resolve().parents[2] / ".local/models")
)
MODEL = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
FILES = {
    "onnx/model.onnx": "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
}


def setup(download=False):
    ROOT.mkdir(parents=True, exist_ok=True)
    for name, expected in FILES.items():
        path = ROOT / Path(name).name
        if download and not path.exists():
            url = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}"
            with (
                urlopen(url, timeout=120) as response,
                NamedTemporaryFile(dir=ROOT, delete=False) as tmp,
            ):
                tmp.write(response.read())
            candidate = Path(tmp.name)
            if sha256(candidate.read_bytes()).hexdigest() != expected:
                candidate.unlink()
                raise ValueError("Unexpected model download")
            candidate.replace(path)
        if not path.exists() or sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Missing or incorrect model file: {path.name}")


@lru_cache(maxsize=1)
def encoder():
    import onnxruntime as ort
    from tokenizers import Tokenizer

    ort.disable_telemetry_events()
    setup()
    tokenizer = Tokenizer.from_file(str(ROOT / "tokenizer.json"))
    tokenizer.no_padding()
    tokenizer.enable_truncation(max_length=256)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    return tokenizer, ort.InferenceSession(
        str(ROOT / "model.onnx"), options, providers=["CPUExecutionProvider"]
    )


def vector(value: str) -> str:
    import numpy as np

    tok, session = encoder()
    encoded = tok.encode(value)
    ids = np.array([encoded.ids], dtype=np.int64)
    tokens = session.run(
        None,
        {
            "input_ids": ids,
            "attention_mask": np.ones_like(ids),
            "token_type_ids": np.zeros_like(ids),
        },
    )[0]
    mean = tokens[0].mean(axis=0)
    return str((mean / np.linalg.norm(mean)).tolist())


if __name__ == "__main__":
    setup(download=True)
