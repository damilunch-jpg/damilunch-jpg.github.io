#!/usr/bin/env python3
"""Zip degli atti nuovi: documenti pubblici, indice e prompt.

Non scarica pagine che chiedono il login. Se il file non è pubblico,
nell'indice resta solo la riga.
"""

from __future__ import annotations

import csv
import io
import json
import re
import urllib.parse
import zipfile
from datetime import datetime
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sync_albo import Client, SourceError, abs_url, is_halley
from halley_browser import SLUG as HALLEY_BROWSER, BrowserHalley

ROOT = Path(__file__).resolve().parents[1]
ALBO_PATH = ROOT / "data" / "albo.json"
SNAPSHOT_PATH = ROOT / "data" / "albo-pacchetto.json"
DIST = ROOT / "dist"
ROME = ZoneInfo("Europe/Rome")
PROMPT = """Sei un primo filtro su atti pubblicati all'albo pretorio di comuni del Lazio.
Non sei un avvocato e questo non è una consulenza legale: segnala solo possibili criticità da far rileggere a una persona competente.

Nel file indice.csv trovi, per ogni atto: Comune, numero, data, oggetto, tipo e link originale.
I documenti scaricabili senza login sono nelle cartelle dei comuni. Il nome del file inizia con numero e data dell'atto. Se un atto è nell'indice ma non ha un file, il documento non era scaricabile senza autenticazione: in quel caso limita il controllo alle informazioni dell'indice e indicane il limite.

Controlla determine e delibere, una alla volta, su questi punti:
- competenza dell'organo che adotta l'atto (sindaco, giunta, consiglio, dirigente) rispetto all'oggetto;
- motivazione: deve spiegare perché l'atto è necessario e su quali fatti si basa;
- copertura finanziaria e pareri (contabile, tecnico, di regolarità) quando l'atto impegna spesa o approva un bilancio;
- Codice dei contratti pubblici (decreto legislativo 36/2023) se l'atto riguarda un affidamento, una gara, una proroga o una variante;
- trasparenza (decreto legislativo 33/2013): l'oggetto deve essere comprensibile e i riferimenti all'atto devono esserci;
- privacy e GDPR (regolamento UE 2016/679): segnala dati personali non necessari, in particolare dati sanitari, di minori o giudiziari.

Per ogni criticità scrivi il comune, il numero e la data dell'atto, il punto che non torna e il riferimento normativo. Se un controllo non è possibile perché manca il documento, dillo in modo esplicito. Chiudi ricordando che si tratta di un primo filtro, non di un parere legale.
"""


HALLEY_COMUNI = (
    "Sezze",
    "Sermoneta",
    "Priverno",
    "Norma",
    "Cisterna di Latina",
    "Rocca Massima",
)


def comuni_halley_senza_pdf(per_comune: dict) -> list[str]:
    """Comuni Halley nello zip di cui non è stato scaricato nessun PDF."""
    mancanti = []
    for nome in HALLEY_COMUNI:
        stato = per_comune.get(nome) or {}
        if int(stato.get("atti") or 0) > 0 and int(stato.get("documenti") or 0) == 0:
            mancanti.append(nome)
    return mancanti


def chiave(slug: str, item: dict) -> str:
    numero = re.sub(r"\s+", "", item.get("numero") or "").lower()
    data = item.get("data") or ""
    if numero and data:
        return f"{slug}|{numero}|{data}"
    return f"{slug}|url|{item.get('url') or ''}"


def nome_file(testo: str) -> str:
    testo = re.sub(r'[<>:"/\\|?*\s]+', "_", testo or "").strip("._")
    return testo[:80] or "documento"


def _candidati_documento(html: str) -> list[str]:
    """Link pubblici agli allegati. Halley usa mc_attachment.php, non un href .pdf."""
    pezzi = []
    for raw in re.findall(r'(?:href|onclick|action)\s*=\s*"([^"]+)"', html, flags=re.I):
        testo = raw.replace("&amp;", "&")
        pezzi.append(testo)
        pezzi.extend(re.findall(r"(?:mc_attachment|allegat\w*|download\w*)\.php\?[^'\"\s>]+", testo, flags=re.I))
    pezzi.extend(re.findall(r"(?:mc_attachment|allegat\w*)\.php\?mc=\d+", html, flags=re.I))
    return pezzi


def _link_documento(url: str) -> bool:
    low = url.lower().strip()
    if "p7m=s" in low or low.startswith("javascript:") or "window.open" in low or "(" in low:
        return False
    return "fecore02.sto" in low or "mc_attachment.php" in low or "allegat" in low or bool(
        re.search(r"\.(pdf|p7m)(\?|$)", low)
    )


