"""Lead Bot giornaliero: Google Maps (Apify) -> Telegram + leads/ultimi.json.

Ogni mattina cerca attività senza sito con buone recensioni, te le segnala su
Telegram e le salva in leads/ultimi.json. Da lì Claude, con un'attività
programmata, prepara sito demo e messaggio. I messaggi li mandi tu, a mano.
"""
import datetime
import json
import os
import sys
import time

import requests

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = "1597930538"
APIFY_TOKEN = os.environ["APIFY_TOKEN"]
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
MIN_RECENSIONI = 90
VOTO_MINIMO = 4.2
LEAD_AL_GIORNO = 2
POSTI_PER_RICERCA = 20  # meno posti = meno credito Apify consumato

DB_FILE = "contattati.json"

TG_URL = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
APIFY_URL = "https://api.apify.com/v2/acts/compass~crawler-google-places/run-sync-get-dataset-items"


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


def cerca_attivita(query):
    payload = {"searchStringsArray": [query], "maxCrawledPlacesPerSearch": POSTI_PER_RICERCA,
               "language": "it", "maxReviews": 5}
    r = requests.post(APIFY_URL, json=payload, timeout=330,
                      headers={"Authorization": f"Bearer {APIFY_TOKEN.strip()}"})
    if not r.ok:  # niente URL nel messaggio, cosi il token non finisce mai su Telegram
        try:
            motivo = r.json().get("error", {}).get("message", "")
        except ValueError:
            motivo = r.text[:200]
        raise RuntimeError(f"Apify {r.status_code}: {motivo}")
    dati = r.json()
    return dati if isinstance(dati, list) else []


LEAD_DI_OGGI = []


def elabora(query, contattati, utente_gh, nome_repo, quanti):
    """Cerca con una query e manda fino a `quanti` lead. Restituisce quanti ne ha trovati."""
    try:
        places = cerca_attivita(query)
    except Exception as e:  # noqa: BLE001
        invia_telegram(f"⚠️ Lead bot: ricerca \"{query}\" fallita ({e}). Se è 401 il token Apify è sbagliato, se è 402 è finito il credito.")
        return -1

    trovati = 0
    for place in places:
        if trovati >= quanti:
            break
        nome = place.get("title") or ""
        pid = place.get("placeId") or nome
        recensioni_count = place.get("reviewsCount") or 0
        voto = place.get("totalScore") or 0
        if (not nome or place.get("website") or place.get("permanentlyClosed")
                or recensioni_count < MIN_RECENSIONI or voto < VOTO_MINIMO
                or pid in contattati or nome in contattati):
            continue
        lead = {
            "data": datetime.date.today().isoformat(),
            "ricerca": query,
            "nome": nome,
            "place_id": pid,
            "categoria": place.get("categoryName") or "",
            "indirizzo": place.get("address") or "",
            "telefono": place.get("phone") or "",
            "voto": voto,
            "recensioni": recensioni_count,
            "maps": place.get("url") or "",
            "instagram": (place.get("instagrams") or [""])[0],
            "orari": place.get("openingHours") or [],
            "estratti_recensioni": [r["text"][:400] for r in (place.get("reviews") or []) if r.get("text")][:5],
        }
        LEAD_DI_OGGI.append(lead)
        invia_telegram(
            f"🚀 NUOVO LEAD ({query})\n\n🏪 {nome}\n📂 {lead['categoria']}\n⭐ {voto}/5 ({recensioni_count} recensioni)\n"
            f"📍 {lead['indirizzo']}\n📞 {lead['telefono'] or 'non disponibile'}\n📸 IG: {lead['instagram'] or 'non trovato'}\n"
            f"🗺 {lead['maps']}\n\n🤖 Claude prepara sito demo e messaggio tra poco: li trovi nell'app Claude."
        )
        contattati.add(pid)
        trovati += 1
    return trovati


def main():
    oggi = datetime.date.today()
    contattati = carica_db()
    utente_gh, nome_repo = GITHUB_REPO.split("/")
    manuale = (os.environ.get("RICERCA") or "").strip()
    if manuale:
        ricerche = [manuale]
    else:  # categoria del giorno, poi la successiva se non trova niente
        i = oggi.toordinal() % len(RICERCHE)
        ricerche = [RICERCHE[i], RICERCHE[(i + 1) % len(RICERCHE)]]

    totale = 0
    for query in ricerche:
        n = elabora(query, contattati, utente_gh, nome_repo, LEAD_AL_GIORNO - totale)
        if n < 0:
            break
        totale += n
        if totale >= LEAD_AL_GIORNO:
            break
    if totale == 0:
        invia_telegram("Lead bot: oggi nessuna attività adatta per " + " / ".join(f"\"{q}\"" for q in ricerche) + ".")
    salva_db(contattati)
    os.makedirs("leads", exist_ok=True)
    pacchetto = {"data": oggi.isoformat(), "lead": LEAD_DI_OGGI}
    for nome_file in (f"leads/{oggi.isoformat()}.json", "leads/ultimi.json"):
        with open(nome_file, "w", encoding="utf-8") as f:
            json.dump(pacchetto, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
