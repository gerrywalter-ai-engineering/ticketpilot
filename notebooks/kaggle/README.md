# Generierung auf Kaggle (kostenlose GPU)

Lokal auf der CPU ist ein 14B-Modell zu langsam (Messung 2026-11-29: erstes Wort nach ~9 Minuten),
ein 1,5B-Modell zu schwach für realistische Tickets. Kaggle bietet kostenlos **2x T4** (je 16 GB,
ca. 30 GPU-Stunden pro Woche). Darauf läuft `Qwen2.5-14B-Instruct-AWQ` mit **vLLM**.

## Warum so
- **Alles im Notebook:** vLLM läuft im Notebook auf `localhost`, der Generator ebenfalls. Kein Tunnel,
  keine offenen Ports, die Daten verlassen das Notebook nur als Ausgabe-Datei.
- **Gleicher Code wie lokal:** Das Notebook klont dieses Repo und nutzt das Gateway-Profil `kaggle`
  (`config/models.yaml`, Anbieter `vllm`). Die Offline-Garantie des Profils gilt auch hier.
- **Format:** Für vLLM ohne eingebaute Formatvorgabe (`structured: prompt`): Schema im Prompt,
  Pydantic prüft streng mit Reparatur-Versuch. vLLM 0.6.6 erzwingt JSON über `xgrammar`, und die
  aktuelle xgrammar-Version passt nicht mehr dazu (`TokenizerInfo.from_huggingface` fehlt).
- **Cache:** `--out` ist zugleich Cache. Bricht die Sitzung ab, macht ein neuer Lauf dort weiter.

## Variante A: im Browser
1. Auf kaggle.com: *Create → New Notebook → File → Import Notebook* → `ticket_generation.ipynb`
2. Rechts: *Accelerator: GPU T4 x2*, *Internet: on* (setzt ein telefonverifiziertes Konto voraus)
3. *Run All*
4. `history.jsonl` aus dem Tab *Output* nach `world/tickets/history.jsonl` legen

## Variante B: per Kaggle-CLI
```bash
pip install kaggle                     # API-Token liegt in ~/.kaggle/kaggle.json
# in kernel-metadata.json KAGGLE_USERNAME durch den eigenen Namen ersetzen
kaggle kernels push -p notebooks/kaggle
kaggle kernels status KAGGLE_USERNAME/ticketpilot-ticket-generation
kaggle kernels output KAGGLE_USERNAME/ticketpilot-ticket-generation -p world/tickets
```
Hinweis: Der Wert `machine_shape` (`NvidiaTeslaT4` = 2x T4) hängt von der CLI-Version ab. Im Zweifel
die GPU nach dem Push im Browser prüfen.

## Bekannte Grenzen
- Arbeitsdateien (Repo, Umgebungen) liegen in `/tmp`; in der Ausgabe nur `history.jsonl` und
  `vllm.log`. Mit dem Repo in `/kaggle/working` wurde der Ausgabe-Download gedrosselt.
- **Kaggle nutzt Python 3.13** (Stand 2026-11-29). Für 3.13 gibt es die von vLLM benötigten
  torch/torchvision-Versionen nicht. Erster Lauf scheiterte daran (`torchvision==0.20.1` nicht
  installierbar). Deshalb bekommt vLLM eine eigene Umgebung mit Python 3.12 unter `/tmp`, und das
  Notebook bricht direkt nach der Installation ab, wenn `import vllm` nicht klappt.
- **transformers muss mitgepinnt werden** (`>=4.45.2,<4.48`). Ohne das installiert vLLM die neueste
  Version, die mit torch 2.5 nicht läuft (`Qwen2Tokenizer has no attribute all_special_tokens_extended`).
- `vllm==0.6.6.post1` ist gepinnt, weil T4 (Turing, sm_75) dort sicher unterstützt wird. Neuere
  Versionen nur nach einem Test erhöhen.
- Die Laufzeit hängt von der Kaggle-Auslastung ab. Die Session endet nach spätestens 12 Stunden.
