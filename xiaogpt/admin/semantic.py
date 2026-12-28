"""Optional local BGE sentence vectors. Only the explicit installer downloads files."""

import asyncio
import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

REVISION = "fcecc3c5fef6becfa2b2bdda15c1c938857be534"
REPO = f"https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/{REVISION}"
ARTIFACTS = {
    "onnx/model_quantized.onnx": "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc",
    "tokenizer.json": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
}
FOLDER = "bge-small-zh-v1.5"
BATCH_SIZE = 8


def valid(path, expected):
    if not path.is_file():
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == expected


def install(folder):
    folder.mkdir(exist_ok=True, mode=0o700)
    for remote, digest in ARTIFACTS.items():
        path = folder / Path(remote).name
        if valid(path, digest):
            continue
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            staged = Path(tmp) / path.name
            subprocess.run(
                [
                    "/usr/bin/curl",
                    "-q",
                    "-fsSL",
                    "--max-time",
                    "180",
                    "--proto",
                    "=https",
                    f"{REPO}/{remote}",
                    "-o",
                    staged,
                ],
                check=True,
            )
            if not valid(staged, digest):
                raise SystemExit("中文检索模型校验失败，未使用该文件")
            os.replace(staged, path)
    Encoder(folder).encode("本地语义检索测试")
    print("中文语义检索模型已通过本机测试")


class Encoder:
    def __init__(self, folder):
        if not all(
            valid(folder / Path(name).name, digest)
            for name, digest in ARTIFACTS.items()
        ):
            raise ValueError("Invalid local model files")
        import onnxruntime as ort
        from tokenizers import Tokenizer

        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.model = ort.InferenceSession(
            str(folder / "model_quantized.onnx"),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json")).compile()

    def encode(self, text):
        import numpy as np

        ids = self.tokenizer.encode(text[:512]).ids
        # Preserve the final separator while bounding inference cost.
        ids = np.array([ids[:-1][:255] + ids[-1:]], dtype=np.int64)
        inputs = {
            "input_ids": ids,
            "attention_mask": np.ones_like(ids),
            "token_type_ids": np.zeros_like(ids),
        }
        vector = self.model.run(["last_hidden_state"], inputs)[0][0, 0, :]
        length = np.linalg.norm(vector)
        if not np.isfinite(length) or not length:
            raise ValueError("Invalid embedding")
        return vector / length


class SemanticIndex:
    def __init__(self):
        self.state = "missing"
        self.encoder = None
        self.vectors = {}
        self.lock = asyncio.Lock()

    async def load(self, folder):
        if not folder.is_dir():
            return
        self.state = "loading"
        try:
            self.encoder = await asyncio.to_thread(Encoder, folder)
            self.state = "ready"
        except Exception:
            self.state = "failed"

    def invalidate(self):
        # Drop all vectors on a notebook revision. Do not retain questions or text.
        self.vectors = {}

    def _batch(self, rows):
        return {key: self.encoder.encode(text) for key, text in rows}

    async def scores(self, notes, query):
        if not notes or self.state != "ready" or len(query.strip()) < 2:
            return {}
        cache = self.vectors
        try:
            async with asyncio.timeout(0.4), self.lock:
                if cache is not self.vectors:
                    return {}
                # Keep completed batches when a large notebook exceeds one turn's
                # time budget. Only publish them to the matching revision.
                missing = [(n["id"], n["text"]) for n in notes if n["id"] not in cache]
                for i in range(0, len(missing), BATCH_SIZE):
                    vectors = await asyncio.to_thread(
                        self._batch, missing[i : i + BATCH_SIZE]
                    )
                    if cache is not self.vectors:
                        return {}
                    cache.update(vectors)
                vector = await asyncio.to_thread(self.encoder.encode, query)
                if cache is not self.vectors:
                    return {}
                return {n["id"]: float(cache[n["id"]] @ vector) for n in notes}
        except TimeoutError:
            return {}
        except Exception:
            self.state = "failed"
            self.invalidate()
            return {}


if __name__ == "__main__":
    install(Path.cwd() / FOLDER)
