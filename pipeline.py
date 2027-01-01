#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PELIFY — Prospection d'entreprises France + Bénin
Créations récentes -> qualification par activité -> PDF d'offre -> lead Zoho CRM.
Aucun e-mail n'est envoyé automatiquement.

IMPORTANT :
- France : API publique Recherche d'entreprises.
- Bénin : connecteur APIEx/RCCM désactivé par défaut. Activer uniquement après
  obtention de la documentation, des identifiants et de l'autorisation de réutilisation.
- Les URL techniques communautaires précédemment repérées ne sont PAS considérées
  comme une API publique garantie. Configurez BENIN_API_URL seulement après validation.
"""

import csv
import io
import os
import re
import sys
import time
import random
import logging
import datetime as dt
from urllib.parse import urlparse, urljoin

import requests
from ddgs import DDGS
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Image, ListFlowable, ListItem
)

# ============================================================
# CONFIGURATION
# ============================================================

SIRENE_URL = "https://recherche-entreprises.api.gouv.fr/search"

# Connecteur béninois : URL fournie par APIEx après autorisation.
# Ne pas renseigner une URL non documentée ou non autorisée.
BENIN_API_URL = os.environ.get("BENIN_API_URL", "").strip()
BENIN_API_TOKEN = os.environ.get("BENIN_API_TOKEN", "").strip()
BENIN_ENABLED = os.environ.get("BENIN_ENABLED", "false").lower() == "true"
# Source CSV (export autorisé de l'APIEx/RCCM, annonces légales ou données achetées) : fichier du dépôt ou lien public.
BENIN_CSV = os.environ.get("BENIN_CSV", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "benin.csv"))
BENIN_CSV_URL = os.environ.get("BENIN_CSV_URL", "").strip()

# Annuaire officiel pour consultation humaine (pas présumé être une API).
BENIN_ANNUAIRE = "https://monentreprise.bj/annuaire"
BENIN_PORTAIL = "https://monentreprise.bj"

# Couverture France : départements métropolitains, Corse et DROM.
# Le code 20 est remplacé par 2A et 2B.
DEPARTEMENTS_FR = (
    [f"{i:02d}" for i in range(1, 96) if i != 20]
    + ["2A", "2B", "971", "972", "973", "974", "976"]
)

_raw_deps = os.environ.get("DEPARTEMENTS", "TOUS").strip().upper()
if _raw_deps in {"TOUS", "FRANCE", "ALL"}:
    DEPARTEMENTS = DEPARTEMENTS_FR
else:
    DEPARTEMENTS = [x.strip().upper() for x in _raw_deps.split(",") if x.strip()]

PAYS = [x.strip().upper() for x in os.environ.get("PAYS", "FR,BJ").split(",") if x.strip()]
JOURS = max(1, int(os.environ.get("JOURS", "3")))
PER_PAGE = min(25, max(1, int(os.environ.get("PER_PAGE", "25"))))
REQUEST_TIMEOUT = int(os.environ.get("REQUEST_TIMEOUT", "30"))
PAUSE_API = float(os.environ.get("PAUSE_API", "0.35"))
ZOHO_DC = os.environ.get("ZOHO_DC", "eu").strip()
# Entrepreneurs individuels : le nom de l'entreprise est un nom de personne -> exclus par défaut (RGPD, volume).
EXCLURE_EI = os.environ.get("EXCLURE_EI", "true").lower() == "true"
# Plafond de nouveaux leads par exécution : protège le quota Zoho et évite le blocage DuckDuckGo.
MAX_NOUVEAUX = int(os.environ.get("MAX_NOUVEAUX", "100"))
LOGO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "logo.png")

# Zoho OAuth variables required:
# ZOHO_REFRESH_TOKEN, ZOHO_CLIENT_ID, ZOHO_CLIENT_SECRET
# Optional: ZOHO_MODULE (default Leads)

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s | %(levelname)s | %(message)s"
)
log = logging.getLogger("pelify-prospection")

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "PELIFY-Prospection/1.0 (contact@pelify.app)"})


# ============================================================
# CATALOGUE COMMERCIAL PELIFY
# (titre, liste de prestations, tarif)
# ============================================================

OFFRES = {
    "automatisation": (
        "Automatisation des tâches et des processus",
        [
            "Analyse de votre organisation et identification des tâches répétitives pouvant être automatisées.",
            "Automatisation des tâches administratives et commerciales : saisie, classement, traitement des demandes, notifications et relances.",
            "Centralisation des demandes clients, formulaires, commandes et informations provenant de différents canaux.",
            "Création de workflows pour connecter vos logiciels et outils existants, limiter les doubles saisies et fluidifier les échanges.",
            "Automatisation de la création de documents, devis, comptes rendus, synthèses et rapports.",
            "Mise en place d'assistants numériques pour faciliter la recherche, le classement et le traitement des informations.",
            "Automatisation du suivi des prospects, des clients, des rendez-vous et des dossiers.",
            "Accompagnement à la prise en main, maintenance et amélioration des automatisations."
        ],
        ""
    ),
    "gestion": (
        "Outils de gestion et pilotage d'activité",
        [
            "Conception de tableaux de bord pour suivre vos ventes, clients, stocks, activités et performances.",
            "Centralisation, organisation et fiabilisation de vos données professionnelles.",
            "Développement d'outils de gestion adaptés à votre activité et à vos méthodes de travail.",
            "Création de systèmes de suivi des clients, prospects, commandes, dossiers, projets et interventions.",
            "Automatisation de vos indicateurs, rapports d'activité et tableaux de suivi.",
            "Analyse de vos données pour mieux comprendre votre activité et faciliter la prise de décision.",
            "Mise en place de solutions de reporting et de visualisation des données.",
            "Accompagnement dans l'amélioration de vos processus de gestion."
        ],
        ""
    ),
    "developpement_web": (
        "Développement web et solutions numériques sur mesure",
        [
            "Création de sites vitrines professionnels, modernes, rapides et adaptés aux mobiles.",
            "Développement de plateformes web, applications métier et espaces professionnels personnalisés.",
            "Conception de formulaires, systèmes de réservation, demandes de devis et interfaces de suivi.",
            "Développement de solutions de gestion adaptées à vos besoins : clients, commandes, activités et dossiers.",
            "Intégration de bases de données, API et outils numériques pour faire communiquer vos applications.",
            "Création d'espaces d'administration pour gérer facilement vos contenus et vos informations.",
            "Conception de solutions évolutives, avec hébergement en Europe lorsque cela correspond au projet.",
            "Mise en ligne, accompagnement technique, maintenance et évolution des solutions développées."
        ],
        ""
    ),
    "visibilite": (
        "Visibilité locale et communication numérique",
        [
            "Création ou optimisation de votre fiche Google Business Profile pour améliorer votre présence dans les recherches locales.",
            "Amélioration de la présentation de votre entreprise : description, photos, services, horaires et coordonnées.",
            "Accompagnement dans la gestion des avis clients et mise en place de QR codes pour faciliter leur collecte.",
            "Création de supports numériques pour présenter vos produits, services et réalisations.",
            "Mise en place de formulaires de contact et de demande de devis pour faciliter l'acquisition de nouveaux clients.",
            "Optimisation de votre site et de vos contenus pour améliorer leur visibilité sur les moteurs de recherche.",
            "Accompagnement dans le développement de votre présence numérique et de votre communication en ligne."
        ],
        ""
    ),
    "tourisme": (
        "Visibilité et attractivité touristique sur Pelify",
        [
            "Mise en avant de votre établissement sur la plateforme Pelify auprès des visiteurs et voyageurs.",
            "Présence sur une carte touristique permettant de découvrir les établissements, activités et lieux à proximité.",
            "Création d'une fiche dédiée présentant votre établissement, vos services, vos photos et vos coordonnées.",
            "Intégration d'un lien vers votre site internet, votre système de réservation ou votre moyen de contact.",
            "Visibilité auprès des visiteurs qui recherchent des lieux à découvrir, des activités et des expériences touristiques.",
            "Possibilité d'associer votre établissement à des itinéraires et parcours de découverte.",
            "Valorisation de votre activité auprès d'une audience internationale grâce aux versions française, anglaise, espagnole, allemande et chinoise.",
            "Accompagnement à la valorisation numérique de votre établissement et de votre territoire."
        ],
        ""
    ),
    "donnees": (
        "Analyse de données et aide à la décision",
        [
            "Collecte, nettoyage, structuration et organisation de vos données professionnelles.",
            "Consolidation de données issues de fichiers Excel, logiciels métiers et différentes sources.",
            "Création de tableaux de bord interactifs pour suivre vos indicateurs clés.",
            "Analyse des ventes, de la clientèle, de la fréquentation et des performances de votre activité.",
            "Identification des tendances, évolutions et points d'amélioration à partir de vos données.",
            "Automatisation de la production de rapports et de synthèses périodiques.",
            "Cartographie et représentation géographique de vos données lorsque cela présente un intérêt pour votre activité.",
            "Mise à disposition d'indicateurs compréhensibles pour faciliter vos décisions."
        ],
        ""
    ),
    "accompagnement": (
        "Conseil et accompagnement à la transformation numérique",
        [
            "Diagnostic de votre organisation et de vos outils numériques existants.",
            "Identification des tâches pouvant être simplifiées, digitalisées ou automatisées.",
            "Analyse de vos besoins et proposition de solutions adaptées à votre activité et à votre budget.",
            "Accompagnement dans le choix et la mise en place de logiciels et d'outils numériques.",
            "Amélioration de vos méthodes de travail, de la circulation des informations et de la gestion des données.",
            "Formation et accompagnement à la prise en main des solutions déployées.",
            "Suivi des solutions mises en place et propositions d'amélioration.",
            "Assistance technique et accompagnement dans l'évolution de votre environnement numérique."
        ],
        ""
    ),
    "associations": (
        "Digitalisation et gestion des associations",
        [
            "Création de formulaires d'adhésion, d'inscription et de collecte d'informations.",
            "Centralisation et gestion des adhérents, bénévoles, bénéficiaires et partenaires.",
            "Développement d'outils de suivi des activités, projets et interventions.",
            "Automatisation des confirmations, notifications, rappels et communications.",
            "Création de tableaux de bord pour suivre les activités et les résultats des projets.",
            "Automatisation de la production de bilans, rapports d'activité et documents de suivi.",
            "Développement de solutions numériques adaptées aux besoins et aux moyens des associations."
        ],
        ""
    ),
}

# ============================================================
# CLASSIFICATION NAF
# Tous les grands secteurs NAF (divisions 01 à 99) sont couverts.
# Chaque division est rattachée à une offre principale.
# La classification est une règle de prospection, pas un diagnostic
# certain du besoin réel de l'entreprise.
# ============================================================

NAF_TO_OFFER = {
    # Agriculture, sylviculture, pêche
    **{x: "gestion" for x in ("01", "02", "03")},
    # Industries extractives et manufacturières
    **{x: "automatisation" for x in (
        "05", "06", "07", "08", "09", "10", "11", "12", "13", "14",
        "15", "16", "17", "18", "19", "20", "21", "22", "23", "24",
        "25", "26", "27", "28", "29", "30", "31", "32", "33"
    )},
    # Energie, eau, déchets, environnement
    **{x: "automatisation" for x in ("35", "36", "37", "38", "39")},
    # Construction et immobilier
    **{x: "gestion" for x in ("41", "42", "43", "68")},
    # Commerce, réparation
    **{x: "visibilite" for x in ("45", "46", "47", "95")},
    # Transport, logistique, poste
    **{x: "automatisation" for x in ("49", "50", "51", "52", "53")},
    # Hébergement, restauration, tourisme
    **{x: "tourisme" for x in ("55", "56", "79")},
    # Information, médias, télécommunications, informatique
    **{x: "developpement_web" for x in ("58", "59", "60", "61", "62", "63")},
    # Finance, assurance
    **{x: "donnees" for x in ("64", "65", "66")},
    # Activités juridiques, comptables, sièges, conseil, ingénierie
    **{x: "gestion" for x in ("69", "70", "71", "72", "73", "74", "75")},
    # Services administratifs, intérim, location, sécurité, nettoyage
    **{x: "automatisation" for x in ("77", "78", "80", "81", "82")},
    # Enseignement, santé, action sociale
    **{x: "gestion" for x in ("85", "86", "87", "88")},
    # Arts, spectacles, loisirs, associations
    **{x: "tourisme" for x in ("90", "91", "92", "93")},
    "94": "associations",
    # Autres services, activités des ménages et extra-territoriales
    **{x: "visibilite" for x in ("96",)},
}

# Administration publique, ménages employeurs, activités extra-territoriales : hors cible.
NAF_SKIP = {"84", "97", "98", "99"}


def offer_for_naf(naf):
    """Retourne l'offre principale associée à la division NAF."""
    naf = (naf or "").strip()
    if len(naf) < 2:
        return "accompagnement"
    if naf[:2] in NAF_SKIP:
        return None
    return NAF_TO_OFFER.get(naf[:2], "accompagnement")


