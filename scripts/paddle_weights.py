"""Explicit setup for optional PP-OCRv6 medium. No downloads during upload."""

from hashlib import sha256
from urllib.request import urlopen
from app.config import PP_DIR

PP_DIR.mkdir(parents=True, exist_ok=True)
for task, digest in {
    "det": "92078b7355007ccfffcd4c8cd441a3afd4538904d06881b29a155e1e679907c2",
    "rec": "eef444829dbbe18d7fea59a3f6eb75647518d2b3a9568d27c92e42940204894b",
}.items():
    url = f"https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv6/{task}/PP-OCRv6_{task}_medium.onnx"
    dest = PP_DIR / (task + ".onnx")
    if dest.exists() and sha256(dest.read_bytes()).hexdigest() == digest:
        continue
    with urlopen(url, timeout=120) as f:
        content = f.read()
    if sha256(content).hexdigest() != digest:
        raise RuntimeError("Unexpected model digest")
    dest.write_bytes(content)
