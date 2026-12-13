# Abfahrtstafel

Zeigt die nächsten Zugabfahrten (Fern-, Regional-, S-Bahn) eines Bahnhofs. Standard: Mainz Hbf.
Datenquelle: [Transitous](https://transitous.org) (offen, ohne API-Key).

## Starten

    python3 server.py                # echte Daten
    DEMO=1 python3 server.py         # Testdaten, ohne Internet

Dann im Browser `http://localhost:8080` öffnen. Auf den Bahnhofsnamen oben links klicken,
um einen anderen Halt zu wählen. Die Auswahl wird in `config.json` gespeichert.

## Vor dem ersten Einsatz

In `config.json` (wird beim ersten Bahnhofswechsel angelegt, oder von Hand erstellen) deine
E-Mail unter `contact` eintragen. Transitous verlangt einen User-Agent mit Kontaktadresse
und ist nur für nicht-kommerzielle Projekte mit geringer Last gedacht:

    { "stopName": "Mainz Hbf", "stopId": null, "count": 14, "contact": "du@example.org" }

Der Server fragt Transitous höchstens alle 120 Sekunden ab (`REFRESH_SECONDS`).

## Raspberry Pi

Kiosk-Modus (Pfad ggf. anpassen):

    chromium-browser --kiosk --noerrdialogs --disable-infobars http://localhost:8080

Server beim Booten starten, z. B. per systemd-Dienst:

    [Unit]
    Description=Abfahrtstafel
    After=network-online.target

    [Service]
    WorkingDirectory=/home/pi/abfahrtstafel
    ExecStart=/usr/bin/python3 server.py
    Restart=always
    User=pi

    [Install]
    WantedBy=multi-user.target

Speichern unter `/etc/systemd/system/abfahrtstafel.service`, dann
`sudo systemctl enable --now abfahrtstafel`.
