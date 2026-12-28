"""Local encoder and reranker shared by the Gateway and Merchant baselines.

Both papers retrieve with a small embedding model; Merchant also judges hits
with a reranker. Merchant names its models (Appendix A: Qwen3-Embedding-0.6B,
Qwen3-Reranker-0.6B, fp16 on Apple Silicon MPS). The Gateway paper says only
"a pretrained encoder", so it uses the same embedding model.

The models are loaded once per process, from the local Hugging Face cache
only: an experiment never reaches the network for them.
"""
import os
import threading

EMBEDDING_MODEL = os.environ.get("RW_EMBEDDING_MODEL", "Qwen/Qwen3-Embedding-0.6B")
RERANKER_MODEL = os.environ.get("RW_RERANKER_MODEL", "Qwen/Qwen3-Reranker-0.6B")

_lock = threading.Lock()
_loaded = {}


def device():
    import torch
    if os.environ.get("RW_MODEL_DEVICE"):
        return os.environ["RW_MODEL_DEVICE"]
    return "mps" if torch.backends.mps.is_available() else "cpu"


def _dtype():
    import torch
    return torch.float16 if device() == "mps" else torch.float32


class Embedder:
    """Unit-length sentence embeddings, so a dot product is the cosine."""

    def __init__(self):
        from sentence_transformers import SentenceTransformer
        self.model = SentenceTransformer(
            EMBEDDING_MODEL, device=device(), local_files_only=True,
            model_kwargs={"torch_dtype": _dtype()})

    def encode(self, texts, instruction=None):
        import numpy as np
        prompt = f"Instruct: {instruction}\nQuery:" if instruction else None
        vectors = self.model.encode(list(texts), prompt=prompt, normalize_embeddings=True,
                                    convert_to_numpy=True, show_progress_bar=False)
        return np.asarray(vectors, dtype="float32")


class Reranker:
    """Qwen3-Reranker: P("yes") that the document meets the query, per its model card."""

    PREFIX = ("<|im_start|>system\nJudge whether the Document meets the requirements "
              "based on the Query and the Instruct provided. Note that the answer can "
              "only be \"yes\" or \"no\".<|im_end|>\n<|im_start|>user\n")
    SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"

    def __init__(self):
        from transformers import AutoModelForCausalLM, AutoTokenizer
        self.tokenizer = AutoTokenizer.from_pretrained(
            RERANKER_MODEL, padding_side="left", local_files_only=True)
        self.model = AutoModelForCausalLM.from_pretrained(
            RERANKER_MODEL, dtype=_dtype(), local_files_only=True).to(device()).eval()
        self.yes = self.tokenizer.convert_tokens_to_ids("yes")
        self.no = self.tokenizer.convert_tokens_to_ids("no")

    def scores(self, instruction, query, documents):
        import torch
        if not documents:
            return []
        texts = [self.PREFIX + f"<Instruct>: {instruction}\n<Query>: {query}\n"
                 f"<Document>: {document}" + self.SUFFIX for document in documents]
        batch = self.tokenizer(texts, padding=True, truncation=True, max_length=4096,
                               return_tensors="pt").to(device())
        with torch.no_grad():
            logits = self.model(**batch).logits[:, -1, :]
        pair = torch.stack([logits[:, self.no], logits[:, self.yes]], dim=1).float()
        return torch.softmax(pair, dim=1)[:, 1].tolist()


def _get(name, factory):
    with _lock:
        if name not in _loaded:
            _loaded[name] = factory()
        return _loaded[name]


def embedder():
    return _get("embedder", Embedder)


def reranker():
    return _get("reranker", Reranker)