def specchi_halley(url: str, fonte: str = "") -> list[str]:
    """Se l'host comunale non risponde, riprova la stessa scheda su halleyweb.com."""
    visti = []
    for candidato in (url, fonte or ""):
        if not candidato:
            continue
        parts = urllib.parse.urlsplit(candidato)
        codice = ""
        match = re.search(r"/c(\d{6})/", parts.path, flags=re.I)
        if match:
            codice = match.group(1)
        else:
            query = urllib.parse.parse_qs(parts.query)
            multi = (query.get("multiente") or [""])[0]
            if re.fullmatch(r"c\d{6}", multi, flags=re.I):
                codice = multi[1:]
        if not codice:
            continue
        originale = urllib.parse.urlsplit(url)
        coda = originale.path.split("/mc/")[-1]
        if not coda or coda == originale.path:
            continue
        specchio = f"https://www.halleyweb.com/c{codice}/mc/{coda}"
        if originale.query:
            specchio += "?" + originale.query
        if specchio not in visti and specchio != url:
            visti.append(specchio)
    return visti


def links_da_html(html: str, base: str) -> list[str]:
    trovati = []
    visti = set()
    for pezzo in _candidati_documento(html):
        if not _link_documento(pezzo):
            continue
        pieno = abs_url(base, pezzo)
        chiave = re.search(r"[?&]mc=(\d+)", pieno)
        firma = chiave.group(1) if chiave else pieno
        if firma in visti:
            continue
        visti.add(firma)
        trovati.append(pieno)
    return trovati


def links_documenti(client: Client, url: str, fonte: str = "") -> tuple[list[str], bool]:
    """Ritorna i link e se almeno una scheda ha risposto.

    Se la scheda non risponde, l'atto resta in coda: non è un documento assente.
    """
    if re.search(r"\.(pdf|p7m)(\?|$)", url, flags=re.I) or "mc_attachment.php" in url.lower():
        return [url], True
    pagine = [url] + specchi_halley(url, fonte)
    pagina_letta = False
    for pagina in pagine:
        try:
            html, final, _status = client.get(pagina)
        except (SourceError, OSError):
            continue
        pagina_letta = True
        trovati = links_da_html(html, final)
        if trovati:
            return trovati, True
    return [], pagina_letta


def segna_fatto(pagina_letta: bool, link_trovati: bool, scaricati: int, errore_rete: bool) -> bool:
    """True solo se non ha senso riprovare al giro successivo."""
    if not pagina_letta:
        return False
    if link_trovati and scaricati == 0 and errore_rete:
        return False
    return True


def scarica(client: Client, url: str):
    try:
        raw, ctype, nome, finale = client.get_bytes(url)
    except (SourceError, OSError) as exc:
        print(f"  documento non scaricato: {exc}", flush=True)
        return None
    if "html" in ctype or raw[:20].lstrip().lower().startswith(b"<!doctype") or raw[:6].lower().startswith(b"<html"):
        print("  pagina HTML, non un documento", flush=True)
        return False
    if not nome:
        path = finale.split("?")[0].rstrip("/").split("/")[-1]
        nome = urllib_unquote(path) if "." in path else "documento.pdf"
    if "." not in nome:
        if "pdf" in ctype or raw.startswith(b"%PDF"):
            nome += ".pdf"
        elif "zip" in ctype:
            nome += ".zip"
        else:
            nome += ".bin"
    return raw, nome_file(nome)


def urllib_unquote(value: str) -> str:
    from urllib.parse import unquote
    return unquote(value)


def salva_pdf(destinazione: str, raw: bytes) -> None:
    """Copia il file su disco, così resta anche se la Release non parte."""
    path = DIST / "documenti" / destinazione
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)


