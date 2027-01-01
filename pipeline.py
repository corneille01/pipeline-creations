"""Créations d'entreprises (Sirene) -> segment -> PDF d'offre Pelify -> lead Zoho CRM.
Pas d'envoi d'e-mail : le lead est créé avec le PDF en pièce jointe, vous envoyez depuis Zoho."""
import io, os, random, re, sys, time, datetime as dt, requests
from ddgs import DDGS
from urllib.parse import urlparse
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image

SIRENE = "https://recherche-entreprises.api.gouv.fr/search"
DEPARTEMENTS = [d for d in os.environ.get("DEPARTEMENTS", "09,31").split(",") if d]
JOURS = int(os.environ.get("JOURS", "3"))  # fenêtre glissante ; l'upsert Zoho évite les doublons
DC = os.environ.get("ZOHO_DC", "eu")
LOGO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "logo.png")  # à déposer

# Divisions NAF -> type d'offre. Tout le reste est ignoré (non pertinent).
SEGMENTS = {
    "tourisme": {"55", "56", "79", "90", "91", "93"},
    "commerce": {"47", "95", "96"},
    "services": {"62", "63", "68", "69", "70", "71", "73", "74", "81", "82", "85", "86", "88"},
}
# Tarifs : à renseigner ; vide = "sur devis" dans le PDF.
OFFRES = {
    "tourisme": ("Mise en avant de votre établissement sur Pelify",
        ["Pelify identifie films et séries et propose une carte des lieux de tournage et des parcours touristiques.",
         "Votre établissement apparaît sur la carte, auprès de visiteurs qui préparent une sortie ou un séjour.",
         "Fiche dédiée, lien de réservation ou de contact, visibilité sur plusieurs langues (français, anglais, espagnol, allemand, chinois)."], ""),
    "commerce": ("Pack visibilité locale",
        ["Création et optimisation de votre fiche Google, pour apparaître dans les recherches autour de vous.",
         "Réponses aux avis clients et QR code pour en collecter davantage.",
         "Site de présentation simple, rapide et lisible sur mobile."], ""),
    "services": ("Site web et outils numériques sur mesure",
        ["Site vitrine ou outil métier (formulaire, suivi, tableau de bord) adapté à votre activité.",
         "Mise en ligne rapide, données hébergées en Europe, évolutif.",
         "Un interlocuteur unique, de la conception à la maintenance."], ""),
}

def segment(naf):
    div = (naf or "")[:2]
    return next((s for s, divs in SEGMENTS.items() if div in divs), None)

def fetch(depuis, jusqu_a):
    for dep in DEPARTEMENTS:
        page = 1
        while True:
            r = requests.get(SIRENE, params={"date_creation_min": depuis, "date_creation_max": jusqu_a,
                "departement": dep, "etat_administratif": "A", "per_page": 25, "page": page}, timeout=30)
            r.raise_for_status()
            res = r.json().get("results", [])
            yield from res
            if len(res) < 25:
                break
            page += 1

def pdf(seg, nom):
    titre, points, prix = OFFRES[seg]
    st = getSampleStyleSheet()
    flow = [Image(LOGO, width=120, height=40, kind="proportional", hAlign="LEFT"), Spacer(1, 8)] if os.path.exists(LOGO) else []
    flow += [Paragraph(titre, st["Title"]), Paragraph(f"Proposition pour {nom}", st["Heading3"]), Spacer(1, 12)]
    flow += [Paragraph("• " + p, st["BodyText"]) for p in points]
    flow += [Spacer(1, 12), Paragraph(f"Tarif : {prix or 'sur devis'}", st["BodyText"]),
             Paragraph("Contact : Corneille Ehou · +33 7 80 79 18 11 · contact@pelify.app · www.pelify.app", st["BodyText"]),
             Paragraph("Vous recevez ce document en tant que professionnel nouvellement immatriculé. Pour ne plus être contacté, répondez « stop » à contact@pelify.app.", st["Italic"])]
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4).build(flow)
    return buf.getvalue()

# Seules les adresses « de fonction » sont gardées (RGPD) : jamais prenom.nom@ ni webmail grand public.
ROLES = ("contact", "info", "infos", "bonjour", "hello", "accueil", "reservation", "reservations", "commercial",
         "secretariat", "administration", "agence", "boutique", "commande", "commandes", "devis", "direction", "cabinet")
ANNUAIRES = ("pagesjaunes", "societe.com", "pappers", "facebook", "instagram", "linkedin", "tripadvisor", "google", "mappy",
             "verif.com", "infogreffe", "manageo", "kompass", "yelp", "youtube", "annuaire", "entreprises.lefigaro", "mapado")