# ============================================================
# OUTILS GÉNÉRAUX
# ============================================================

def safe_text(value, default=""):
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return default
    return str(value).strip()


def clean_html_text(value):
    return re.sub(r"<[^>]+>", " ", safe_text(value))


def parse_date(value):
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def get_json(url, params=None, headers=None, timeout=REQUEST_TIMEOUT):
    response = SESSION.get(url, params=params, headers=headers, timeout=timeout)
    response.raise_for_status()
    return response.json()


# ============================================================
# FRANCE — API RECHERCHE D'ENTREPRISES
# ============================================================

def fetch_france(date_min, date_max):
    """
    Parcourt tous les départements configurés.
    L'API peut renvoyer plusieurs pages : on les parcourt toutes.
    """
    for dep in DEPARTEMENTS:
        page = 1
        while True:
            params = {
                "date_creation_min": date_min,
                "date_creation_max": date_max,
                "departement": dep,
                "etat_administratif": "A",
                "per_page": PER_PAGE,
                "page": page,
            }
            try:
                payload = get_json(SIRENE_URL, params=params)
            except requests.RequestException as exc:
                log.warning("France | département %s | page %s | %s", dep, page, exc)
                break

            results = payload.get("results") or []
            if not results:
                break

            for item in results:
                yield normalize_france(item, dep)

            if len(results) < PER_PAGE:
                break

            page += 1
            time.sleep(PAUSE_API)


