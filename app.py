import ast
import json
import os

import pandas as pd
from flask import Flask, jsonify, render_template, request
from rapidfuzz import fuzz, process

from engine_v3 import RecipeRecommender

SUBS_FILE = "substitutions_approved.csv"

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clean_data")

STAPLES = {"salt", "kosher salt", "sea salt", "pepper", "black pepper", "water", "ice",
           "oil", "olive oil", "vegetable oil", "sugar"}

NUTRIENTS = ["calories_kcal", "protein_g", "fat_g", "saturated_fat_g",
             "carbs_g", "sugar_g", "fiber_g", "sodium_mg"]

EXTRA = ["source", "url", "image_url", "diet_labels", "health_labels",
         "cuisine_type", "dish_type", "meal_type", "ingredient_lines",
         "has_instructions", "prep_time", "cook_time", "total_time", "instructions"]
LIST_COLUMNS = ["diet_labels", "health_labels", "cuisine_type", "dish_type", "meal_type",
                "ingredient_lines", "instructions"]
TIMES = ["prep_time", "cook_time", "total_time"]

FILTERS = {"diet": "diet_labels", "health": "health_labels",
           "cuisine": "cuisine_type", "dish_type": "dish_type"}


def to_list(value):
    if isinstance(value, list):
        return value
    try:
        return list(json.loads(value))
    except (TypeError, ValueError):
        pass
    try:
        return list(ast.literal_eval(value))
    except (TypeError, ValueError, SyntaxError):
        return []


def clean(value):
    if isinstance(value, (list, str, bool)):
        return value
    if pd.isna(value):
        return None
    return round(float(value), 1)


print("Loading data...")
recipe_ings = pd.read_csv(os.path.join(DATA, "recipe_ingredients_with_weights.csv"), low_memory=False)
recipes = pd.read_csv(os.path.join(DATA, "recipe_nutrition.csv")).set_index("recipe_id")

recipes_file = os.path.join(DATA, "clean_recipes.csv")
header = pd.read_csv(recipes_file, nrows=0).columns
extra_cols = [c for c in EXTRA if c in header]
extra = pd.read_csv(recipes_file, usecols=["recipe_id"] + extra_cols).set_index("recipe_id")
recipes = recipes[recipes.index.isin(extra.index)].copy()
for c in extra_cols:
    recipes[c] = extra[c]
for c in LIST_COLUMNS:
    recipes[c] = recipes[c].apply(to_list) if c in recipes else [[]] * len(recipes)
for c in ["recipe_name", "source", "url", "image_url"]:
    recipes[c] = recipes[c].fillna("") if c in recipes else ""
for c in TIMES:
    if c not in recipes:
        recipes[c] = float("nan")
recipes["has_instructions"] = (recipes["has_instructions"].astype(str) == "True"
                               if "has_instructions" in recipes else False)

recipe_ings = recipe_ings[recipe_ings["recipe_id"].isin(recipes.index)]

all_ingredients = recipe_ings["ingredient"].value_counts().index.tolist()
known = set(all_ingredients)
print(f"Loaded {len(recipes):,} recipes and {len(all_ingredients):,} ingredients")

rec = RecipeRecommender(data_dir=DATA)

matches = pd.read_csv(os.path.join(DATA, "ingredient_usda_match.csv"))
fdc_of = dict(zip(matches["ingredient"], matches["fdc_id"].astype(int)))
usda_name_of = dict(zip(matches["ingredient"], matches.get("usda_description", matches["ingredient"])))

# USDA id -> the most common recipe name for it (to show swaps by name)
if "recipe_count" in matches:
    matches = matches.sort_values("recipe_count", ascending=False)
name_of_fdc = matches.groupby("fdc_id")["ingredient"].first().to_dict()

subs = pd.read_csv(os.path.join(DATA, SUBS_FILE))
subs = subs[subs["sub_score"] >= 0.65]
subs = subs.sort_values("sub_score", ascending=False)
subs_of = subs.groupby("ingredient_a")["ingredient_b"].apply(list).to_dict()
print(f"Loaded {len(subs):,} substitutions (score >= 0.65)")

# nutrients per 100 g for each ingredient (for Tab 3)
per_100g = pd.read_csv(os.path.join(DATA, "ingredient_nutrients_per100g.csv")).set_index("ingredient")
per_100g = per_100g[~per_100g.index.duplicated()]


def similar_ingredients(ingredient, top=5):
    """Top swaps for one ingredient, by name, for Tab 2."""
    fdc = fdc_of.get(ingredient)
    rows = subs[subs["ingredient_a"] == fdc].head(top) if fdc is not None else subs.head(0)
    result = []
    for _, row in rows.iterrows():
        name = name_of_fdc.get(row["ingredient_b"])
        if name and name != ingredient:
            result.append({"name": name, "score": round(float(row["sub_score"]), 2),
                           "fdc_id": int(row["ingredient_b"])})
    return result

def to_known_ingredient(text):
    text = text.strip().lower()
    if text in known:
        return text
    match = process.extractOne(text, all_ingredients, scorer=fuzz.ratio, score_cutoff=85)
    return match[0] if match else None


