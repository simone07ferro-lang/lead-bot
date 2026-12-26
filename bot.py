import os
import json
import re
import requests

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = "1597930538"
APIFY_TOKEN = os.environ["APIFY_TOKEN"]
GITHUB_TOKEN = os.environ["GITHUB_TOKEN"]
GITHUB_REPO = os.environ["GITHUB_REPOSITORY"]

RICERCA_QUERY = "Ristoranti Torino"
MIN_RECENSIONI = 30
VOTO_MINIMO = 4.2
LEAD_AL_GIORNO = 2

DB_FILE = "contattati.json"
SITI_DIR = "siti"
os.makedirs(SITI_DIR, exist_ok=True)

if os.path.exists(DB_FILE):
    with open(DB_FILE, "r", encoding="utf-8") as f:
        contattati = json.load(f)
else:
    contattati = []

def chiama_ai_gratis(prompt):
    url = "https://models.inference.ai.azure.com/chat/completions"
    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Content-Type": "application/json"
    }
    data = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.7
    }
    res = requests.post(url, headers=headers, json=data).json()
    text = res["choices"][0]["message"]["content"]
    return re.sub(r"^```html\s*|```\s*$", "", text.strip(), flags=re.IGNORECASE)

def invia_telegram(testo):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    requests.post(url, json={
        "chat_id": TELEGRAM_CHAT_ID,
        "text": testo,
        "parse_mode": "Markdown"
    })

apify_url = f"https://api.apify.com/v2/acts/compass~crawler-google-places/run-sync-get-dataset-items?token={APIFY_TOKEN}"
payload = {
    "searchStringsArray": [RICERCA_QUERY],
    "maxCrawledPlacesPerSearch": 25,
    "language": "it",
    "maxReviews": 5
}
places = requests.post(apify_url, json=payload).json()

trovati = 0
utente_gh, nome_repo = GITHUB_REPO.split("/")

for place in places:
    if trovati >= LEAD_AL_GIORNO:
        break

    nome = place.get("title", "")
    sito = place.get("website", "")
    recensioni_count = place.get("reviewsCount", 0)
    voto = place.get("totalScore", 0)
    telefono = place.get("phone", "Non disponibile")
    indirizzo = place.get("address", "")
    categoria = place.get("categoryName", "")
    instagram = place.get("instagrams", ["Non trovato"])[0] if place.get("instagrams") else "Non trovato"

    if not sito and recensioni_count >= MIN_RECENSIONI and voto >= VOTO_MINIMO and nome not in contattati:
        recensioni_testo = "\n".join([f'- "{r["text"]}"' for r in place.get("reviews", []) if r.get("text")][:4])
        dati = f"Nome: {nome}\nCategoria: {categoria}\nIndirizzo: {indirizzo}\nTelefono: {telefono}\nVoto: {voto}/5 ({recensioni_count} recensioni)\nInstagram: {instagram}\nRecensioni:\n{recensioni_testo}"

        html_code = chiama_ai_gratis(
            f"Sei un web designer senior. Crea una landing page moderna e responsive in un UNICO file HTML con Tailwind CSS (<script src='https://cdn.tailwindcss.com'></script>). Inserisci Hero section, punti di forza dalle recensioni reali, recensioni testuali, indirizzo, telefono e tasto WhatsApp. Restituisci SOLO il codice HTML puro.\n\n{dati}"
        )

        slug = re.sub(r"[^a-zA-Z0-9]+", "-", nome.lower()).strip("-")
        file_path = f"{SITI_DIR}/{slug}.html"
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(html_code)

        link_sito_demo = f"https://{utente_gh}.github.io/{nome_repo}/{SITI_DIR}/{slug}.html"

        marketing = chiama_ai_gratis(
            f"Analizza questa attività locale senza sito web:\n{dati}\n\nGenera in italiano in modo conciso:\n1) 🎬 IDEA REEL (30 sec): Hook basato sulle recensioni + 3 scene da girare + CTA.\n2) 💬 MESSAGGIO OUTREACH (WhatsApp/DM): Max 4 righe, amichevole, complimentati per le {recensioni_count} recensioni, fai notare che manca un sito web e invia il link alla bozza già pronta: {link_sito_demo}"
        )

        msg = (
            f"🚀 *NUOVO LEAD TROVATO*\n\n"
            f"🏪 *{nome}*\n"
            f"⭐ {voto}/5 ({recensioni_count} recensioni)\n"
            f"📞 Tel: `{telefono}`\n"
            f"📸 IG: {instagram}\n"
            f"🌐 *Link Sito Demo:* {link_sito_demo}\n\n"
            f"{marketing}"
        )
        invia_telegram(msg)

        contattati.append(nome)
        trovati += 1

with open(DB_FILE, "w", encoding="utf-8") as f:
    json.dump(contattati, f, ensure_ascii=False, indent=2)
