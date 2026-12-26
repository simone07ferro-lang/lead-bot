"""Lead Bot giornaliero: Google Maps (Apify) -> bozza di sito -> Telegram.

Ogni mattina cerca attività senza sito con buone recensioni, prepara una bozza
di landing page su GitHub Pages e ti manda su Telegram scheda, idea reel e
messaggio. I messaggi li mandi tu, a mano, dopo averli controllati.
"""
import datetime
import html
import json
import os
import re
import sys
import time

import requests

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = "1597930538"
APIFY_TOKEN = os.environ["APIFY_TOKEN"]
GITHUB_TOKEN = os.environ["GITHUB_TOKEN"]
GITHUB_REPO = os.environ["GITHUB_REPOSITORY"]

# Una ricerca diversa ogni giorno, a rotazione.
RICERCHE = [
    "Toelettatura cani Torino Santa Rita",
    "Parrucchiere Torino Santa Rita",
    "Centro estetico Torino Santa Rita",
    "Nail salon Torino Santa Rita",
    "Fiorista Torino Santa Rita",
    "Pasticceria Torino Santa Rita",
    "Officina auto Torino Santa Rita",
]
MIN_RECENSIONI = 30
VOTO_MINIMO = 4.2
LEAD_AL_GIORNO = 2
POSTI_PER_RICERCA = 20  # meno posti = meno credito Apify consumato

DB_FILE = "contattati.json"
SITI_DIR = "siti"
os.makedirs(SITI_DIR, exist_ok=True)

AI_URL = "https://models.github.ai/inference/chat/completions"
AI_MODEL = "openai/gpt-4o-mini"
TG_URL = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
APIFY_URL = ("https://api.apify.com/v2/acts/compass~crawler-google-places/"
             f"run-sync-get-dataset-items?token={APIFY_TOKEN}")


def carica_db():
    if os.path.exists(DB_FILE):
        with open(DB_FILE, encoding="utf-8") as f:
            dati = json.load(f)
        # compatibile con la vecchia lista di soli nomi
        return set(dati) if isinstance(dati, list) else set(dati.get("ids", []))
    return set()


def salva_db(ids):
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump({"ids": sorted(ids)}, f, ensure_ascii=False, indent=2)


def invia_telegram(testo):
    """Testo semplice (niente Markdown: l'AI usa * e _ e Telegram rifiuterebbe il messaggio)."""
    for i in range(0, len(testo), 4000):
        r = requests.post(TG_URL, json={"chat_id": TELEGRAM_CHAT_ID, "text": testo[i:i + 4000],
                                        "disable_web_page_preview": True}, timeout=30)
        if not r.ok:
            print("Telegram errore:", r.status_code, r.text[:300], file=sys.stderr)


def chiama_ai(prompt, tentativi=3):
    headers = {"Authorization": f"Bearer {GITHUB_TOKEN}", "Content-Type": "application/json",
               "Accept": "application/vnd.github+json"}
    data = {"model": AI_MODEL, "messages": [{"role": "user", "content": prompt}], "temperature": 0.7}
    for n in range(tentativi):
        try:
            r = requests.post(AI_URL, headers=headers, json=data, timeout=120)
            if r.status_code == 429:  # limite di richieste: aspetta e riprova
                time.sleep(20 * (n + 1))
                continue
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"].strip()
        except Exception as e:  # noqa: BLE001
            print(f"AI tentativo {n + 1} fallito: {e}", file=sys.stderr)
            time.sleep(5)
    return None


def pulisci_html(testo):
    m = re.search(r"```(?:html)?\s*(.*?)```", testo, flags=re.S | re.I)
    if m:
        testo = m.group(1)
    i = testo.lower().find("<!doctype")
    if i < 0:
        i = testo.lower().find("<html")
    return testo[i:].strip() if i >= 0 else None


def aggiungi_avviso(pagina, nome):
    """Banner 'bozza non ufficiale' + niente indicizzazione su Google."""
    nome_s = html.escape(nome)
    meta = '<meta name="robots" content="noindex,nofollow">'
    banner = ('<div style="position:sticky;top:0;z-index:9999;background:#111;color:#fff;'
              'font:600 13px/1.4 system-ui,sans-serif;text-align:center;padding:8px 12px">'
              f'Bozza di proposta grafica · non è il sito ufficiale di {nome_s}</div>')
    if "<head>" in pagina:
        pagina = pagina.replace("<head>", "<head>" + meta, 1)
    else:
        pagina = meta + pagina
    pagina = re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + banner, pagina, count=1, flags=re.I)
    return pagina


