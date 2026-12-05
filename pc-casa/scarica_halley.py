#!/usr/bin/env python3
"""Scarica dal PC di casa i PDF degli albi Halley e crea lo zip locale.

Riusa la lettura degli elenchi e il browser già presenti in scripts/.
Non pubblica nulla, non invia email, non chiede password.
Lo zip finisce in Documenti\\AlboPretorio.
"""

from __future__ import annotations

import csv
import io
import json
import os
import shutil
import ssl
import sys
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

QUI = Path(__file__).resolve().parent
ROOT = QUI.parent
if not (ROOT / "scripts" / "sync_albo.py").is_file():
    if (QUI / "scripts" / "sync_albo.py").is_file():
        ROOT = QUI
    else:
        sys.stderr.write(
            "Non trovo gli script del progetto accanto a questa cartella.\n"
            "Scarica tutto lo zip del sito, estrailo per intero e avvia pc-casa\\AVVIA.bat\n"
            "da lì. Non spostare solo la cartella pc-casa.\n"
        )
        raise SystemExit(1)

sys.path.insert(0, str(ROOT / "scripts"))

try:
    import certifi

    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    os.environ.setdefault("REQUESTS_CA_BUNDLE", certifi.where())
except ImportError:
    certifi = None

os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(QUI / "runtime" / "browsers"))

from halley_browser import BrowserHalley
from pacchetto_albo import PROMPT, chiave, nome_file, segna_fatto
from sync_albo import (
    ROME,
    Client,
    abs_url,
    acts_from_html,
    halley_mc,
    is_halley,
    parse_grid,
    scrape_comune,
)

ORDINE = (
    "sezze",
    "sermoneta",
    "priverno",
    "norma",
    "cisterna-di-latina",
    "rocca-massima",
)
SLUG = set(ORDINE)
URL_ALBO = "https://damilunch-jpg.github.io/data/albo.json"
URL_SNAPSHOT = "https://damilunch-jpg.github.io/data/albo-pacchetto.json"
STATO = "gia-scaricati.json"
LOG_NOME = "ultimo-log.txt"
LOCK = "in-corso.lock"
PARZIALE = "parziale"

_log_file = None


def log(messaggio: str = "") -> None:
    print(messaggio, flush=True)
    if _log_file is not None:
        _log_file.write(messaggio + "\n")
        _log_file.flush()


def documenti_utente() -> Path:
    """Cartella Documenti, anche quando Esplora file la mostra come Documenti."""
    if os.name == "nt":
        try:
            import ctypes

            buf = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                return Path(buf.value)
        except Exception:
            pass
        for nome in ("Documents", "Documenti"):
            candidato = Path.home() / nome
            if candidato.is_dir():
                return candidato
        return Path.home() / "Documents"
    return Path.home() / "Documents"


def cartella_output() -> Path:
    override = os.environ.get("ALBO_CARTELLA", "").strip()
    base = Path(override) if override else documenti_utente() / "AlboPretorio"
    base.mkdir(parents=True, exist_ok=True)
    return base


def carica_comuni() -> list[dict]:
    path = ROOT / "data" / "comuni.json"
    if not path.is_file():
        raise FileNotFoundError(f"Manca {path}")
    dati = json.loads(path.read_text(encoding="utf-8"))
    per_slug = {item["slug"]: item for item in dati if item.get("slug")}
    comuni = []
    for slug in ORDINE:
        if slug not in per_slug:
            log(f"Manca il Comune {slug} nell'elenco del progetto.")
            continue
        comuni.append(per_slug[slug])
    return comuni


