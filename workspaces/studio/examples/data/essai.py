"""Prévoit un prix à partir d'une surface, et dessine le résultat."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression

hasard = np.random.default_rng(1)
table = pd.DataFrame({"surface": hasard.uniform(20, 120, 200)})
table["prix"] = 3000 * table["surface"] + 20000 + hasard.normal(0, 15000, len(table))
modele = LinearRegression().fit(table[["surface"]], table["prix"])
score = modele.score(table[["surface"]], table["prix"])
print(table.describe().round(0))
print(f"Prix trouvé par m² : {modele.coef_[0]:.0f} (vrai : 3000), qualité {score:.2f}")
assert score > 0.9
plt.scatter(table["surface"], table["prix"], s=8)
ligne = table.sort_values("surface")
plt.plot(ligne["surface"], modele.predict(ligne[["surface"]]), color="red")
plt.xlabel("Surface (m²)")
plt.ylabel("Prix")
plt.savefig("resultat.png")
print("Image enregistrée : resultat.png")