def emails_from(html, domaine):
    """Adresses de fonction du même domaine que le site ; contact@/info@ d'abord."""
    trouves = {m.lower() for m in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", html)}
    bons = [m for m in trouves if m.split("@")[1].removeprefix("www.") == domaine
            and re.sub(r"\d+$", "", m.split("@")[0]) in ROLES]
    return sorted(bons, key=lambda m: (not m.startswith("contact@"), m))

def trouver_contact(nom, commune):
    """Site via DuckDuckGo puis e-mail de fonction sur l'accueil ou /contact. shortcut: vide si rien de sûr trouvé, à saisir dans Zoho."""
    mot = re.sub(r"\W+", "", nom.split()[0].lower())
    try:
        time.sleep(random.uniform(3, 4))  # DuckDuckGo tolère ~1 requête / 2 s ; 3-4 s garde une marge
        for r in DDGS().text(f"{nom} {commune}", region="fr-fr", max_results=5):
            site = r["href"]
            if any(x in site for x in ANNUAIRES):
                continue
            racine = "{0.scheme}://{0.netloc}".format(urlparse(site))
            domaine = urlparse(site).netloc.removeprefix("www.")
            accueil = requests.get(racine, timeout=15, headers={"User-Agent": "Mozilla/5.0"}).text
            if mot not in re.sub(r"\W+", "", accueil.lower()):
                continue  # ce n'est pas le bon établissement
            pages = [accueil]
            try:
                pages.append(requests.get(racine + "/contact", timeout=15, headers={"User-Agent": "Mozilla/5.0"}).text)
            except requests.RequestException:
                pass
            mails = emails_from(" ".join(pages), domaine)
            return racine, (mails[0] if mails else None)
    except Exception:  # DuckDuckGo limité ou site injoignable : on laisse vide
        pass
    return None, None

def zoho_token():
    r = requests.post(f"https://accounts.zoho.{DC}/oauth/v2/token", data={
        "refresh_token": os.environ["ZOHO_REFRESH_TOKEN"], "client_id": os.environ["ZOHO_CLIENT_ID"],
        "client_secret": os.environ["ZOHO_CLIENT_SECRET"], "grant_type": "refresh_token"}, timeout=30)
    r.raise_for_status()
    return {"Authorization": "Zoho-oauthtoken " + r.json()["access_token"]}

def to_lead(e, seg):
    s = e.get("siege") or {}
    dirs = [d for d in e.get("dirigeants") or [] if d.get("nom")]
    nom = (dirs[0]["nom"].title() if dirs else "Dirigeant")
    return {"Company": e["nom_complet"][:100], "Last_Name": nom,
            "First_Name": (dirs[0].get("prenoms") or "").split(",")[0].title() if dirs else "",
            "City": s.get("libelle_commune"), "Zip_Code": s.get("code_postal"), "Street": s.get("adresse"),
            "Lead_Source": "Sirene", "Lead_Status": "Not Contacted",
            "Description": f"SIREN {e['siren']} | NAF {e.get('activite_principale')} | créée le {e.get('date_creation')} | offre : {seg}"}

def run():
    fin = dt.date.today()
    h = zoho_token()
    base = f"https://www.zohoapis.{DC}/crm/v6/Leads"
    n = 0
    for e in fetch((fin - dt.timedelta(days=JOURS)).isoformat(), fin.isoformat()):
        seg = segment(e.get("activite_principale"))
        if not seg:
            continue
        r = requests.post(base + "/upsert", headers=h, timeout=30,
            json={"data": [to_lead(e, seg)], "duplicate_check_fields": ["Company", "City"]})
        r.raise_for_status()
        d = r.json()["data"][0]
        if d["status"] != "success":
            print("Zoho:", d.get("code"), d.get("message"), file=sys.stderr); continue
        if d["action"] == "insert":  # recherche web et PDF seulement pour les nouveaux leads
            lid = d["details"]["id"]
            site, mail = trouver_contact(e["nom_complet"], (e.get("siege") or {}).get("libelle_commune", ""))
            if site or mail:
                requests.put(base, headers=h, timeout=30, json={"data": [{"id": lid, **{k: v for k, v in {"Website": site, "Email": mail}.items() if v}}]}).raise_for_status()
            requests.post(f"{base}/{lid}/Attachments", headers=h, timeout=60,
                files={"file": (f"Offre_Pelify_{seg}.pdf", pdf(seg, e["nom_complet"]), "application/pdf")}).raise_for_status()
            n += 1
    print(f"{n} nouveaux leads créés")

if __name__ == "__main__":
    run()
