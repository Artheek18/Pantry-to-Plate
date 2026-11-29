import json
import re
from pathlib import Path

import pandas as pd
from rapidfuzz import fuzz, process

DATA = Path(__file__).parent / "clean_data"
MIN_SCORE = 60   # automatic matches below this are left unmatched

#  USDA nutrient IDs (backup IDs after the first)
NUTRIENTS = {
    "calories_kcal":   [1008, 2047, 2048],
    "protein_g":       [1003],
    "fat_g":           [1004, 1085],
    "saturated_fat_g": [1258],
    "carbs_g":         [1005, 1050],
    "sugar_g":         [2000, 1063],
    "fiber_g":         [1079, 2033],
    "sodium_mg":       [1093],
}


def read(name):
    """Read a CSV from clean_data, or return None if it isn't there."""
    path = DATA / name
    return pd.read_csv(path) if path.exists() else None


def clean_name(text):
    """'Tomatoes, raw' -> 'tomato': lowercase, singular, no filler words."""
    filler = {"raw", "fresh", "and", "or", "with", "of", "the", "in", "to", "as", "ns", "prepared"}
    words = []
    for w in re.findall(r"[a-z]+", str(text).lower()):
        w = re.sub(r"ies$", "y", w)               # berries  -> berry
        w = re.sub(r"(o|ch|sh)es$", r"\1", w)     # tomatoes -> tomato
        w = re.sub(r"(?<=[^s])s$", "", w)         # onions   -> onion
        if w not in filler:
            words.append(w)
    return " ".join(words)


def best_match(ingredient, usda):
    """Return (row, score) of the closest USDA food."""
    name = clean_name(ingredient)
    main_word = name.split()[-1] if name else ""
    best_row, best_score = None, -1
    for _, similarity, row in process.extract(name, usda["name"], scorer=fuzz.token_set_ratio, limit=30):
        food = usda.loc[row]
        score = (0.45 * similarity                                  # shares the same words
                 + 0.35 * fuzz.token_sort_ratio(name, food["name"]) # no extra words
                 + 20 * (food["first_word"] == main_word)           # "Onions, ..." for "onion"
                 + 3 * food["is_raw"]                               # prefer plain foods
                 - 1.5 * food["commas"])                            # avoid very specific foods
        if score > best_score:
            best_row, best_score = row, score
    return best_row, best_score


#STEP 1: match each ingredient to a USDA food
print("Step 1: matching ingredients...")

recipe_ings = read("recipe-ingredients-csv.csv")
ingredients = recipe_ings.groupby("ingredient")["recipe_id"].nunique().sort_values(ascending=False)

food = pd.read_csv(DATA / "food.csv", usecols=["fdc_id", "data_type", "description"])
usda = food[food["data_type"].isin(["sr_legacy_food", "foundation_food"])].reset_index(drop=True)
usda["name"] = usda["description"].apply(clean_name)
usda["first_word"] = usda["description"].str.split(",").str[0].apply(clean_name)
usda["is_raw"] = usda["description"].str.contains(r"\braw\b", case=False)
usda["commas"] = usda["description"].str.count(",")
id_of = dict(zip(usda["description"], usda["fdc_id"]))

fixes = read("manual_fixes.csv")
manual = dict(zip(fixes["ingredient"], fixes["usda_description"]))

approved = read("approved.csv")
owen = {} if approved is None else dict(zip(approved["ingredient"], zip(approved["fdc_id"], approved["description"])))

rejected_df = read("no_match_reviewed.csv")
rejected = set() if rejected_df is None else set(rejected_df["ingredient"])

rows = []
for ing, count in ingredients.items():
    if manual.get(ing) in id_of:                      # 1. our manual fixes
        desc, score, method = manual[ing], 100, "manual_fix"
        fdc = id_of[desc]
    elif ing in owen:                                 # 2. Owen's hand-checked matches
        (fdc, desc), score, method = owen[ing], 100, "approved"
    elif ing in rejected:                             # reviewed, nothing fit
        fdc, desc, score, method = None, None, 0, "no_match"
    else:                                             # 3. automatic match
        row, score = best_match(ing, usda)
        desc, fdc, method = usda.loc[row, "description"], usda.loc[row, "fdc_id"], "auto"
        if score < MIN_SCORE:
            fdc, desc, method = None, None, "no_match"
    rows.append({"ingredient": ing, "recipe_count": count, "fdc_id": fdc,
                 "usda_description": desc, "match_score": round(score), "match_method": method})

