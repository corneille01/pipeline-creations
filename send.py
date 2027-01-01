"""1) Envoie le PDF aux leads validés (« Pre-Qualified ») -> « Contacted ».
2) Détecte les réponses dans la boîte Zoho : plus aucune relance pour ces entreprises.
3) Relance chaque semaine les autres leads « Contacted » (3 relances au plus, texte différent à chaque fois)."""
import email, imaplib, os, re, smtplib, datetime as dt, requests
from email.message import EmailMessage
from pipeline import ZOHO_DC as DC, OFFRES, zoho_headers, make_offer_pdf

PIED = ("\n\nCorneille Ehou\n+33 7 80 79 18 11 · contact@pelify.app · www.pelify.app\n\n"
        "Vous recevez ce message en tant que professionnel nouvellement immatriculé. Pour ne plus être contacté, répondez « stop ».")
# index 0 = premier envoi ; 1 à 3 = relances hebdomadaires
MESSAGES = [
    ("Une proposition pour {c}", "Bonjour,\n\nFélicitations pour la création de votre entreprise. Vous trouverez en pièce jointe une proposition de Pelify adaptée à votre activité.\n\nJe reste disponible pour en discuter."),
    ("Relance : proposition pour {c}", "Bonjour,\n\nJe me permets de revenir vers vous au sujet de ma proposition de la semaine dernière, que je joins de nouveau. A-t-elle pu retenir votre attention ?"),
    ("Un échange de 10 minutes pour {c} ?", "Bonjour,\n\nSi ma proposition vous intéresse mais que vous manquez de temps, je peux vous la présenter en 10 minutes par téléphone ou en visio, au moment qui vous arrange."),
    ("Dernier message pour {c}", "Bonjour,\n\nC'est mon dernier message : je ne vous solliciterai plus sur ce sujet. Si votre besoin évolue, n'hésitez pas à me contacter à cette adresse."),
]
JETON = re.compile(r"\[suivi:(\d{4}-\d{2}-\d{2}):(\d)\]")
STOP = re.compile(r"\b(stop|d[ée]sinscri\w*|ne plus (être )?(contact|solicit|sollicit)\w*|retirez[- ]moi)", re.I)

def envoyer(smtp, lead, seg, pays, n):
    sujet, corps = MESSAGES[n]
    m = EmailMessage()
    m["From"], m["To"] = os.environ["SMTP_USER"], lead["Email"]
    m["Subject"] = sujet.format(c=lead["Company"])
    m["List-Unsubscribe"] = "<mailto:contact@pelify.app?subject=stop>"
    m.set_content(corps + PIED)
    if n <= 1:  # PDF au premier envoi et à la première relance seulement
        m.add_attachment(make_offer_pdf(seg, lead["Company"], pays), maintype="application", subtype="pdf", filename=f"Offre_Pelify_{seg}.pdf")
    smtp.send_message(m)

def leads(base, h, statut):
    r = requests.get(base + "/search", headers=h, timeout=30,
        params={"criteria": f"(Lead_Status:equals:{statut})", "fields": "Company,Email,Description,Email_Opt_Out"})
    return r.json().get("data", []) if r.status_code == 200 else []  # 204 = aucun lead

def corps(msg):
    for p in msg.walk():
        if p.get_content_type() == "text/plain":
            return (p.get_payload(decode=True) or b"").decode(errors="ignore")
    return ""

def reponses(contactes, today):
    """{id lead: True si le message demande l'arrêt} pour les entreprises qui ont répondu depuis leur dernier envoi.
    shortcut: correspondance sur le domaine de l'adresse ; une réponse automatique d'absence compte aussi comme réponse."""
    res = {}
    with imaplib.IMAP4_SSL(f"imap.zoho.{DC}") as imap:
        imap.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        imap.select("INBOX", readonly=True)
        for l in contactes:
            j = JETON.search(l.get("Description") or "")
            if not j or not l.get("Email"):
                continue
            depuis = dt.date.fromisoformat(j[1]).strftime("%d-%b-%Y")
            _, ids = imap.search(None, f'(FROM "@{l["Email"].split("@")[1]}" SINCE {depuis})')
            if ids[0]:
                _, data = imap.fetch(ids[0].split()[-1], "(BODY.PEEK[])")
                res[l["id"]] = bool(STOP.search(corps(email.message_from_bytes(data[0][1]))))
    return res

def run():
    h, base = zoho_headers(), f"https://www.zohoapis.{DC}/crm/v6/Leads"
    today = dt.date.today()
    n_env = n_rel = 0
    a_envoyer, contactes = leads(base, h, "Pre-Qualified"), leads(base, h, "Contacted")
    repondus = reponses(contactes, today)
    for lid, stop in repondus.items():  # plus de relance : statut changé, désinscription si « stop »
        champs = {"Lead_Status": "Lost Lead", "Email_Opt_Out": True} if stop else {"Lead_Status": "Contact in Future"}
        requests.put(base, headers=h, timeout=30, json={"data": [{"id": lid, **champs}]}).raise_for_status()
    with smtplib.SMTP_SSL(f"smtp.zoho.{DC}", 465) as smtp:
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        for statut, liste in (("Pre-Qualified", a_envoyer), ("Contacted", contactes)):
            for l in liste:
                desc = l.get("Description") or ""
                seg = (re.search(r"offre : (\w+)", desc) or [None, None])[1]
                pays = (re.search(r"Pays : (\w+)", desc) or [None, "FR"])[1]
                if l["id"] in repondus or not l.get("Email") or l.get("Email_Opt_Out") or seg not in OFFRES:
                    continue  # incomplet : reste tel quel pour que vous le complétiez
                if statut == "Pre-Qualified":
                    rang = 0
                else:
                    j = JETON.search(desc)  # sans jeton = contacté à la main : on ne relance pas
                    if not j or (today - dt.date.fromisoformat(j[1])).days < 7 or int(j[2]) >= 3:
                        continue
                    rang = int(j[2]) + 1
                envoyer(smtp, l, seg, pays, rang)
                nouveau = JETON.sub("", desc).rstrip() + f" [suivi:{today}:{rang}]"
                requests.put(base, headers=h, timeout=30, json={"data": [{"id": l["id"], "Lead_Status": "Contacted", "Description": nouveau}]}).raise_for_status()
                n_env, n_rel = n_env + (rang == 0), n_rel + (rang > 0)
    print(f"{n_env} envois, {n_rel} relances, {len(repondus)} réponses détectées")

if __name__ == "__main__":
    run()