def normalize_france(item, dep):
    siege = item.get("siege") or {}
    return {
        "country": "FR",
        "company": safe_text(item.get("nom_complet"), "Entreprise sans nom"),
        "legal_id": safe_text(item.get("siren")),
        "establishment_id": safe_text(siege.get("siret")),
        "naf": safe_text(item.get("activite_principale") or siege.get("activite_principale")),
        "creation_date": safe_text(item.get("date_creation")),
        "city": safe_text(siege.get("libelle_commune")),
        "postal_code": safe_text(siege.get("code_postal")),
        "street": safe_text(siege.get("adresse")),
        "department": dep,
        "region": "",
        "website": "",
        "email": "",
        "legal_form": safe_text(item.get("nature_juridique")),
        "source": "API Recherche d'entreprises",
        "raw": item,
    }


# ============================================================
# BENIN — CONNECTEUR APIEx / RCCM
# ============================================================

def normalize_benin_record(item):
    """
    Normalisation volontairement tolérante : les noms exacts des champs
    doivent être ajustés à la documentation fournie par l'APIEx.
    """
    return {
        "country": "BJ",
        "company": safe_text(
            item.get("denomination")
            or item.get("raison_sociale")
            or item.get("nom")
            or item.get("name"),
            "Entreprise béninoise"
        ),
        "legal_id": safe_text(item.get("ifu") or item.get("IFU") or item.get("rccm")),
        "establishment_id": safe_text(item.get("rccm") or item.get("RCCM")),
        "naf": safe_text(item.get("code_activite") or item.get("secteur") or item.get("activite")),
        "creation_date": safe_text(item.get("date_creation") or item.get("date_immatriculation")),
        "city": safe_text(item.get("commune") or item.get("ville") or item.get("localite")),
        "postal_code": safe_text(item.get("code_postal")),
        "street": safe_text(item.get("adresse") or item.get("siege_social")),
        "department": "",
        "region": safe_text(item.get("departement") or item.get("region")),
        "website": safe_text(item.get("site_web") or item.get("website")),
        "email": safe_text(item.get("email") or item.get("courriel")),
        "source": "APIEx/RCCM (connecteur autorisé)",
        "raw": item,
    }