def main() -> int:
    if not ALBO_PATH.exists():
        print("Nessun albo salvato")
        return 0
    albo = json.loads(ALBO_PATH.read_text(encoding="utf-8"))
    snapshot = {}
    if SNAPSHOT_PATH.exists():
        try:
            snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            snapshot = {}
    gia = set(snapshot.get("chiavi") or [])
    primo = not SNAPSHOT_PATH.exists()
    nuovi = []
    for slug, info in (albo.get("comuni") or {}).items():
        for item in info.get("atti") or []:
            key = chiave(slug, item)
            if primo or key not in gia:
                nuovi.append((slug, item, key))
    oggi = datetime.now(ROME).date().isoformat()
    DIST.mkdir(parents=True, exist_ok=True)
    riepilogo = DIST / "riepilogo.json"
    if not nuovi:
        print("Nessun atto nuovo rispetto al giorno precedente")
        riepilogo.write_text(json.dumps({"zip": "", "atti": 0, "documenti": 0, "tag": ""}, indent=2), encoding="utf-8")
        return 0

    client = Client()
    client.fast = True
    client.max_attempts = 4
    client.timeout = 40
    client.label = "documenti"
    cartelle = {}
    comuni = json.loads((ROOT / "data" / "comuni.json").read_text(encoding="utf-8"))
    nomi = {item["slug"]: item["nome"] for item in comuni}
    fonti = {item["slug"]: item.get("fonte") or item.get("alboUrl") or "" for item in comuni}
    righe = []
    documenti = 0
    senza_file = 0
    da_riprovare = set()
    per_comune = {}
    fallimenti_halley = 0
    halley_spento = False
    browser = None
    if any(slug in HALLEY_BROWSER for slug, _item, _key in nuovi):
        try:
            browser = BrowserHalley()
            print("PDF Halley: Chrome headless, un solo contesto", flush=True)
        except Exception as exc:
            print(f"Browser non avviato: {exc}", flush=True)
            browser = None
    buffer = io.BytesIO()
    archivio = zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED)
    try:
        archivio.writestr("PROMPT.txt", PROMPT)
        for slug, item, key in nuovi:
            nome = nomi.get(slug, slug)
            cartella = nome_file(nome)
            usati = cartelle.setdefault(cartella, set())
            base = nome_file((item.get("numero") or "atto") + "_" + (item.get("data") or "senza-data"))
            scaricati = 0
            errore_rete = False
            client.label = nome
            url_atto = item.get("url") or ""
            usa_browser = browser is not None and slug in HALLEY_BROWSER and is_halley(url_atto)
            if usa_browser:
                if browser.spento:
                    pagina_letta, links = False, []
                    errore_rete = True
                    presi = []
                else:
                    presi, pagina_letta, errore_rete = browser.scarica_atto(item, fonti.get(slug, ""))
                    links = ["browser"] if presi or errore_rete else []
                for raw, fname in presi:
                    fname = nome_file(fname)
                    destinazione = f"{cartella}/{base}_{fname}"
                    if destinazione in usati:
                        destinazione = f"{cartella}/{base}_{scaricati + 1}_{fname}"
                    usati.add(destinazione)
                    archivio.writestr(destinazione, raw)
                    salva_pdf(destinazione, raw)
                    scaricati += 1
                    documenti += 1
            else:
                if halley_spento and is_halley(url_atto):
                    pagina_letta, links = False, []
                else:
                    links, pagina_letta = links_documenti(client, url_atto, fonti.get(slug, ""))
                if is_halley(url_atto) and not pagina_letta:
                    fallimenti_halley += 1
                    if fallimenti_halley >= 3 and not halley_spento:
                        halley_spento = True
                        print("Halley chiude la connessione: gli atti Halley rimasti restano in coda", flush=True)
                elif pagina_letta:
                    fallimenti_halley = 0
                for link in links:
                    preso = scarica(client, link)
                    if preso is None:
                        errore_rete = True
                        continue
                    if not preso:
                        continue
                    raw, fname = preso
                    destinazione = f"{cartella}/{base}_{fname}"
                    if destinazione in usati:
                        destinazione = f"{cartella}/{base}_{scaricati + 1}_{fname}"
                    usati.add(destinazione)
                    archivio.writestr(destinazione, raw)
                    salva_pdf(destinazione, raw)
                    scaricati += 1
                    documenti += 1
            fatto = segna_fatto(pagina_letta, bool(links), scaricati, errore_rete)
            if not fatto:
                da_riprovare.add(key)
            righe.append([nome, item.get("numero") or "", item.get("data") or "", item.get("titolo") or "", item.get("tipo") or "", url_atto])
            if scaricati == 0:
                senza_file += 1
            stato = per_comune.setdefault(nome, {"atti": 0, "con_file": 0, "documenti": 0})
            stato["atti"] += 1
            stato["documenti"] += scaricati
            if scaricati:
                stato["con_file"] += 1
            coda = "" if fatto else " | in coda"
            print(f"{nome} | {item.get('numero') or '-'} | file {scaricati}{coda}", flush=True)
        csv_buf = io.StringIO()
        writer = csv.writer(csv_buf)
        writer.writerow(["Comune", "numero", "data", "oggetto", "tipo", "link originale"])
        writer.writerows(righe)
        archivio.writestr("indice.csv", csv_buf.getvalue())
    finally:
        archivio.close()
        if browser:
            browser.close()

    zip_name = f"albo-{oggi}.zip"
    zip_path = DIST / zip_name
    zip_path.write_bytes(buffer.getvalue())
    chiavi = set(gia)
    # Un atto la cui scheda non ha risposto, o i cui file non si sono scaricati,
    # resta fuori dallo snapshot e viene riprovato al giro successivo.
    for _slug, _item, key in nuovi:
        if key not in da_riprovare:
            chiavi.add(key)
    SNAPSHOT_PATH.write_text(
        json.dumps({"giorno": oggi, "chiavi": sorted(chiavi)}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    mancanti = comuni_halley_senza_pdf(per_comune)
    # Un atto o un documento bastano: Halley può non consegnare nulla e lo zip si pubblica lo stesso.
    pubblica = len(righe) > 0 or documenti > 0
    riepilogo.write_text(json.dumps({
        "zip": str(zip_path.relative_to(ROOT)),
        "tag": f"albo-{oggi}",
        "bytes": zip_path.stat().st_size,
        "atti": len(righe),
        "documenti": documenti,
        "senza_file": senza_file,
        "in_coda": len(da_riprovare),
        "comuni": per_comune,
        "halley_mancanti": mancanti,
        "pubblica": pubblica,
    }, indent=2) + "\n", encoding="utf-8")
    if mancanti:
        print("PDF Halley non scaricati: " + ", ".join(mancanti), flush=True)
    if not pubblica:
        print("Nessun atto nuovo da pubblicare", flush=True)
    print(f"ZIP {zip_name} | atti={len(righe)} | documenti={documenti} | byte={zip_path.stat().st_size}", flush=True)
    for nome, stato in per_comune.items():
        print(
            f"COMUNE {nome} | atti={stato['atti']} | con_file={stato['con_file']} | documenti={stato['documenti']}",
            flush=True,
        )
    return 0


def prova_halley() -> int:
    """Scarica un allegato di prova per ciascun albo Halley, senza creare lo zip."""
    albo = json.loads(ALBO_PATH.read_text(encoding="utf-8"))
    comuni = json.loads((ROOT / "data" / "comuni.json").read_text(encoding="utf-8"))
    fonti = {item["slug"]: item.get("fonte") or "" for item in comuni}
    slugs = [
        "sezze",
        "cisterna-di-latina",
        "norma",
        "sermoneta",
        "priverno",
        "rocca-massima",
    ]
    client = Client()
    client.fast = True
    client.max_attempts = 1
    client.timeout = 20
    for slug in slugs:
        atti = (albo.get("comuni") or {}).get(slug, {}).get("atti") or []
        if not atti:
            print(f"PROVA {slug} | nessun atto")
            continue
        atto = atti[0]
        client.label = slug
        url = atto.get("url") or ""
        try:
            html, final, status = client.get(url)
        except (SourceError, OSError) as exc:
            print(f"PROVA {slug} | errore scheda | {exc}")
            continue
        low = html.lower()
        print(
            f"PROVA {slug} | HTTP {status} | byte {len(html)} | login={'password' in low or 'login' in low} | final {final[:120]}"
        )
        indizio = low.find("allegat")
        if indizio < 0:
            indizio = low.find("attachment")
        if indizio < 0:
            indizio = low.find(".pdf")
        if indizio >= 0:
            print("  HTML", " ".join(html[max(0, indizio - 80) : indizio + 180].split())[:240])
        else:
            hrefs = re.findall(r'href="([^"]+)"', html, flags=re.I)
            utili = [h for h in hrefs if not re.search(r"\.(css|js|png|gif|jpg)(\?|$)", h, re.I)][:8]
            print("  href", " | ".join(utili)[:300] or "(nessuno)")
        try:
            links, _letta = links_documenti(client, url, fonti.get(slug, ""))
        except (SourceError, OSError) as exc:
            print(f"PROVA {slug} | errore link | {exc}")
            continue
        if not links:
            print(f"PROVA {slug} | nessun link pubblico nella scheda")
            continue
        preso = scarica(client, links[0])
        if not preso:
            print(f"PROVA {slug} | link {links[0][:140]} | file non pubblico")
            continue
        raw, nome = preso
        tipo = "pdf" if raw.startswith(b"%PDF") else "altro"
        print(f"PROVA {slug} | {tipo} | {len(raw)} byte | {nome} | {links[0][:140]}")
    return 0


if __name__ == "__main__":
    if "--prova-halley" in sys.argv:
        raise SystemExit(prova_halley())
    raise SystemExit(main())
