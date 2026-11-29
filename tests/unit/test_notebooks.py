"""Das Kaggle-Notebook ist gültig und nutzt denselben Code-Pfad wie lokal."""

from __future__ import annotations

import json
from pathlib import Path

NB_DIR = Path(__file__).resolve().parents[2] / "notebooks" / "kaggle"


def _source() -> str:
    nb = json.loads((NB_DIR / "ticket_generation.ipynb").read_text(encoding="utf-8"))
    assert nb["nbformat"] == 4
    return "\n".join("".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code")


def test_notebook_uses_kaggle_profile_and_local_vllm() -> None:
    src = _source()
    assert "git clone" in src and "gerrywalter-ai-engineering/ticketpilot.git" in src
    assert "--profile kaggle" in src
    assert "--host\", \"127.0.0.1\"" in src  # vLLM nur auf localhost
    assert "--tensor-parallel-size\", \"2\"" in src and "\"--dtype\", \"half\"" in src
    assert "vllm==" in src  # Version gepinnt
    assert "transformers>=4.45.2,<4.48" in src  # sonst bricht der Tokenizer (Lauf 2026-11-30)
    # Kaggle nutzt Python 3.13, vLLM bekommt eine eigene 3.12-Umgebung und wird sofort geprüft.
    assert "--python 3.12" in src and "[VLLM_PY, \"-m\", \"vllm.entrypoints" in src
    assert "vLLM-Installation fehlgeschlagen" in src
    assert "sys.executable, \"-m\", \"vllm" not in src
    assert "/kaggle/working/history.jsonl" in src


def test_kernel_metadata_is_private_with_gpu() -> None:
    meta = json.loads((NB_DIR / "kernel-metadata.json").read_text(encoding="utf-8"))
    assert meta["is_private"] is True
    assert meta["enable_gpu"] is True and meta["enable_internet"] is True
    assert meta["code_file"] == "ticket_generation.ipynb"
