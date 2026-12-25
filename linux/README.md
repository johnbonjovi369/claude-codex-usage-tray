# AI-Abolimits im KDE-Tray

Zeigt die Auslastung des 5-Stunden- und 7-Tage-Fensters von Codex (GPT) und
Claude Code in einem System-Tray-Symbol. Der obere türkisfarbene Balken steht
für GPT/Codex, der untere orangefarbene für Claude. Beim Hover erscheinen beide
Zeitfenster als Textbalken mit Prozentwerten. Linksklick öffnet eine größere
Balkenansicht, Rechtsklick zeigt Prozentwerte und Reset-Zeiten im Menü.
Die Anzeige aktualisiert sich alle fünf Minuten.
Das Symbol passt seine Farben automatisch an das helle oder dunkle KDE-Design an.

## Installation und Start

Du brauchst KDE Plasma 6, Python 3.11 oder neuer, PyQt6 mit Qt 6.5 oder neuer
und KDE Konsole für die Claude-Anmeldung. Installiere Codex CLI und Claude
Code im `PATH` oder unter `~/.local/bin`. Melde dich für Codex mit `codex login`
an. Claude kannst du direkt über das Tray-Menü verbinden.

```bash
git clone https://github.com/johnbonjovi369/claude-codex-usage-tray.git
cd claude-codex-usage-tray/linux
python3 tray.py
```

Für den automatischen Start kannst du in den KDE-Systemeinstellungen unter
„Autostart“ den Befehl `python3 /absoluter/pfad/zum/linux/tray.py` mit
dem tatsächlichen Pfad hinzufügen.

## Datenquellen und Anmeldung

Codex wird über den lokalen Codex-App-Server abgefragt. Claude Code wird mit
der bestehenden lokalen Anmeldung über Anthropic abgefragt. Der dafür
verwendete Claude-OAuth-Usage-Endpunkt ist nicht öffentlich dokumentiert und
kann sich ändern. Tokens werden weder gespeichert noch ausgegeben. Nach Ablauf
des Zugangsschlüssels prüft das Tool die Sitzung über `claude auth status`.
Bei Bedarf per Rechtsklick oder in der Balkenansicht „Bei Claude anmelden …“
wählen und den Anweisungen in KDE Konsole und im Browser folgen. Nach dem
Schließen des Anmeldefensters werden beide Abos automatisch neu abgefragt.

Die Anwendung zeigt die Codex-Nutzung des ChatGPT-Abos und die Claude-Code-
Nutzung des Claude-Abos. Sie zeigt keine allgemeine ChatGPT-Web-Chat-Nutzung.
