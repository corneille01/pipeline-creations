from pipeline import segment, pdf, to_lead
assert segment("56.10A") == "tourisme" and segment("47.11B") == "commerce" and segment("62.01Z") == "services"
assert segment("01.11Z") is None and segment(None) is None
assert pdf("tourisme", "Café du Pont")[:4] == b"%PDF"
l = to_lead({"siren": "123", "nom_complet": "X", "siege": {}, "dirigeants": [], "activite_principale": "56.10A"}, "tourisme")
assert l["Last_Name"] == "Dirigeant" and "SIREN 123" in l["Description"]
print("ok")
from pipeline import emails_from
h = '<a href="mailto:Info@cafe-pont.fr">x</a> jean@gmail.com contact@cafe-pont.fr logo@cafe-pont.fr.png'
h += " jean.dupont@cafe-pont.fr"
assert emails_from(h, "cafe-pont.fr") == ["contact@cafe-pont.fr", "info@cafe-pont.fr"]
print("ok2")
