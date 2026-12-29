# Versionierung

Release-Tags haben das Format `vJJJJ-MM-X` (Jahr, Monat, laufende Nummer im Monat ab 1), zum Beispiel
`v2027-01-1`. Tags sind annotiert, liegen nur auf `main` und werden nie verschoben oder neu vergeben.

Ein Tag bezeichnet einen Stand, der produktiv ausgerollt werden kann. Die Datei `VERSION` im
Projekt-Root enthält denselben Wert. Ausgerollt wird mit `deploy/rollout.sh <tag>`, siehe
[`kaiguru/deployment.md`](kaiguru/deployment.md).