matches = pd.DataFrame(rows)
matches[matches["match_method"] == "no_match"].to_csv(DATA / "unmatched_ingredients.csv", index=False)
matches = matches[matches["match_method"] != "no_match"]
matches.to_csv(DATA / "ingredient_usda_match.csv", index=False)
print(matches["match_method"].value_counts().to_string())


#STEP 2: nutrients per 100 g
print("Step 2: looking up nutrients...")

all_ids = [i for ids in NUTRIENTS.values() for i in ids]
pieces = []
for chunk in pd.read_csv(DATA / "food_nutrient.csv", usecols=["fdc_id", "nutrient_id", "amount"],
                         chunksize=2_000_000):   # huge file: read in pieces
    pieces.append(chunk[chunk["fdc_id"].isin(matches["fdc_id"]) & chunk["nutrient_id"].isin(all_ids)])
by_id = pd.concat(pieces).pivot_table(index="fdc_id", columns="nutrient_id", values="amount", aggfunc="first")

nutrients = pd.DataFrame(index=by_id.index)
for column, ids in NUTRIENTS.items():
    nutrients[column] = float("nan")
    for i in ids:                                  # use the backup ID if the main one is missing
        if i in by_id.columns:
            nutrients[column] = nutrients[column].fillna(by_id[i])

per_100g = matches.merge(nutrients.reset_index(), on="fdc_id", how="left").round(2)
per_100g.to_csv(DATA / "ingredient_nutrients_per100g.csv", index=False)
print(f"  {len(per_100g):,} ingredients, {per_100g['calories_kcal'].isna().sum():,} without calories")


#STEP 3: grams of each ingredient in each recipe
print("Step 3: adding weights...")

recipes = read("recipes.csv")
weights = pd.DataFrame([
    {"recipe_id": rid, "position": pos, "raw_food": item.get("food"), "weight_g": item.get("weight")}
    for rid, items in zip(recipes["recipe_id"], recipes["ingredients"])
    for pos, item in enumerate(json.loads(items))
])

# Line up cleaned names with the original rows by order, only where both have the same count
recipe_ings["position"] = recipe_ings.groupby("recipe_id").cumcount()
counts = pd.DataFrame({"clean": recipe_ings.groupby("recipe_id").size(),
                       "original": weights.groupby("recipe_id").size()})
weights = weights[weights["recipe_id"].isin(counts.index[counts["clean"] == counts["original"]])]
table = recipe_ings.merge(weights, on=["recipe_id", "position"], how="left").drop(columns="position")
table["weight_g"] = table["weight_g"].round(2)
table["has_nutrition"] = table["ingredient"].isin(matches["ingredient"])
print(f"  {table['weight_g'].notna().sum():,} of {len(table):,} rows have a weight")


#STEP 4: nutrition per ingredient and per recipe
print("Step 4: recipe nutrition...")

cols = list(NUTRIENTS)
table = table.merge(per_100g[["ingredient"] + cols], on="ingredient", how="left")
for c in cols:
    table[c] = (table["weight_g"] / 100 * table[c]).round(2)   # grams / 100 x nutrient per 100 g
table.to_csv(DATA / "recipe_ingredients_with_weights.csv", index=False)

totals = table.groupby("recipe_id").agg(**{c: (c, "sum") for c in cols},
                                        ingredients_total=("ingredient", "size"),
                                        ingredients_with_nutrition=("has_nutrition", "sum")).round(2)
totals["complete"] = totals["ingredients_total"] == totals["ingredients_with_nutrition"]
info = recipes[["recipe_id", "recipe_name", "servings", "calories"]].rename(columns={"calories": "dataset_calories"})
totals = info.merge(totals.reset_index(), on="recipe_id", how="left")
totals["calories_per_serving"] = (totals["calories_kcal"] / totals["servings"]).round(2)
totals.to_csv(DATA / "recipe_nutrition.csv", index=False)

# Check against the dataset's own calories (complete recipes only)
done = totals[totals["complete"] & (totals["dataset_calories"] > 0)]
close = ((done["calories_kcal"] / done["dataset_calories"]).between(0.8, 1.2)).mean()
print(f"  {int(totals['complete'].sum()):,} of {len(totals):,} recipes complete; "
      f"{close:.0%} within 20% of the dataset's calories")

print(f"Done! Files saved in {DATA}")