def offer_for_text(text):
    """Bénin : pas de code NAF, on classe l'activité décrite en texte libre par mots-clés."""
    t = (text or "").lower()
    for offer, mots in BENIN_MOTS:
        if any(m in t for m in mots):
            return offer
    return "accompagnement"


BENIN_MOTS = (
    ("tourisme", ("hôtel", "hotel", "restaur", "tourisme", "voyage", "hébergement", "auberge", "maquis", "loisir", "événement", "evenement")),
    ("associations", ("association", "ong", "fondation", "coopérative", "cooperative")),
    ("developpement_web", ("informatique", "logiciel", "numérique", "numerique", "web", "digital", "télécom", "telecom")),
    ("visibilite", ("commerce", "boutique", "vente", "négoce", "negoce", "import", "export", "pharmacie", "beauté", "coiffure")),
    ("gestion", ("construction", "btp", "immobilier", "agricult", "élevage", "elevage", "santé", "sante", "clinique", "école", "ecole", "formation", "conseil", "cabinet", "comptab")),
    ("automatisation", ("transport", "logistique", "industrie", "fabrication", "production", "énergie", "energie", "nettoyage", "sécurité", "securite")),
)


def fetch_benin_csv(date_min):
    """Lit le CSV (lien public ou fichier data/benin.csv). En-têtes reconnus : denomination, ifu, rccm,
    date_creation, commune, adresse, activite, email, site_web (voir normalize_benin_record)."""
    if BENIN_CSV_URL:
        response = SESSION.get(BENIN_CSV_URL, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        text = response.content.decode("utf-8-sig")
    elif os.path.exists(BENIN_CSV):
        text = open(BENIN_CSV, encoding="utf-8-sig").read()
    else:
        return False
    for row in csv.DictReader(io.StringIO(text)):
        item = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        created = parse_date(item.get("date_creation") or item.get("date_immatriculation"))
        if created and created < dt.date.fromisoformat(date_min):
            continue  # déjà traité lors d'une exécution précédente
        yield normalize_benin_record(item)
    return True


def fetch_benin(date_min, date_max):
    """
    Connecteur désactivé par défaut.
    BENIN_API_URL doit être une URL officielle documentée et autorisée.
    L'API doit retourner une liste JSON ou un objet contenant results/data.
    """
    if not BENIN_ENABLED:
        log.info("Bénin ignoré : BENIN_ENABLED=false.")
        return

    if BENIN_CSV_URL or os.path.exists(BENIN_CSV):
        yield from fetch_benin_csv(date_min)
        return

    if not BENIN_API_URL:
        log.warning("Bénin activé mais BENIN_API_URL est vide : aucun appel effectué.")
        return

    headers = {"Accept": "application/json"}
    if BENIN_API_TOKEN:
        headers["Authorization"] = f"Bearer {BENIN_API_TOKEN}"

    page = 1
    while True:
        params = {
            "date_creation_min": date_min,
            "date_creation_max": date_max,
            "page": page,
            "per_page": PER_PAGE,
        }
        try:
            payload = get_json(BENIN_API_URL, params=params, headers=headers)
        except requests.RequestException as exc:
            log.error("Bénin | erreur APIEx/RCCM : %s", exc)
            return

        if isinstance(payload, list):
            results = payload
        elif isinstance(payload, dict):
            results = payload.get("results") or payload.get("data") or payload.get("items") or []
        else:
            results = []

        if not results:
            break

        for item in results:
            if isinstance(item, dict):
                yield normalize_benin_record(item)

        if len(results) < PER_PAGE:
            break

        page += 1
        time.sleep(PAUSE_API)


# ============================================================
# RECHERCHE DE CONTACT PROFESSIONNEL
# ============================================================

ROLE_MAILBOXES = {
    "contact", "info", "infos", "bonjour", "hello", "accueil",
    "reservation", "reservations", "commercial", "secretariat",
    "administration", "agence", "boutique", "commande", "commandes",
    "devis", "direction", "cabinet", "ventes", "sales", "support"
}

DIRECTORIES_TO_SKIP = (
    "pagesjaunes", "societe.com", "pappers", "facebook", "instagram",
    "linkedin", "tripadvisor", "google", "mappy", "verif.com",
    "infogreffe", "manageo", "kompass", "yelp", "youtube",
    "annuaire", "lefigaro", "mapado"
)


def extract_role_emails(html, domain):
    found = {
        x.lower()
        for x in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", html or "")
    }
    valid = []
    for address in found:
        local, _, mail_domain = address.partition("@")
        mailbox = re.sub(r"\d+$", "", local)
        if mail_domain.removeprefix("www.") == domain and mailbox in ROLE_MAILBOXES:
            valid.append(address)
    return sorted(valid, key=lambda x: (not x.startswith("contact@"), x))


def find_professional_contact(company, city, country):
    """
    Recherche un site et une adresse générique de fonction.
    Aucun email nominatif ni webmail personnel n'est collecté.
    Recherche web best-effort : si échec, champs laissés vides.
    """
    region = "fr-fr" if country == "FR" else "wt-wt"
    query = f'"{company}" {city} site officiel'
    try:
        time.sleep(random.uniform(2.5, 3.5))
        search_results = list(DDGS().text(query, region=region, max_results=6))
    except Exception as exc:
        log.info("Recherche web indisponible pour %s : %s", company, exc)
        return None, None

    for result in search_results:
        candidate = result.get("href") or ""
        parsed = urlparse(candidate)
        domain = (parsed.netloc or "").lower().removeprefix("www.")
        if not domain or any(x in domain for x in DIRECTORIES_TO_SKIP):
            continue
        if parsed.scheme not in {"http", "https"}:
            continue

        root = f"{parsed.scheme}://{parsed.netloc}"
        try:
            home_resp = SESSION.get(root, timeout=12)
            if home_resp.status_code >= 400:
                continue
            home = home_resp.text
            pages = [home]
            for path in ("/contact", "/contactez-nous", "/nous-contacter"):
                try:
                    resp = SESSION.get(urljoin(root, path), timeout=8)
                    if resp.ok:
                        pages.append(resp.text)
                except requests.RequestException:
                    pass

            emails = extract_role_emails("\n".join(pages), domain)
            return root, (emails[0] if emails else None)
        except requests.RequestException:
            continue

    return None, None


# ============================================================
# PDF COMMERCIAL
# ============================================================

def make_offer_pdf(offer_key, company, country, city=""):
    title, points, price = OFFRES[offer_key]
    buffer = io.BytesIO()
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="PelifyBody",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=14,
        spaceAfter=5,
    ))
    styles.add(ParagraphStyle(
        name="PelifySmall",
        parent=styles["BodyText"],
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#555555"),
    ))

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"Proposition Pelify - {title}",
        author="PELIFY",
    )

    story = []
    if os.path.exists(LOGO):
        try:
            story += [Image(LOGO, width=42 * mm, height=18 * mm, kind="proportional"), Spacer(1, 5 * mm)]
        except Exception:
            pass

    story.append(Paragraph("PELIFY", styles["Heading2"]))
    story.append(Paragraph(title, styles["Title"]))
    destination = "Bénin" if country == "BJ" else "France"
    client_line = f"Proposition de présentation pour {company}"
    if city:
        client_line += f" — {city}"
    story.append(Paragraph(client_line, styles["Heading3"]))
    story.append(Paragraph(f"Zone de prospection : {destination}", styles["PelifySmall"]))
    story.append(Spacer(1, 7 * mm))

    story.append(Paragraph(
        "Le numérique au service de votre activité.",
        ParagraphStyle(
            "PelifyTagline", parent=styles["Heading2"],
            textColor=colors.HexColor("#1B4965"), spaceAfter=8
        )
    ))
    story.append(Paragraph(
        "PELIFY accompagne les entreprises dans l'automatisation de leurs tâches, "
        "la gestion de leurs données, le développement de leurs outils numériques "
        "et leur visibilité en ligne.",
        styles["PelifyBody"]
    ))
    story.append(Spacer(1, 4 * mm))

    bullets = [
        ListItem(Paragraph(point, styles["PelifyBody"]), bulletColor=colors.HexColor("#1B4965"))
        for point in points
    ]
    story.append(ListFlowable(
        bullets, bulletType="bullet", leftIndent=14, bulletFontSize=7,
        bulletOffsetY=2, spaceAfter=8
    ))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(f"<b>Tarif :</b> {price or 'Sur devis'}", styles["PelifyBody"]))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        "<b>PELIFY</b><br/>"
        "Corneille Ehou<br/>"
        "+33 7 80 79 18 11<br/>"
        "contact@pelify.app<br/>"
        "https://www.pelify.app",
        styles["PelifyBody"]
    ))
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph(
        "Vous recevez cette proposition dans un contexte de prospection professionnelle. "
        "Vous pouvez vous opposer à toute nouvelle sollicitation en écrivant à "
        "contact@pelify.app. Les coordonnées utilisées doivent être des coordonnées "
        "professionnelles publiquement accessibles.",
        styles["PelifySmall"]
    ))

    doc.build(story)
    return buffer.getvalue()