def cerca_attivita(query):
    payload = {"searchStringsArray": [query], "maxCrawledPlacesPerSearch": POSTI_PER_RICERCA,
               "language": "it", "maxReviews": 5}
    r = requests.post(APIFY_URL, json=payload, timeout=330)
    r.raise_for_status()
    dati = r.json()
    return dati if isinstance(dati, list) else []


def main():
    oggi = datetime.date.today()
    query = RICERCHE[oggi.toordinal() % len(RICERCHE)]
    contattati = carica_db()
    utente_gh, nome_repo = GITHUB_REPO.split("/")

    try:
        places = cerca_attivita(query)
    except Exception as e:  # noqa: BLE001
        invia_telegram(f"⚠️ Lead bot: ricerca \"{query}\" fallita ({e}). Controlla il credito Apify.")
        return

    trovati = 0
    for place in places:
        if trovati >= LEAD_AL_GIORNO:
            break
        nome = place.get("title") or ""
        pid = place.get("placeId") or nome
        recensioni_count = place.get("reviewsCount") or 0
        voto = place.get("totalScore") or 0
        if (not nome or place.get("website") or place.get("permanentlyClosed")
                or recensioni_count < MIN_RECENSIONI or voto < VOTO_MINIMO
                or pid in contattati or nome in contattati):
            continue

        telefono = place.get("phone") or "non disponibile"
        indirizzo = place.get("address") or ""
        categoria = place.get("categoryName") or ""
        maps_url = place.get("url") or ""
        instagram = (place.get("instagrams") or ["non trovato"])[0]
        punti = "\n".join(f"- {r['text'][:300]}" for r in (place.get("reviews") or []) if r.get("text"))[:1500]
        dati = (f"Nome: {nome}\nCategoria: {categoria}\nIndirizzo: {indirizzo}\nTelefono: {telefono}\n"
                f"Voto Google: {voto}/5 ({recensioni_count} recensioni)\nLink Google Maps: {maps_url}\n"
                f"Estratti di recensioni (solo per capire i punti di forza):\n{punti}")

        risposta = chiama_ai(
            "Sei un web designer senior. Crea una landing page moderna, mobile-first, in italiano, "
            "in un UNICO file HTML con Tailwind CSS (<script src=\"https://cdn.tailwindcss.com\"></script>). "
            "Sezioni: hero, servizi tipici della categoria, 3 punti di forza ricavati dalle recensioni "
            "(riassunti con parole tue, NON citare recensioni né nomi di recensori), voto Google con link "
            "alla scheda Maps, indirizzo, telefono cliccabile e pulsante WhatsApp. "
            "Non inventare prezzi, orari, premi o testimonianze. Restituisci SOLO il codice HTML.\n\n" + dati)
        pagina = pulisci_html(risposta or "")
        if not pagina:
            print(f"Pagina non valida per {nome}, salto", file=sys.stderr)
            continue
        pagina = aggiungi_avviso(pagina, nome)

        slug = re.sub(r"[^a-z0-9]+", "-", nome.lower()).strip("-")[:60] or "attivita"
        with open(f"{SITI_DIR}/{slug}.html", "w", encoding="utf-8") as f:
            f.write(pagina)
        link_demo = f"https://{utente_gh}.github.io/{nome_repo}/{SITI_DIR}/{slug}.html"

        marketing = chiama_ai(
            f"Attività locale senza sito web:\n{dati}\n\nScrivi in italiano, in testo semplice senza "
            "asterischi né markdown:\n1) IDEA REEL (30 secondi): un gancio iniziale + 3 scene + chiusura.\n"
            "2) MESSAGGIO (WhatsApp o DM), massimo 5 righe, cordiale, da parte di Simone, studente di "
            f"Torino: complimenti per le {recensioni_count} recensioni, proponi una bozza di sito già "
            f"pronta senza impegno, con il link {link_demo}. Non inventare dettagli."
        ) or "(testo non generato oggi)"

        invia_telegram(
            f"🚀 NUOVO LEAD ({query})\n\n🏪 {nome}\n📂 {categoria}\n⭐ {voto}/5 ({recensioni_count} recensioni)\n"
            f"📍 {indirizzo}\n📞 {telefono}\n📸 IG: {instagram}\n🗺 {maps_url}\n🌐 Bozza: {link_demo}\n"
            f"(la bozza va online 1-2 minuti dopo)\n\n{marketing}\n\n"
            "✅ Prima di inviare: apri la bozza, controlla che i dati siano giusti e che non abbiano già un sito."
        )
        contattati.add(pid)
        trovati += 1

    if trovati == 0:
        invia_telegram(f"Lead bot: oggi nessuna attività adatta per \"{query}\".")
    salva_db(contattati)


if __name__ == "__main__":
    main()
