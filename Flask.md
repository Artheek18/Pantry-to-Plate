# Pantry Plate – Flask app

Type in the ingredients you have (names only, no amounts) and the app shows:
- **Ready to Cook Now**: recipes where you have every ingredient
- **Substitution Powered Recipes**: recipes where you're missing a few ingredients
  (recipes where every missing item has a swap you own are shown first)

Click a recipe to open a pop-up with 3 tabs:
1. **Recipe**: picture, cooking time, nutrition per serving, ingredients, nutrition by ingredient,
   and instructions (or a link to the original page if we don't have them)
2. **Ingredient similarity**: swaps for the recipe's ingredients (from the substitution file)
3. **Ingredient nutrition**: pick an ingredient to see a USDA-style table, per 100 g and in this recipe

Salt, pepper, water, oil and sugar never count as missing.

## Files

```
Pantry_plate_project/
├── app.py                     backend: cleans user input, talks to the webpage
├── engine_v3.py               recommendation engine (Ryan): finds and scores recipes
├── clean_substitutions.py     keeps only the approved swaps from Owen's file
├── templates/index.html       the webpage
├── requirements.txt
└── clean_data/                (not on GitHub, too big; get it from the team drive)
    ├── recipe_ingredients_with_weights.csv          pantry_plate_data.py
    ├── recipe_nutrition.csv                         pantry_plate_data.py
    ├── ingredient_usda_match.csv                    pantry_plate_data.py
    ├── ingredient_nutrients_per100g.csv             pantry_plate_data.py
    ├── clean_recipes.csv                            recipe_instruction_cleaning.py (Ryan)
    ├── recipe-ingredients-csv.csv                   cleaned ingredient names (used by engine)
    ├── ingredient_nutrients_per100g_categorized.csv categories (used by engine)
    ├── <Owen's substitution file>                   ingredient similarity (Owen/Hunter)
    └── substitutions_approved.csv                   clean_substitutions.py
```

## Install and run

```
python -m venv .venv
.venv\Scripts\activate            (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python clean_substitutions.py     (only when Owen's substitution file changes)
python app.py
```
Open http://127.0.0.1:5000

Before running `clean_substitutions.py`, set `INPUT_FILE` at the top to the name of Owen's file.

## How it works

1. When `app.py` starts, it loads the CSVs and Ryan's engine once.
2. The webpage sends your ingredients and filters to `app.py`.
3. `app.py` matches what you typed to known ingredient names (small spelling differences are OK).
4. Ryan's engine finds and scores matching recipes (important ingredients like meat count more).
5. `app.py` splits them into ready to cook and substitution recipes, adds the picture,
   calories and time, and sends them to the webpage.

### Substitutions
- `clean_substitutions.py` keeps only rows where `approved` is "yes" and saves
  `substitutions_approved.csv`.
- `app.py` also drops swaps with `sub_score` below 0.65, since the low ones often weren't real swaps.
- Owen's file uses USDA IDs, so `app.py` uses `ingredient_usda_match.csv` to translate
  between ingredient names and IDs. Ingredients with the same USDA ID (like "egg" and "eggs")
  count as the same thing.

## Endpoints

| Endpoint | Input | Output |
|---|---|---|
| `POST /api/recommend` | `{"ingredients": ["garlic", "lemon"]}` (optional: `min_match`, `source`, `diet`, `health`, `cuisine`, `dish_type`) | `ready_to_cook` and `substitution_recipes` lists (name, image, match %, have, missing, substitutes, calories per serving, total time) |
| `GET /api/recipe/<id>` | recipe id | everything for the pop-up: labels, time, instructions, nutrition per serving, and per ingredient: grams, nutrition, nutrition per 100 g, USDA name, top swaps |
| `GET /api/filters` | none | options for the filter dropdowns |
| `GET /api/ingredients?q=chick` | search text | matching ingredient names |

## Known issues
- Some approved swaps aren't real cooking swaps (e.g. garlic → yam). The 0.65 cutoff hides the worst ones.
- Recipes where an ingredient has no USDA match show "no data" for that ingredient's calories.
- Some image links in the dataset may be dead; the page hides broken pictures.
