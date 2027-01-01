"""Envoie le PDF aux leads que vous avez validés (statut Zoho « Pre-Qualified »), puis passe le statut à « Contacted »."""
import os, re, smtplib, requests
from email.message import EmailMessage
from pipeline import DC, zoho_token, pdf

def envoyer(smtp, lead, seg):
    m = EmailMessage()
    m["From"], m["To"] = os.environ["SMTP_USER"], lead["Email"]
    m["Subject"] = "Une proposition pour " + lead["Company"]
    m["List-Unsubscribe"] = "<mailto:contact@pelify.app?subject=stop>"
    m.set_content("Bonjour,\n\nFélicitations pour la création de votre entreprise. Vous trouverez en pièce jointe une proposition de Pelify adaptée à votre activité.\n\n"
                  "Je reste disponible pour en discuter.\n\nCorneille Ehou\n+33 7 80 79 18 11 · www.pelify.app\n\n"
                  "Vous recevez ce message en tant que professionnel nouvellement immatriculé. Pour ne plus être contacté, répondez « stop ».")
    m.add_attachment(pdf(seg, lead["Company"]), maintype="application", subtype="pdf", filename=f"Offre_Pelify_{seg}.pdf")
    smtp.send_message(m)

def run():
    h, base = zoho_token(), f"https://www.zohoapis.{DC}/crm/v6/Leads"
    r = requests.get(base + "/search", headers=h, timeout=30,
        params={"criteria": "(Lead_Status:equals:Pre-Qualified)", "fields": "Company,Email,Description,Email_Opt_Out"})
    leads = r.json().get("data", []) if r.status_code == 200 else []  # 204 = aucun lead
    n = 0
    with smtplib.SMTP_SSL(f"smtp.zoho.{DC}", 465) as smtp:
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        for l in leads:
            seg = (re.search(r"offre : (\w+)", l.get("Description") or "") or [None, None])[1]
            if not l.get("Email") or l.get("Email_Opt_Out") or seg not in ("tourisme", "commerce", "services"):
                continue  # incomplet : reste « Pre-Qualified » pour que vous le complétiez
            envoyer(smtp, l, seg)
            requests.put(base, headers=h, timeout=30, json={"data": [{"id": l["id"], "Lead_Status": "Contacted"}]}).raise_for_status()
            n += 1
    print(f"{n} e-mails envoyés")

if __name__ == "__main__":
    run()
