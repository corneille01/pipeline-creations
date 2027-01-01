from pipeline import offer_for_naf, extract_role_emails, make_offer_pdf, build_zoho_lead, OFFRES
from send import JETON, MESSAGES, STOP, OFFRES as O2
assert offer_for_naf("56.10A") == "tourisme" and offer_for_naf("94.99Z") == "associations" and offer_for_naf("47.11B") == "visibilite"
assert offer_for_naf("84.11Z") is None and offer_for_naf("97.00Z") is None
assert all(offer_for_naf(n) in OFFRES for n in ("01.11Z", "25.11Z", "62.01Z", "64.19Z", "69.10Z", "86.21Z"))
h = '<a href="mailto:Info@cafe-pont.fr">x</a> jean@gmail.com contact@cafe-pont.fr jean.dupont@cafe-pont.fr'
assert extract_role_emails(h, "cafe-pont.fr") == ["contact@cafe-pont.fr", "info@cafe-pont.fr"]
for k in OFFRES:
    assert make_offer_pdf(k, "Café du Pont", "FR", "Foix")[:4] == b"%PDF"
lead, offer = build_zoho_lead({"country": "FR", "company": "X", "naf": "56.10A", "legal_id": "1", "source": "s"})
assert "offre : tourisme" in lead["Description"] and lead["Lead_Source"] == "Web Research"
assert len({m[1] for m in MESSAGES}) == 4 and O2 is OFFRES
d = "x offre : tourisme [suivi:2027-01-08:1]"
assert JETON.search(d)[2] == "1" and JETON.sub("", d).rstrip() == "x offre : tourisme"
assert STOP.search("Bonjour, merci de me désinscrire") and STOP.search("STOP") and not STOP.search("Bonjour, intéressé, rappelez-moi")
import os, tempfile, datetime as dt
import pipeline
assert pipeline.offer_for_text("Restaurant et hôtellerie") == "tourisme" and pipeline.offer_for_text("xyz") == "accompagnement"
f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8")
f.write("Denomination,IFU,Date_Creation,Commune,Activite\nMaquis Chez Jo,123,2027-01-01,Cotonou,Restaurant\nVieille SARL,9,2020-01-01,Porto-Novo,Commerce\n"); f.close()
pipeline.BENIN_CSV = f.name
rows = list(pipeline.fetch_benin_csv("2026-12-29"))
assert len(rows) == 1 and rows[0]["country"] == "BJ" and rows[0]["company"] == "Maquis Chez Jo"
lead, offer = pipeline.build_zoho_lead(rows[0])
assert offer == "tourisme" and "Pays : BJ" in lead["Description"] and lead["Country"] == "Bénin"
print("ok")