def find_substitutes(missing, have):
    result = {}
    for m in missing:
        fdc_m = fdc_of.get(m)
        if fdc_m is None:
            continue
        options = [fdc_m] + subs_of.get(fdc_m, [])  # same USDA food counts too ("egg" vs "eggs")
        found = []
        for fdc in options:
            for h in sorted(have):
                if fdc_of.get(h) == fdc and h not in found:
                    found.append(h)
        if found:
            result[m] = found
    return result


def card(recipe_id, info, have, missing, match_percent, substitutes):
    return {
        "recipe_id": int(recipe_id),
        "recipe_name": info["recipe_name"],
        "image_url": info["image_url"],
        "source": info["source"],
        "match_percent": match_percent,
        "have": sorted(have),
        "missing": sorted(missing),
        "substitutes": substitutes,
        "calories_per_serving": clean(info["calories_per_serving"]),
        "total_time": clean(info["total_time"]),
    }


app = Flask(__name__)


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/api/ingredients")
def list_ingredients():
    q = request.args.get("q", "").strip().lower()
    limit = int(request.args.get("limit", 20))
    names = [i for i in all_ingredients if q in i] if q else all_ingredients
    return jsonify(names[:limit])


@app.route("/api/filters")
def list_filters():
    options = {"source": recipes["source"].dropna().value_counts().index.tolist()}
    for name, column in FILTERS.items():
        options[name] = recipes[column].explode().dropna().value_counts().index.tolist()
    return jsonify(options)


@app.route("/api/recommend", methods=["POST"])
def recommend():
    body = request.get_json(silent=True) or {}
    typed = body.get("ingredients", [])
    top_n = int(body.get("top_n", 20))
    min_match = float(body.get("min_match", 0))

    have, not_found = set(), []
    for t in typed:
        name = to_known_ingredient(t)
        if name:
            have.add(name)
        else:
            not_found.append(t)

    if not have:
        return jsonify({"matched_input": [], "matched_fdc": [], "not_found": not_found,
                        "ready_to_cook": [], "substitution_recipes": [],
                        "total_ready": 0, "total_substitution": 0})

    filters = {name: body[name] for name in FILTERS if body.get(name)}
    results = rec.select_candidates(have, filters=filters, top_n=1000,
                                    min_ings=min(3, len(have)), min_share=min_match / 100)

    ready, almost = [], []
    for r in results:
        recipe_id = r["recipe_id"]
        if recipe_id not in recipes.index:
            continue
        info = recipes.loc[recipe_id]
        if body.get("source") and info["source"] != body["source"]:
            continue
        have_here = [i for i in r["matched_ingredients"] if i not in STAPLES]
        missing = r["missing_ingredients"]
        if missing:
            almost.append(card(recipe_id, info, have_here, missing, r["recipe_score"],
                               find_substitutes(set(missing), have)))
        else:
            ready.append(card(recipe_id, info, have_here, missing, r["recipe_score"], {}))

    almost.sort(key=lambda c: len(c["substitutes"]) < len(c["missing"]))

    return jsonify({
        "matched_input": sorted(have),
        "matched_fdc": [int(fdc_of[h]) for h in have if h in fdc_of],   # USDA ids of what you have
        "not_found": not_found,
        "ready_to_cook": ready[:top_n],
        "substitution_recipes": almost[:top_n],
        "total_ready": len(ready),
        "total_substitution": len(almost),
    })


@app.route("/api/recipe/<int:recipe_id>")
def recipe_detail(recipe_id):
    if recipe_id not in recipes.index:
        return jsonify({"error": f"recipe {recipe_id} not found"}), 404
    info = recipes.loc[recipe_id]
    rows = recipe_ings[recipe_ings["recipe_id"] == recipe_id]
    servings = info["servings"] if info["servings"] and info["servings"] > 0 else 1

    return jsonify({
        "recipe_id": recipe_id,
        "recipe_name": info["recipe_name"],
        "image_url": info["image_url"],
        "source": info["source"],
        "url": info["url"],
        "servings": clean(info["servings"]),
        "diet_labels": info["diet_labels"],
        "health_labels": info["health_labels"],
        "cuisine_type": info["cuisine_type"],
        "dish_type": info["dish_type"],
        "ingredient_lines": info["ingredient_lines"],
        "has_instructions": bool(info["has_instructions"]),
        "instructions": info["instructions"],
        "prep_time": clean(info["prep_time"]),
        "cook_time": clean(info["cook_time"]),
        "total_time": clean(info["total_time"]),
        "complete_nutrition": bool(info["complete"]),
        "total_nutrition": {n: clean(info[n]) for n in NUTRIENTS},
        "per_serving": {n: clean(info[n] / servings) for n in NUTRIENTS},
        "ingredients": [
            {"ingredient": r["ingredient"],
             "weight_g": clean(r["weight_g"]),
             "has_nutrition": bool(r["has_nutrition"]),
             **{n: clean(r[n]) for n in NUTRIENTS},
             "usda_name": usda_name_of.get(r["ingredient"]),
             "per_100g": ({n: clean(per_100g.loc[r["ingredient"], n]) for n in NUTRIENTS}
                          if r["ingredient"] in per_100g.index else None),
             "similar": similar_ingredients(r["ingredient"])}
            for _, r in rows.iterrows()
        ],
    })


if __name__ == "__main__":
    app.run(debug=True)