def fetch_json(url: str) -> dict | None:
    try:
        if certifi is not None:
            contesto = ssl.create_default_context(cafile=certifi.where())
        else:
            contesto = ssl.create_default_context()
    except Exception:
        contesto = ssl.create_default_context()
    richiesta = urllib.request.Request(
        url,
        headers={"User-Agent": "albo-casa", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(richiesta, timeout=25, context=contesto) as risposta:
            return json.loads(risposta.read().decode("utf-8"))
    except Exception as exc:
        log(f"Collegamento non riuscito ({type(exc).__name__}).")
        return None


def chiavi_da_file(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    try:
        dati = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        log(f"Non riesco a leggere {path.name}: lo ignoro.")
        return set()
    return {k for k in (dati.get("chiavi") or []) if isinstance(k, str)}


def chiavi_snapshot() -> set[str]:
    """Atti già chiusi dallo zip notturno: non vanno riscaricati."""
    chiavi = chiavi_da_file(ROOT / "data" / "albo-pacchetto.json")
    remoto = fetch_json(URL_SNAPSHOT)
    if remoto:
        chiavi.update(k for k in (remoto.get("chiavi") or []) if isinstance(k, str))
        log(f"Memoria dello zip notturno: {remoto.get('giorno') or 'data non indicata'}.")
    else:
        log("Uso la memoria dello zip notturno già presente nel programma.")
    return {k for k in chiavi if k.split("|", 1)[0] in SLUG}


def carica_diario(cartella: Path) -> list[dict]:
    """Atti già scaricati ma non ancora chiusi in uno zip (se il giro si è interrotto)."""
    path = cartella / PARZIALE / "diario.json"
    if not path.is_file():
        return []
    try:
        dati = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        log("Memoria del giro interrotto illeggibile: la ignoro.")
        return []
    atti = dati.get("atti") if isinstance(dati, dict) else None
    return [voce for voce in (atti or []) if isinstance(voce, dict) and voce.get("key")]


def salva_diario(cartella: Path, atti: list[dict], giorno: str) -> None:
    base = cartella / PARZIALE
    base.mkdir(parents=True, exist_ok=True)
    path = base / "diario.json"
    payload = {"giorno": giorno, "atti": atti}
    temporaneo = path.with_suffix(".json.tmp")
    temporaneo.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporaneo.replace(path)


def scrivi_parziale(cartella: Path, destinazione: str, raw: bytes) -> None:
    path = cartella / PARZIALE / destinazione
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)


def cancella_parziale(cartella: Path) -> None:
    base = cartella / PARZIALE
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)


def documenti_dal_diario(cartella: Path, diario: list[dict]) -> tuple[list[tuple[str, bytes]], list[list[str]]]:
    documenti = []
    righe = []
    for voce in diario:
        riga = voce.get("riga") or []
        if riga:
            righe.append(list(riga))
        for relativo in voce.get("file") or []:
            path = cartella / PARZIALE / relativo
            if path.is_file():
                documenti.append((str(relativo).replace("\\", "/"), path.read_bytes()))
            else:
                log(f"Manca un PDF già segnato ({relativo}): resto nell'indice senza quel file.")
    return documenti, righe


def salva_stato(path: Path, chiavi: set[str], giorno: str) -> None:
    payload = {
        "giorno": giorno,
        "aggiornato": datetime.now(ROME).isoformat(timespec="seconds"),
        "chiavi": sorted(chiavi),
    }
    testo = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    temporaneo = path.with_suffix(".json.tmp")
    temporaneo.write_text(testo, encoding="utf-8")
    temporaneo.replace(path)


def filtra_nuovi(slug: str, atti: list[dict], gia: set[str], visti: set[str] | None = None) -> list[tuple[dict, str]]:
    nuovi = []
    for item in atti or []:
        url = (item.get("url") or "").strip()
        if not url:
            continue
        key = chiave(slug, item)
        if key in gia or (visti is not None and key in visti):
            continue
        if visti is not None:
            visti.add(key)
        nuovi.append((item, key))
    return nuovi


def url_elenco(comune: dict) -> list[str]:
    """Pagine da aprire con Chrome se la lettura diretta non risponde."""
    primari = []
    fonte = (comune.get("fonte") or comune.get("alboUrl") or "").strip()
    if fonte:
        primari.append(fonte)
    for extra in comune.get("fallback") or []:
        if extra and extra not in primari:
            primari.append(extra)
    griglie = []
    for url in primari:
        basso = url.lower()
        if "halley" not in basso and "/mc/" not in basso and not is_halley(url):
            continue
        mc = halley_mc(url)
        grid = abs_url(mc, "mc_gridev_messi_datigrid.php?x=&posStart=0&count=40")
        if grid not in griglie:
            griglie.append(grid)
    ordinati = []
    for url in griglie + primari:
        if url not in ordinati:
            ordinati.append(url)
    return ordinati


def interpreta(testo: str, url: str) -> list[dict]:
    if not testo or not testo.strip():
        return []
    if "<row" in testo.lower() or "datigrid" in url.lower():
        parsed = parse_grid(testo, url)
        if parsed is not None:
            return parsed
    return acts_from_html(testo, url) or []


def nome_zip(cartella: Path, giorno: str) -> Path:
    base = f"albo-{giorno}-halley"
    candidato = cartella / f"{base}.zip"
    numero = 2
    while candidato.exists():
        candidato = cartella / f"{base}-{numero}.zip"
        numero += 1
    return candidato


def scrivi_zip(path: Path, documenti: list[tuple[str, bytes]], righe: list[list[str]]) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archivio:
        archivio.writestr("PROMPT.txt", PROMPT)
        for nome, raw in documenti:
            archivio.writestr(nome.replace("\\", "/"), raw)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Comune", "numero", "data", "oggetto", "tipo", "link originale"])
        writer.writerows(righe)
        archivio.writestr("indice.csv", buf.getvalue())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(buffer.getvalue())


def processo_vivo(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def acquisisci_lock(cartella: Path) -> Path | None:
    lock = cartella / LOCK
    if lock.exists():
        try:
            pid = int(lock.read_text(encoding="utf-8").strip().splitlines()[0])
        except (OSError, ValueError, IndexError):
            pid = 0
        if pid != os.getpid() and processo_vivo(pid):
            log("C'è già un download avviato in un'altra finestra.")
            log("Attendi che finisca. Se non c'è nessuna finestra nera, cancella il file")
            log(f"{lock} e rilancia AVVIA.bat.")
            return None
    lock.write_text(str(os.getpid()), encoding="utf-8")
    return lock


def rilascia_lock(lock: Path | None) -> None:
    if lock is None or not lock.exists():
        return
    try:
        pid = int(lock.read_text(encoding="utf-8").strip().splitlines()[0])
    except (OSError, ValueError, IndexError):
        pid = 0
    if pid == os.getpid():
        try:
            lock.unlink()
        except OSError:
            pass


class BrowserCasa(BrowserHalley):
    """Lo stesso Chrome del progetto. Di norma lavora nascosto."""

    def _avvia(self):
        argomenti = ["--no-sandbox", "--disable-dev-shm-usage"]
        visibile = os.environ.get("ALBO_VISIBILE", "").strip().lower() in {"1", "si", "sì", "true", "yes"}
        headless = not visibile
        try:
            return self._pw.chromium.launch(channel="chrome", headless=headless, args=argomenti)
        except Exception as exc:
            log(f"Chrome di sistema non avviato ({exc}). Provo il browser scaricato dal programma.")
            return self._pw.chromium.launch(headless=headless, args=argomenti)


def avvia_browser() -> BrowserCasa | None:
    try:
        browser = BrowserCasa()
    except Exception as exc:
        log(f"Non riesco ad aprire Chrome: {exc}")
        log("Installa Google Chrome da https://www.google.com/chrome/ e rilancia AVVIA.bat.")
        return None
    log("Chrome pronto. Un atto alla volta, con una pausa tra l'uno e l'altro.")
    return browser


def client_elenco() -> Client:
    client = Client()
    client.fast = True
    client.max_attempts = 1
    client.timeout = 25
    client.ferma_halley = False
    return client


def leggi_testo(browser: BrowserHalley, url: str) -> tuple[str, str]:
    def una_volta() -> tuple[str, str]:
        risposta = browser.page.goto(url, wait_until="domcontentloaded", timeout=40000)
        browser.page.wait_for_timeout(800)
        testo = ""
        if risposta is not None:
            try:
                testo = risposta.text() or ""
            except Exception:
                testo = ""
        if not testo:
            testo = browser.page.content()
        return testo, browser.page.url

    try:
        return una_volta()
    except Exception as exc:
        if not browser._e_reset(exc):
            log(f"  elenco non aperto: {type(exc).__name__}")
            return "", url
        log("  connessione chiusa sull'elenco, attendo e riprovo una volta")
        browser._pausa(20, 40, "prima di riprovare l'elenco")
        try:
            return una_volta()
        except Exception as secondo:
            log(f"  elenco non aperto: {type(secondo).__name__}")
            if browser._e_reset(secondo):
                browser.spento = True
            return "", url


def leggi_con_browser(browser: BrowserHalley, comune: dict) -> tuple[list[dict], str]:
    if browser.spento:
        return [], ""
    nome = comune.get("nome") or comune.get("slug")
    for indice, url in enumerate(url_elenco(comune)):
        if browser.spento:
            break
        if indice:
            browser._pausa(8, 15, "prima di un altro elenco")
        log(f"  {nome}: apro l'elenco con Chrome")
        testo, finale = leggi_testo(browser, url)
        if browser.spento and not testo:
            break
        atti = interpreta(testo, finale or url)
        if atti:
            return atti, finale or url
    return [], ""


def elenco_pubblicato(cache: dict | None, slug: str) -> list[dict]:
    if not cache:
        return []
    info = (cache.get("comuni") or {}).get(slug) or {}
    return list(info.get("atti") or [])


def prepara_voci(comune: dict, atti: list[dict], fonte: str, gia: set[str], visti: set[str]) -> list[dict]:
    slug = comune["slug"]
    nome = comune.get("nome") or slug
    voci = []
    for item, key in filtra_nuovi(slug, atti, gia, visti):
        voci.append(
            {
                "slug": slug,
                "nome": nome,
                "item": item,
                "key": key,
                "fonte": fonte or comune.get("fonte") or comune.get("alboUrl") or "",
            }
        )
    return voci


def esegui(solo_elenco: bool = False) -> int:
    global _log_file
    cartella = cartella_output()
    _log_file = (cartella / LOG_NOME).open("w", encoding="utf-8")
    lock = None
    browser = None
    try:
        oggi = datetime.now(ROME).date().isoformat()
        log("Atti Halley: Sezze, Sermoneta, Priverno, Norma, Cisterna di Latina, Rocca Massima.")
        log("Lo zip resta su questo computer. Non viene pubblicato e non parte nessuna email.")
        log(f"Cartella: {cartella}")
        lock = acquisisci_lock(cartella)
        if lock is None:
            log("Non ho avviato un nuovo download.")
            return 0

        try:
            comuni = carica_comuni()
        except (OSError, json.JSONDecodeError, FileNotFoundError) as exc:
            log(f"Non riesco a leggere l'elenco dei Comuni: {exc}")
            return 1
        if not comuni:
            log("Nessun Comune Halley configurato.")
            return 1

        stato_path = cartella / STATO
        gia_locale = chiavi_da_file(stato_path)
        gia = set(gia_locale) | chiavi_snapshot()
        diario = carica_diario(cartella)
        for voce in diario:
            gia.add(str(voce["key"]))
        log(f"Atti già ricordati su questo PC: {len(gia_locale)}.")
        if diario:
            log(f"Riprendo {len(diario)} atti già scaricati e non ancora messi nello zip.")

        client = client_elenco()
        nuovi: list[dict] = []
        visti: set[str] = set()
        mancanti: list[dict] = []
        letti_dal_vivo = 0
        for comune in comuni:
            nome = comune.get("nome") or comune["slug"]
            client.start_comune(nome)
            try:
                atti, fonte = scrape_comune(client, comune)
            except Exception as exc:
                log(f"{nome}: lettura diretta non riuscita ({exc}).")
                mancanti.append(comune)
                continue
            letti_dal_vivo += 1
            aggiunti = prepara_voci(comune, atti, fonte, gia, visti)
            nuovi.extend(aggiunti)
            log(f"{nome}: {len(atti)} atti in elenco, {len(aggiunti)} nuovi.")

        if mancanti:
            browser = avvia_browser()

        pubblicato = None
        if mancanti:
            pubblicato = fetch_json(URL_ALBO)
            if pubblicato is None:
                locale = ROOT / "data" / "albo.json"
                if locale.is_file():
                    try:
                        pubblicato = json.loads(locale.read_text(encoding="utf-8"))
                        log("Uso l'elenco degli atti già salvato nel programma.")
                    except json.JSONDecodeError:
                        pubblicato = None

        for comune in mancanti:
            nome = comune.get("nome") or comune["slug"]
            atti: list[dict] = []
            fonte = comune.get("fonte") or comune.get("alboUrl") or ""
            if browser is not None and not browser.spento:
                atti, fonte_browser = leggi_con_browser(browser, comune)
                if atti:
                    fonte = fonte_browser or fonte
                    letti_dal_vivo += 1
                    log(f"{nome}: elenco letto con Chrome, {len(atti)} atti.")
            if not atti:
                atti = elenco_pubblicato(pubblicato, comune["slug"])
                if atti:
                    log(f"{nome}: uso l'elenco pubblicato sul sito del gruppo, {len(atti)} atti.")
                    log("  Può non contenere gli atti comparsi dopo l'ultimo aggiornamento del sito.")
                else:
                    log(f"{nome}: nessun elenco disponibile. Lo riprovo al prossimo avvio.")
                    continue
            aggiunti = prepara_voci(comune, atti, fonte, gia, visti)
            nuovi.extend(aggiunti)
            log(f"{nome}: {len(aggiunti)} atti nuovi da scaricare.")

        if not nuovi and not diario:
            if letti_dal_vivo == 0:
                log("Non sono riuscito a leggere gli albi e non risultano atti nuovi nell'elenco pubblicato.")
                log("Rilancia AVVIA.bat più tardi, con il computer collegato da casa.")
            else:
                log("Nessun atto nuovo. Non ho creato uno zip.")
                log("Quelli già scaricati restano in questa cartella.")
            return 0

        if nuovi:
            log(f"Atti nuovi da scaricare: {len(nuovi)}.")
        if solo_elenco:
            for voce in nuovi:
                item = voce["item"]
                log(f"  {voce['nome']} | {item.get('numero') or '-'} | {item.get('data') or '-'} | {(item.get('titolo') or '')[:80]}")
            if diario:
                log(f"Ci sono anche {len(diario)} atti già scaricati, in attesa dello zip.")
            log("Controllo del solo elenco: non ho scaricato i PDF e non ho creato lo zip.")
            return 0

        if nuovi and browser is None:
            browser = avvia_browser()

        righe_aperte: list[list[str]] = []
        per_comune: dict[str, dict] = {}
        usati: dict[str, set[str]] = {}
        for voce_diario in diario:
            for relativo in voce_diario.get("file") or []:
                cartella_nome = str(relativo).replace("\\", "/").split("/", 1)[0]
                usati.setdefault(cartella_nome, set()).add(str(relativo).replace("\\", "/"))
        for voce in nuovi:
            item = voce["item"]
            nome = voce["nome"]
            url_atto = item.get("url") or ""
            cartella_nome = nome_file(nome)
            base = nome_file((item.get("numero") or "atto") + "_" + (item.get("data") or "senza-data"))
            usati_comune = usati.setdefault(cartella_nome, set())
            pagina_letta = False
            errore_rete = False
            presi: list[tuple[bytes, str]] = []
            if browser is None or browser.spento:
                errore_rete = True
            else:
                presi, pagina_letta, errore_rete = browser.scarica_atto(item, voce["fonte"])
            links = ["browser"] if presi or errore_rete else []
            scaricati = 0
            salvati: list[str] = []
            for raw, fname in presi:
                fname = nome_file(fname)
                destinazione = f"{cartella_nome}/{base}_{fname}"
                if destinazione in usati_comune:
                    destinazione = f"{cartella_nome}/{base}_{scaricati + 1}_{fname}"
                usati_comune.add(destinazione)
                scrivi_parziale(cartella, destinazione, raw)
                salvati.append(destinazione)
                scaricati += 1
            riga = [
                nome,
                item.get("numero") or "",
                item.get("data") or "",
                item.get("titolo") or "",
                item.get("tipo") or "",
                url_atto,
            ]
            fatto = segna_fatto(pagina_letta, bool(links), scaricati, errore_rete)
            if fatto:
                diario.append({"key": voce["key"], "riga": riga, "file": salvati})
                salva_diario(cartella, diario, oggi)
            else:
                righe_aperte.append(riga)
            stato = per_comune.setdefault(nome, {"atti": 0, "con_file": 0, "documenti": 0})
            stato["atti"] += 1
            stato["documenti"] += scaricati
            if scaricati:
                stato["con_file"] += 1
            coda = "" if fatto else " | riprovo al prossimo avvio"
            log(f"{nome} | {item.get('numero') or '-'} | file {scaricati}{coda}")

        documenti, righe = documenti_dal_diario(cartella, diario)
        righe.extend(righe_aperte)
        senza_file = sum(1 for voce in diario if not voce.get("file")) + len(righe_aperte)
        zip_path = nome_zip(cartella, oggi)
        scrivi_zip(zip_path, documenti, righe)
        for voce in diario:
            gia_locale.add(str(voce["key"]))
        salva_stato(stato_path, gia_locale, oggi)
        cancella_parziale(cartella)
        documenti_tot = len(documenti)
        log("")
        log(f"ZIP {zip_path.name}")
        log(f"Percorso: {zip_path}")
        log(f"Atti nell'indice: {len(righe)}. PDF salvati: {documenti_tot}. Senza file: {senza_file}.")
        for nome, stato in per_comune.items():
            log(
                f"{nome}: atti {stato['atti']}, con PDF {stato['con_file']}, file {stato['documenti']}"
            )
        if documenti_tot == 0:
            log("Lo zip contiene l'indice e il prompt, ma nessun PDF.")
            log("Gli atti non conclusi restano in coda: rilancia AVVIA.bat più tardi.")
        else:
            log("Apri lo zip: dentro ci sono le cartelle dei Comuni, indice.csv e PROMPT.txt.")
        return 0
    except KeyboardInterrupt:
        log("Interrotto. I PDF già scaricati restano sul PC e finiscono nello zip al prossimo avvio.")
        return 1
    finally:
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass
        rilascia_lock(lock)
        if _log_file is not None:
            _log_file.close()
            _log_file = None


def _prova() -> None:
    finto = {"sezze|url|http://esempio.test/atto"}
    atto = {
        "titolo": "Prova",
        "data": "2026-12-01",
        "tipo": "",
        "numero": "",
        "url": "http://esempio.test/atto",
    }
    assert filtra_nuovi("sezze", [atto], finto) == []
    assert len(filtra_nuovi("sezze", [atto], set())) == 1
    assert segna_fatto(False, True, 0, True) is False
    assert segna_fatto(True, True, 1, False) is True
    assert segna_fatto(True, False, 0, False) is True
    assert segna_fatto(True, True, 0, True) is False

    xml = (
        "<rows total_count=\"1\"><row id=\"42\">"
        "<cell>Determina di prova sufficientemente lunga</cell>"
        "<cell>7/2026</cell><cell>01/12/2026</cell></row></rows>"
    )
    url = "https://www.halleyweb.com/c059028/mc/mc_gridev_messi_datigrid.php"
    letti = interpreta(xml, url)
    assert len(letti) == 1, letti
    assert "42" in letti[0]["url"]
    assert letti[0]["numero"] == "7/2026"
    assert letti[0]["data"] == "2026-12-01"
    assert chiave("sezze", letti[0]) == "sezze|7/2026|2026-12-01"

    comuni = carica_comuni()
    assert [c["slug"] for c in comuni] == list(ORDINE)
    sezze = comuni[0]
    urls = url_elenco(sezze)
    assert urls and "datigrid" in urls[0]
    assert all(urls.count(u) == 1 for u in urls)

    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        cartella = Path(tmp)
        (cartella / "albo-2026-12-05-halley.zip").write_bytes(b"x")
        assert nome_zip(cartella, "2026-12-05").name == "albo-2026-12-05-halley-2.zip"
        dest = cartella / "prova.zip"
        righe = [["Sezze", "7/2026", "2026-12-01", "Oggetto, con virgola", "Determina", "https://esempio"]]
        pdf = b"%PDF-1.4 prova"
        scrivi_zip(dest, [("Sezze/7_2026_2026-12-01_atto.pdf", pdf)], righe)
        with zipfile.ZipFile(dest) as archivio:
            nomi = archivio.namelist()
            assert "PROMPT.txt" in nomi
            assert "indice.csv" in nomi
            assert "Sezze/7_2026_2026-12-01_atto.pdf" in nomi
            assert archivio.read("PROMPT.txt").decode("utf-8").startswith("Sei un primo filtro")
            testo = archivio.read("indice.csv").decode("utf-8")
            assert testo.splitlines()[0] == "Comune,numero,data,oggetto,tipo,link originale"
            assert "Oggetto, con virgola" in testo
            assert archivio.read("Sezze/7_2026_2026-12-01_atto.pdf") == pdf
        stato = cartella / STATO
        salva_stato(stato, {"sezze|7/2026|2026-12-01"}, "2026-12-05")
        assert "sezze|7/2026|2026-12-01" in chiavi_da_file(stato)
        scrivi_parziale(cartella, "Sezze/a.pdf", b"%PDF-1")
        salva_diario(
            cartella,
            [{
                "key": "sezze|1|2026-01-01",
                "riga": ["Sezze", "1", "2026-01-01", "Titolo", "", "http://x"],
                "file": ["Sezze/a.pdf"],
            }],
            "2026-12-05",
        )
        recuperati = carica_diario(cartella)
        assert len(recuperati) == 1
        docs, righe_d = documenti_dal_diario(cartella, recuperati)
        assert docs == [("Sezze/a.pdf", b"%PDF-1")]
        assert righe_d[0][0] == "Sezze"
        assert filtra_nuovi("sezze", [{"titolo": "T", "data": "2026-01-01", "numero": "1", "url": "http://x"}], {recuperati[0]["key"]}) == []

    gia = {k for k in chiavi_da_file(ROOT / "data" / "albo-pacchetto.json") if k.split("|", 1)[0] in SLUG}
    albo = json.loads((ROOT / "data" / "albo.json").read_text(encoding="utf-8"))
    totale = 0
    ancora = 0
    for slug in ORDINE:
        atti = ((albo.get("comuni") or {}).get(slug) or {}).get("atti") or []
        totale += len(atti)
        ancora += len(filtra_nuovi(slug, atti, gia))
    print(f"PROVA elenco locale | atti={totale} | non nello zip notturno={ancora} | memoria={len(gia)}")
    assert totale > 0
    assert len(gia) > 0
    assert documenti_utente()


def prova() -> int:
    try:
        _prova()
    except Exception as exc:
        print(f"PROVA FALLITA: {type(exc).__name__}: {exc}")
        return 1
    print("PROVA logica: ok")
    return 0


def prova_rete() -> int:
    """Legge un albo non Halley e l'elenco pubblicato. Non tocca i siti Halley."""
    codice = prova()
    if codice != 0:
        return codice
    tutti = json.loads((ROOT / "data" / "comuni.json").read_text(encoding="utf-8"))
    obiettivo = next(item for item in tutti if item.get("slug") == "lenola")
    client = client_elenco()
    client.timeout = 30
    client.label = "Lenola"
    try:
        atti, fonte = scrape_comune(client, obiettivo)
    except Exception as exc:
        print(f"PROVA RETE Lenola | errore | {exc}")
        return 1
    print(f"PROVA RETE Lenola | atti={len(atti)} | {fonte[:90]}")
    if not atti:
        print("PROVA RETE Lenola | elenco vuoto")
        return 1
    print(f"  primo: {(atti[0].get('titolo') or '')[:120]}")
    pubblicato = fetch_json(URL_ALBO)
    if not pubblicato:
        print("PROVA RETE elenco pubblicato non letto")
        return 1
    sezze = ((pubblicato.get("comuni") or {}).get("sezze") or {}).get("atti") or []
    print(f"PROVA RETE albo pubblicato | sezze={len(sezze)}")
    if not sezze:
        return 1
    return 0


def main(argv: list[str]) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if "--prova" in argv:
        return prova()
    if "--prova-rete" in argv:
        return prova_rete()
    return esegui(solo_elenco="--solo-elenco" in argv)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
