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
    assert "gerrywalter-ai-engineering/ticketpilot.git" in src
    assert '"--profile", "kaggle"' in src
    assert '"--host", "127.0.0.1"' in src  # vLLM nur auf localhost
    assert '"--tensor-parallel-size", "2"' in src and '"--dtype", "half"' in src
    assert "/kaggle/working/history.jsonl" in src


def test_notebook_install_lessons_are_kept() -> None:
    src = _source()
    # Kaggle nutzt Python 3.13: vLLM in eigener 3.12-Umgebung, sofort geprüft
    assert "--python 3.12" in src and "vLLM-Installation fehlgeschlagen" in src
    # transformers mitpinnen, sonst bricht der Tokenizer (Lauf 2026-11-30)
    assert '"vllm==0.6.6.post1" "transformers>=4.45.2,<4.48"' in src
    # Arbeitsdateien in /tmp, damit die Ausgabe klein bleibt (Download wurde sonst gedrosselt)
    assert 'WORK = "/tmp/tp"' in src and "git clone" in src and "{REPO}" in src
    # Bei Fehlern das vLLM-Log in die Notebook-Ausgabe schreiben
    assert "vllm_log_tail" in src


def test_kernel_metadata_is_private_with_gpu() -> None:
    meta = json.loads((NB_DIR / "kernel-metadata.json").read_text(encoding="utf-8"))
    assert meta["is_private"] is True
    assert meta["enable_gpu"] is True and meta["enable_internet"] is True
    assert meta["code_file"] == "ticket_generation.ipynb"


def test_committed_notebooks_match_the_build_script() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("kaggle_build", NB_DIR / "build.py")
    assert spec and spec.loader
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    for path, make in build.TARGETS.items():
        assert path.read_text(encoding="utf-8") == build.render(make()), (
            f"{path.name} veraltet: uv run python notebooks/kaggle/build.py")


def test_agent_eval_notebook_runs_the_harness_on_kaggle() -> None:
    nb = json.loads((NB_DIR / "agent_eval" / "agent_eval.ipynb").read_text(encoding="utf-8"))
    src = "\n".join("".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code")
    assert '"evals.run", "--agent", "llm", "--profile", "kaggle"' in src
    assert '"--max-model-len", "8192"' in src and "/kaggle/working/results" in src
    assert 'tp("evals.judge", "--report"' in src  # Judge läuft im Anschluss an die Eval
    meta = json.loads((NB_DIR / "agent_eval" / "kernel-metadata.json").read_text(encoding="utf-8"))
    assert meta["is_private"] and meta["enable_gpu"] and meta["code_file"] == "agent_eval.ipynb"
