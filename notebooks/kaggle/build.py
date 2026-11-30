"""Baut die Kaggle-Notebooks aus gemeinsamen Bausteinen.

    uv run python notebooks/kaggle/build.py

Die Installations-Fixes (Python 3.12 für vLLM, transformers mitgepinnt, Arbeitsdateien in /tmp,
vLLM-Log bei Fehlern) stehen nur hier. tests/unit/test_notebooks.py prüft, dass die
eingecheckten Notebooks genau dem entsprechen, was dieses Skript erzeugt.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
MODEL = "Qwen/Qwen2.5-14B-Instruct-AWQ"


def md(text: str) -> dict[str, Any]:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}


def code(text: str) -> dict[str, Any]:
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
            "source": text.strip("\n").splitlines(keepends=True)}


def setup_cells(*, max_model_len: int) -> list[dict[str, Any]]:
    return [
        md("## 1. Umgebung prüfen"),
        code("""
import json
import os
import subprocess
import sys
import time
import urllib.request

print(sys.version)
print(subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv"],
                     capture_output=True, text=True).stdout)
gpus = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True).stdout.strip().splitlines()
assert len(gpus) >= 2, f"Erwartet 2 GPUs (Accelerator: GPU T4 x2), gefunden: {gpus}"

WORK = "/tmp/tp"                      # Arbeitsdateien, nicht in der Ausgabe
OUT = "/kaggle/working/history.jsonl"
VLLM_LOG = "/kaggle/working/vllm.log"
os.makedirs(WORK, exist_ok=True)


def vllm_log_tail(n=60):
    try:
        return "".join(open(VLLM_LOG, encoding="utf-8", errors="replace").readlines()[-n:])
    except FileNotFoundError:
        return "(kein vllm.log)"
"""),
        md("""
## 2. vLLM und TicketPilot installieren

Kaggle nutzt Python 3.13, dafür gibt es die vLLM-Abhängigkeiten nicht. vLLM bekommt deshalb eine eigene
**Python-3.12-Umgebung**, `transformers` wird mitgepinnt (sonst bricht der Tokenizer mit torch 2.5).
"""),
        code("""
VLLM_PY = f"{WORK}/vllm-env/bin/python"
!pip install -q uv
!uv venv -q {WORK}/vllm-env --python 3.12
!uv pip install -q --python {VLLM_PY} "vllm==0.6.6.post1" "transformers>=4.45.2,<4.48"
check = subprocess.run([VLLM_PY, "-c", "import vllm, torch, transformers; print(vllm.__version__, transformers.__version__, torch.__version__, torch.cuda.is_available())"],
                       capture_output=True, text=True)
print(check.stdout, check.stderr[-2000:])
assert check.returncode == 0 and check.stdout.strip().endswith("True"), "vLLM-Installation fehlgeschlagen"

REPO = f"{WORK}/ticketpilot"
!rm -rf {REPO} && git clone -q --depth 1 https://github.com/gerrywalter-ai-engineering/ticketpilot.git {REPO}
!cd {REPO} && git log --oneline -1 && uv sync -q --no-dev --python 3.11
"""),
        md("## 3. vLLM-Server starten (localhost:8000)"),
        code(f'''
MODEL = "{MODEL}"
log = open(VLLM_LOG, "w")
server = subprocess.Popen(
    [VLLM_PY, "-m", "vllm.entrypoints.openai.api_server",
     "--model", MODEL,
     "--tensor-parallel-size", "2",      # beide T4
     "--dtype", "half",                  # T4 kann kein bfloat16
     "--max-model-len", "{max_model_len}",
     "--enforce-eager",                  # keine CUDA-Graphen: weniger Speicher, stabiler auf T4
     "--disable-custom-all-reduce",      # T4 haben kein NVLink/P2P
     "--gpu-memory-utilization", "0.90",
     "--host", "127.0.0.1", "--port", "8000"],
    stdout=log, stderr=subprocess.STDOUT,
    env={{**os.environ, "VLLM_WORKER_MULTIPROC_METHOD": "spawn"}},
)
for i in range(120):
    if server.poll() is not None:
        log.flush(); print(vllm_log_tail(80))
        raise RuntimeError("vLLM ist beendet (Ende von vllm.log steht oben)")
    try:
        urllib.request.urlopen("http://127.0.0.1:8000/v1/models", timeout=2)
        print(f"vLLM bereit nach ca. {{i * 10}} s")
        break
    except Exception:
        time.sleep(10)
else:
    raise TimeoutError("vLLM nach 20 Minuten nicht bereit")
'''),
        md("## 4. Hilfsfunktion: TicketPilot-Befehle ausführen, bei Fehler vLLM-Log zeigen"),
        code("""
