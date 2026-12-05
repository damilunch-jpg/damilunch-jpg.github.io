#!/usr/bin/env python3
"""Invia i link della Release via Gmail.

L'email non ha mai un allegato: contiene solo i link alla pagina e allo zip.
Se manca SMTP_USER, SMTP_PASSWORD o MAIL_TO, oppure l'invio non riesce, esce con errore.
"""

from __future__ import annotations

import json
import os
import smtplib
import ssl
import subprocess
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
ROME = ZoneInfo("Europe/Rome")
MARCATORE = "<!-- albo-email-inviata -->"


def gia_inviata(body: str) -> bool:
    return MARCATORE in (body or "")


def corpo_release(tag: str) -> str | None:
    if not tag:
        return None
    result = subprocess.run(
        ["gh", "release", "view", tag, "--json", "body"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "release non letta").strip()
        print(err)
        if "GH_TOKEN" in err or "not logged" in err.lower():
            raise SystemExit(1)
        return None
    try:
        data = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        return None
    return data.get("body") or ""


def tag_di_oggi() -> str:
    return "albo-" + datetime.now(ROME).date().isoformat()


def decidi_invio(giro: str, ha_zip_nuovo: bool, note: str | None) -> str:
    """salta_primo, salta_gia, invia o niente. Non contatta la rete."""
    if giro == "primo":
        return "salta_primo"
    if note is not None and gia_inviata(note):
        return "salta_gia"
    if ha_zip_nuovo or note is not None:
        return "invia"
    return "niente"


def segna_inviata(tag: str, body: str) -> None:
    if gia_inviata(body):
        return
    notes = (body or "").rstrip() + "\n\n" + MARCATORE + "\n"
    result = subprocess.run(
        ["gh", "release", "edit", tag, "--notes", notes],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print((result.stderr or result.stdout or "marcatore non salvato").strip())


def main() -> int:
    presenti = {
        "SMTP_USER": bool((os.environ.get("SMTP_USER") or "").strip()),
        "SMTP_PASSWORD": bool((os.environ.get("SMTP_PASSWORD") or "").strip()),
        "MAIL_TO": bool((os.environ.get("MAIL_TO") or "").strip()),
    }
    mancanti = [nome for nome, ok in presenti.items() if not ok]
    if mancanti:
        print("Invio non eseguito: mancano le variabili " + ", ".join(mancanti) + ". Vanno create come secrets di Actions del repository, con questi nomi esatti.")
        return 1
    print("Variabili presenti: " + ", ".join(presenti))

    user = os.environ["SMTP_USER"].strip()
    password = os.environ["SMTP_PASSWORD"].strip()
    destinatari = [parte.strip() for parte in os.environ["MAIL_TO"].split(",") if parte.strip()]
    prova = (os.environ.get("EMAIL_PROVA") or "").strip() == "1"
    release = (os.environ.get("RELEASE_URL") or "").strip()
    zip_url = (os.environ.get("ZIP_URL") or "").strip()

    msg = EmailMessage()
    msg["From"] = user
    msg["To"] = ", ".join(destinatari)

    if prova:
        msg["Subject"] = "Prova invio albo"
        testo = "Prova di invio. Questa email non contiene allegati.\n\n"
        testo += f"Release: {release or '(link non disponibile)'}\n"
        testo += f"Zip: {zip_url or '(link non disponibile)'}\n"
        msg.set_content(testo)
    else:
        giro = (os.environ.get("GIRO") or "").strip()
        info = {}
        riepilogo_path = ROOT / "dist" / "riepilogo.json"
        if riepilogo_path.exists():
            try:
                info = json.loads(riepilogo_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                info = {}
        ha_zip_nuovo = bool(info.get("zip")) and (
            int(info.get("atti") or 0) > 0 or int(info.get("documenti") or 0) > 0
        )
        tag = (info.get("tag") if ha_zip_nuovo else "") or tag_di_oggi()
        note = corpo_release(tag)
        scelta = decidi_invio(giro, ha_zip_nuovo, note)
        if scelta == "salta_primo":
            print("Primo giro della giornata (Roma): aggiorno solo lo zip, senza email.")
            return 0
        if scelta == "salta_gia":
            print(f"Email già inviata per {tag}: non la reinvio.")
            return 0
        if scelta == "niente":
            print(f"Nessuna release {tag} e nessuno zip nuovo: email non inviata.")
            return 0
        repo = (os.environ.get("GITHUB_REPOSITORY") or "damilunch-jpg/damilunch-jpg.github.io").strip()
        if not release:
            release = f"https://github.com/{repo}/releases/tag/{tag}"
        if not zip_url:
            zip_url = f"https://github.com/{repo}/releases/download/{tag}/{tag}.zip"
        giorno = tag.replace("albo-", "")
        msg["Subject"] = f"Albo pretorio – atti del {giorno}"
        if ha_zip_nuovo:
            testo = (
                "Zip degli atti nuovi degli albi pretori sincronizzati. "
                "Il file non è allegato: si scarica dai link qui sotto.\n\n"
                f"Atti: {info.get('atti', 0)}\n"
                f"Documenti scaricati: {info.get('documenti', 0)}\n"
                f"Atti senza file (documento non pubblico senza login): {info.get('senza_file', 0)}\n"
            )
            mancanti = [nome for nome in (info.get("halley_mancanti") or []) if isinstance(nome, str) and nome.strip()]
            if mancanti:
                testo += "PDF non scaricati perché Halley non ha risposto: " + ", ".join(mancanti) + ".\n"
        else:
            pulite = (note or "").replace(MARCATORE, "").strip()
            testo = (
                "Zip degli atti nuovi degli albi pretori sincronizzati. "
                "Il file non è allegato: si scarica dai link qui sotto.\n\n"
            )
            if pulite:
                testo += pulite + "\n"
        testo += f"\nRelease: {release}\nZip: {zip_url}\n"
        testo += (
            "\nDentro lo zip ci sono indice.csv e PROMPT.txt. "
            "Il prompt si può incollare in ChatGPT insieme ai documenti: è un primo filtro, non una consulenza legale.\n"
        )
        msg.set_content(testo)

    context = ssl.create_default_context()
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=context, timeout=60) as smtp:
            smtp.login(user, password)
            smtp.send_message(msg)
    except Exception as exc:
        print(f"Invio non riuscito: {exc.__class__.__name__}: {exc}")
        return 1
    if not prova:
        tag = tag_di_oggi()
        riepilogo_path = ROOT / "dist" / "riepilogo.json"
        if riepilogo_path.exists():
            try:
                trovato = json.loads(riepilogo_path.read_text(encoding="utf-8")).get("tag") or ""
                if trovato:
                    tag = trovato
            except json.JSONDecodeError:
                pass
        note = corpo_release(tag)
        if note is not None:
            segna_inviata(tag, note)
    print("Email di prova inviata" if prova else "Email inviata")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