# ============================================================
# ZOHO CRM
# ============================================================

def zoho_api_base():
    return f"https://www.zohoapis.{ZOHO_DC}/crm/v6"


def zoho_headers():
    import hashlib

    names = ("ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN")
    values = {n: os.environ.get(n, "").strip().strip("\"'").strip() for n in names}
    missing = [n for n, v in values.items() if not v]
    if missing:
        raise RuntimeError("Variables Zoho manquantes : " + ", ".join(missing))

    for n, v in values.items():
        logging.info("%s : %d car. %s", n, len(v), hashlib.sha256(v.encode()).hexdigest()[:8])

    response = SESSION.post(
        f"https://accounts.zoho.{ZOHO_DC}/oauth/v2/token",
        data={
            "refresh_token": values["ZOHO_REFRESH_TOKEN"],
            "client_id": values["ZOHO_CLIENT_ID"],
            "client_secret": values["ZOHO_CLIENT_SECRET"],
            "grant_type": "refresh_token",
        },
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    token = response.json().get("access_token")
    if not token:
        raise RuntimeError(f"Zoho n'a pas renvoyé d'access_token : {response.text[:300]}")
    return {"Authorization": f"Zoho-oauthtoken {token}"}




def build_zoho_lead(company):
    country = company["country"]
    legal_id = company.get("legal_id") or "Non renseigné"
    naf = company.get("naf") or "Non renseigné"
    offer = offer_for_naf(naf) if country == "FR" else offer_for_text(naf)

    # Zoho exige Last_Name. On utilise le nom de l'entreprise plutôt que
    # d'importer inutilement le nom d'une personne physique dirigeante.
    last_name = (company.get("company") or "Entreprise")[:80]

    description = (
        f"Pays : {country} | Identifiant légal : {legal_id} | "
        f"Identifiant établissement : {company.get('establishment_id') or 'N/A'} | "
        f"Activité/NAF : {naf} | Date de création : "
        f"{company.get('creation_date') or 'Non renseignée'} | "
        f"Source : {company.get('source')} | offre : {offer}"
    )

    lead = {
        "Company": (company.get("company") or "Entreprise")[:100],
        "Last_Name": last_name,
        "Lead_Source": "Web Research",
        "Lead_Status": "Not Contacted",
        "Description": description[:32000],
    }

    optional_fields = {
        "City": company.get("city"),
        "Zip_Code": company.get("postal_code"),
        "Street": company.get("street"),
        "Website": company.get("website"),
        "Email": company.get("email"),
        "Country": "France" if country == "FR" else "Bénin",
    }
    lead.update({k: v for k, v in optional_fields.items() if v})

    return lead, offer


def zoho_upsert(headers, lead):
    module = os.environ.get("ZOHO_MODULE", "Leads")
    url = f"{zoho_api_base()}/{module}/upsert"
    payload = {
        "data": [lead],
        "duplicate_check_fields": ["Company", "City"],
    }
    response = SESSION.post(url, headers=headers, json=payload, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    data = (response.json().get("data") or [{}])[0]
    if data.get("status") != "success":
        log.warning("Zoho refus : %s | %s", data.get("code"), data.get("message"))
        return None, None
    return data.get("action"), (data.get("details") or {}).get("id")


def zoho_update_lead(headers, lead_id, fields):
    if not fields:
        return
    module = os.environ.get("ZOHO_MODULE", "Leads")
    response = SESSION.put(
        f"{zoho_api_base()}/{module}",
        headers=headers,
        json={"data": [{"id": lead_id, **fields}]},
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()


def zoho_attach_pdf(headers, lead_id, filename, content):
    module = os.environ.get("ZOHO_MODULE", "Leads")
    response = SESSION.post(
        f"{zoho_api_base()}/{module}/{lead_id}/Attachments",
        headers=headers,
        files={"file": (filename, content, "application/pdf")},
        timeout=60,
    )
    response.raise_for_status()


# ============================================================
# PIPELINE
# ============================================================

def process_company(company, headers, counters):
    if not company.get("company"):
        return

    if company["country"] == "FR":
        if EXCLURE_EI and company.get("legal_form") == "1000":
            return
        if not offer_for_naf(company.get("naf")):
            return
    lead, offer = build_zoho_lead(company)

    action, lead_id = zoho_upsert(headers, lead)
    if not lead_id:
        counters["errors"] += 1
        return

    if action != "insert":
        counters["updated_or_existing"] += 1
        return

    counters["created"] += 1
    city = company.get("city") or company.get("region") or ""
    site, email = find_professional_contact(
        company["company"], city, company["country"]
    )

    update = {}
    if site:
        update["Website"] = site
    if email:
        update["Email"] = email
    zoho_update_lead(headers, lead_id, update)

    pdf_bytes = make_offer_pdf(
        offer,
        company["company"],
        company["country"],
        city,
    )
    filename = f"Offre_Pelify_{offer}_{company['country']}.pdf"
    zoho_attach_pdf(headers, lead_id, filename, pdf_bytes)
    counters["pdf_attached"] += 1


def run():
    end_date = dt.date.today()
    start_date = end_date - dt.timedelta(days=JOURS)
    date_min = start_date.isoformat()
    date_max = end_date.isoformat()

    log.info("Fenêtre de création : %s -> %s", date_min, date_max)
    log.info("Départements France : %s", len(DEPARTEMENTS))
    log.info("Pays activés : %s", ", ".join(PAYS))

    headers = zoho_headers()
    counters = {
        "created": 0,
        "updated_or_existing": 0,
        "pdf_attached": 0,
        "errors": 0,
        "seen": 0,
    }

    sources = []
    if "FR" in PAYS:
        sources.append(fetch_france(date_min, date_max))
    if "BJ" in PAYS:
        sources.append(fetch_benin(date_min, date_max))

    seen_ids = set()
    for source in sources:
        for company in source:
            if counters["created"] >= MAX_NOUVEAUX:
                log.info("Plafond de %s nouveaux leads atteint.", MAX_NOUVEAUX)
                break
            counters["seen"] += 1
            unique_key = (
                company.get("country"),
                company.get("legal_id"),
                company.get("establishment_id"),
            )
            if unique_key in seen_ids:
                continue
            seen_ids.add(unique_key)

            try:
                process_company(company, headers, counters)
            except Exception as exc:
                counters["errors"] += 1
                log.exception("Erreur de traitement pour %s : %s", company.get("company"), exc)

    log.info(
        "Terminé | examinées=%s | créées=%s | déjà présentes/mises à jour=%s | "
        "PDF joints=%s | erreurs=%s",
        counters["seen"],
        counters["created"],
        counters["updated_or_existing"],
        counters["pdf_attached"],
        counters["errors"],
    )


if __name__ == "__main__":
    run()