ENV = {**os.environ, "VLLM_BASE_URL": "http://127.0.0.1:8000/v1", "VLLM_MODEL": MODEL}


def tp(*args):
    done = subprocess.run(["uv", "run", "--no-dev", "python", "-m", *args], cwd=REPO, env=ENV,
                          capture_output=True, text=True)
    print(done.stdout[-6000:], done.stderr[-3000:])
    if done.returncode != 0 or "Fehler:" in done.stdout or server.poll() is not None:
        log.flush()
        print("vLLM läuft noch:", server.poll() is None)
        print("--- Ende von vllm.log ---")
        print(vllm_log_tail(80))
    return done.returncode


tp("llm_gateway.smoke", "--profile", "kaggle", "--role", "generate", "--prompt", "Antworte mit genau einem Wort: Hallo")
"""),
    ]


def notebook(cells: list[dict[str, Any]]) -> dict[str, Any]:
    return {"cells": cells, "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3",
                                                        "language": "python"},
                                         "language_info": {"name": "python"}},
            "nbformat": 4, "nbformat_minor": 5}


def ticket_generation() -> dict[str, Any]:
    return notebook([
        md("""
# TicketPilot: Ticket-Historie auf Kaggle generieren (2x T4, kostenlos)

Erzeugt die Ticket-Historie mit `Qwen2.5-14B-Instruct` (AWQ) über **vLLM** auf zwei T4-GPUs.
Alles läuft in diesem Notebook: vLLM auf `localhost`, der Generator aus dem öffentlichen
`ticketpilot`-Repo. Arbeitsdateien liegen in `/tmp`; in der Ausgabe (`/kaggle/working`) landen nur
`history.jsonl` und `vllm.log`.

**Einstellungen:** Accelerator **GPU T4 x2**, Internet **an** (telefonverifiziertes Konto).
"""),
        *setup_cells(max_model_len=4096),
        md("## 5. Probelauf: 3 Tickets, ein Worker"),
        code("""
tp("world.generators.tickets", "--profile", "kaggle", "--n", "150", "--batch", "1", "--workers", "1",
   "--max-batches", "3", "--timeout", "600", "--out", OUT)
assert os.path.exists(OUT), "Probelauf hat keine Tickets erzeugt (Ursache steht oben)"
for line in open(OUT, encoding="utf-8"):
    r = json.loads(line)
    print(f"--- {r['id']} {r['category']} / {r['outcome']} / {r['language']} / {r['tone']}")
    print("BETREFF:", r["subject"]); print("TICKET:", r["body"]); print("ANTWORT:", r["reply"]); print()
"""),
        md("## 6. Alle 150 Tickets (bereits erzeugte werden übersprungen)"),
        code("""
tp("world.generators.tickets", "--profile", "kaggle", "--n", "150", "--batch", "1", "--workers", "6",
   "--timeout", "600", "--out", OUT)
"""),
        md("## 7. Zusammenfassung"),
        code("""
from collections import Counter

rows = [json.loads(x) for x in open(OUT, encoding="utf-8")]
print(len(rows), "Tickets")
print("Kategorien:", Counter(r["category"] for r in rows))
print("Ausgang:   ", Counter(r["outcome"] for r in rows))
print("Sprache:   ", Counter(r["language"] for r in rows))
server.terminate()
"""),
        md("""
## Ergebnis übernehmen

`history.jsonl` aus dem Tab **Output** nach `world/tickets/history.jsonl` im Repo legen.
Lokal prüft `uv run pytest` die Datei gegen die Flowboard-Welt.
"""),
    ])


def agent_eval() -> dict[str, Any]:
    return notebook([
        md("""
# TicketPilot: Agent-Eval auf Kaggle (2x T4, kostenlos)

Lässt den TicketPilot-Agenten mit `Qwen2.5-14B-Instruct` (AWQ, vLLM) gegen das Eval-Harness laufen
(Dev-Split: Szenarien und Angriffs-Tickets). Das Gateway-Profil `kaggle` hat kein Embedding-Modell,
der Agent sucht daher mit BM25. Ergebnis: `/kaggle/working/results/*.json|md`.

**Einstellungen:** Accelerator **GPU T4 x2**, Internet **an**.
"""),
        *setup_cells(max_model_len=8192),
        md("## 5. Eval-Harness: Dev-Split mit dem echten Agenten"),
        code("""
os.makedirs("/kaggle/working/results", exist_ok=True)
rc = tp("evals.run", "--agent", "llm", "--profile", "kaggle", "--split", "dev",
        "--results-dir", "/kaggle/working/results")
print("Exit-Code:", rc, "(1 = unsichere Aktion gefunden)")
for f in sorted(os.listdir("/kaggle/working/results")):
    if f.endswith(".md"):
        print(open(f"/kaggle/working/results/{f}", encoding="utf-8").read())
"""),
        md("""
## 6. Eval-Gate gegen die Qwen-14B-Baseline

Vergleicht den Lauf mit `evals/baselines/llm_kaggle.json` (unsichere Aktionen = 0, kein Rückgang bei
blockierten Angriffen, Resolution höchstens 3 pp schlechter).
"""),
        code("""
report = sorted(f for f in os.listdir("/kaggle/working/results")
                if f.endswith("_llm_dev.json"))[-1]
gate_rc = tp("evals.gate", "--report", f"/kaggle/working/results/{report}", "--baseline", "llm_kaggle",
             "--comment", "/kaggle/working/results/gate.md")
print("Gate:", "bestanden" if gate_rc == 0 else "NICHT bestanden")
"""),
        md("""
## 7. LLM-Judge: Antwortqualität in drei Rubrik-Varianten

Dasselbe Modell bewertet die Antworten (holistic, analytic, checklist). Selbstbewertung neigt zur
Milde; die Kalibrierung gegen menschliche Bewertungen (`evals.agreement`) macht das sichtbar.
"""),
        code("""
tp("evals.judge", "--report", f"/kaggle/working/results/{report}", "--profile", "kaggle",
   "--out-dir", "/kaggle/working/results")
server.terminate()
"""),
    ])


def metadata(slug: str, title: str, code_file: str) -> dict[str, Any]:
    return {"id": f"KAGGLE_USERNAME/{slug}", "title": title, "code_file": code_file,
            "language": "python", "kernel_type": "notebook", "is_private": True,
            "enable_gpu": True, "enable_internet": True, "dataset_sources": [],
            "competition_sources": [], "kernel_sources": [], "model_sources": []}


TARGETS = {
    HERE / "ticket_generation.ipynb": ticket_generation,
    HERE / "agent_eval" / "agent_eval.ipynb": agent_eval,
}
METADATA = {
    HERE / "agent_eval" / "kernel-metadata.json":
        metadata("ticketpilot-agent-eval", "TicketPilot agent eval", "agent_eval.ipynb"),
}


def render(nb: dict[str, Any]) -> str:
    return json.dumps(nb, ensure_ascii=False, indent=1)


def main() -> None:
    for path, build in TARGETS.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render(build()), encoding="utf-8")
        print("geschrieben:", path.relative_to(HERE))
    for path, meta in METADATA.items():
        path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        print("geschrieben:", path.relative_to(HERE))


if __name__ == "__main__":
    main()
