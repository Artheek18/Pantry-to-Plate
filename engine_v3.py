import pandas as pd
import ast
import os
import re

# Files
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clean_data")

NUTRIENT_FILE = "ingredient_nutrients_per100g_categorized.csv"
RECIPE_NUTRITION_FILE = "recipe_nutrition.csv"
RECIPE_INGREDIENTS_NUTRIENT_FILE = "recipe_ingredients_with_weights.csv"
RECIPES_FILE = "clean_recipes.csv"
RECIPES_INGREDIENTS_FILE = "recipe-ingredients-csv.csv"

# Global variables
STAPLES = {"salt", "kosher salt", "sea salt", "pepper", "black pepper", "water", "ice",
           "oil", "olive oil", "vegetable oil", "sugar"}

NUTRIENTS = ["calories_kcal", "protein_g", "fat_g", "saturated_fat_g",
             "carbs_g", "sugar_g", "fiber_g", "sodium_mg"]

EXTRA = ["source", "url", "image_url", "diet_labels", "health_labels",
         "cuisine_type", "dish_type", "meal_type", "ingredient_lines"]

LIST_COLUMNS = ["diet_labels", "health_labels", "cuisine_type", "dish_type", "meal_type", "ingredient_lines"]

FILTERS = {"diet": "diet_labels", "health": "health_labels",
           "cuisine": "cuisine_type", "dish_type": "dish_type"}

MATCH_ALL_FILTERS = {"diet", "health"}  # filters where recipes must match all labels (ex. Vegan, Gluten-Free)

# Category Weighting
# Category weights for recipe scoring. Higher weights = more important to recipe, matters more for the score.
CAT_WEIGHTS = {
    "meat": 5.0, "seafood": 5.0,
    "legume": 4.0,
    "dairy": 3.0, "produce": 3.0, "grain": 3.0, "nut": 3.0, "prepared": 3.0,
    "sauce": 2.0, "sweet": 2.0, "snack": 2.0, "other": 2.0,
    "flavor": 1.0, "fat": 1.0, "alcohol": 1.0, "drink": 1.0
}

CAT_ASSIGNMENTS = [
    (r"fats and oils|salad dressings and vegetable oils", "fat"),
    (r"spices and herbs", "flavor"),
    (r"liquor|^wine$|^beer$", "alcohol"),
    (r"beverages|^tea$|^coffee$|soft drinks|fruit drinks|^apple juice$|^other fruit juice$|^citrus juice$|"
     r"^vegetable juice$|milk shakes", "drink"),
    (r"flavored milk|ice cream|pudding|gelatins|cookies|cakes|doughnuts|candy|^sweets$|sugars and honey|cereal bars|jams", "sweet"),
    (r"snacks|chips|pretzel|saltine", "snack"),
    (r"string beans|tomatoes$|lettuce|cabbage|potato|olives|dried fruits|other dark green|starchy|"
     r"vegetable|fruit|berries|apples|pineapple|peaches", "produce"),
    (r"plant-based milk|nut and seed|nuts and seeds", "nut"),
    (r"poultry|chicken|turkey|pork|beef|lamb|veal|game|sausage|luncheon|cold cuts|bacon|frankfurter|"
     r"liver and organ|meat mixed", "meat"),
    (r"finfish|shellfish|^fish$", "seafood"),
    (r"legume|beans, peas|bean, pea|soy and meat-alternative", "legume"),
    (r"dairy and egg|^cheese$|cream cheese|cottage|^milk|eggs and omelets|^cream and cream", "dairy"),
    (r"soups|sauces|gravies|condiments|dips|mayonnaise|tomato-based|soy-based", "sauce"),
    (r"cereal|grain|pasta|noodle|baked products|bread|rolls|tortilla|bagel|biscuits|crackers|"
     r"pancakes|turnovers|rice|grits", "grain")
]

COMPILED_ASSIGNMENTS = [(re.compile(pattern, re.IGNORECASE), label) for pattern, label in CAT_ASSIGNMENTS]

# Category mapping for simplified schema
def map_category(original: str) -> str:
    if pd.isna(original):
        return "other"
    text = str(original).strip()
    for pattern, label in COMPILED_ASSIGNMENTS:
        if pattern.search(text):
            return label
    return "other"

# Build recipe sets: {recipe_id : {ingredient, ingredient, ...}}
def build_recipe_sets(nutrients, recipe_ings, matched = True):
    table = recipe_ings

    if matched:
        matched_ings = set(nutrients["ingredient"])
        is_matched = recipe_ings["ingredient"].isin(matched_ings)
        recipe_fully_matched = is_matched.groupby(recipe_ings["recipe_id"]).transform("all")
        table = recipe_ings[recipe_fully_matched]

    return table.groupby("recipe_id")["ingredient"].apply(set).to_dict()

def parse_list(value):
    if isinstance(value, list):
        return value
    if pd.isna(value):
        return []
    try:
        parsed = ast.literal_eval(value)
        return [str(v).strip().lower() for v in parsed]
    except (ValueError, SyntaxError):
        return [v.strip().lower() for v in str(value).split(",") if v.strip()]

class RecipeRecommender:

    def __init__(self, data_dir: str = DATA, staples = STAPLES, matched = True):
        self.data_dir = data_dir
        self.staples = staples
        self.recipes = pd.read_csv(os.path.join(self.data_dir, RECIPES_FILE), low_memory=False)
        self.recipes_ingredients = pd.read_csv(os.path.join(self.data_dir, RECIPES_INGREDIENTS_FILE), low_memory=False)
        self.recipe_nutrition = pd.read_csv(os.path.join(self.data_dir, RECIPE_NUTRITION_FILE), low_memory=False)
        self.nutrients = pd.read_csv(os.path.join(self.data_dir, NUTRIENT_FILE), low_memory=False)
        self.recipe_sets = build_recipe_sets(self.nutrients, self.recipes_ingredients, matched)
        self.ingredient_categories = self.build_categories()
        self.ingredient_weights = self.build_weights()

        for col in LIST_COLUMNS:
            if col in self.recipes.columns:
                self.recipes[col] = self.recipes[col].apply(parse_list)

    # Generate scoring weights for ingredients
    def build_weights(self):
        weights = {ingredient: CAT_WEIGHTS[category] for ingredient, category in
                   zip(self.ingredient_categories['ingredient'], self.ingredient_categories['category'])}

        return weights

    # Generate the simplified category schema
    def build_categories(self):
        ing_categories = pd.read_csv(os.path.join(self.data_dir, NUTRIENT_FILE), usecols = ['ingredient', 'category'])
        ing_categories['orig_category'] = ing_categories['category']

        mapping = {c: map_category(c) for c in ing_categories["orig_category"].unique()}
        ing_categories["category"] = ing_categories["orig_category"].map(mapping)

        return ing_categories[["ingredient", "category"]]

    # Filter by labels in FILTERS variable
    def filter_by_labels(self, filters):
        recipes = self.recipes
        mask = pd.Series(True, index = recipes.index)

        for key, wanted in filters.items():
            column = FILTERS[key]
            wanted = {w.lower() for w in ([wanted] if isinstance(wanted, str) else wanted)}

            if key in MATCH_ALL_FILTERS:
                mask &= recipes[column].apply(lambda labels: bool(wanted <= set(labels)))
            else:
                mask &= recipes[column].apply(lambda labels: bool(wanted & set(labels)))

        return set(recipes.loc[mask, "recipe_id"])

    # Filter by nutrient constraints in NUTRIENTS variable
    def filter_by_nutrition(self, limits):
        recipe_nutrition = self.recipe_nutrition
        mask = pd.Series(True, index = recipe_nutrition.index)

        for nutrient, (low, high) in limits.items():
            if low is not None:
                mask &= recipe_nutrition[nutrient] >= low
            if high is not None:
                mask &= recipe_nutrition[nutrient] <= high

        return set(recipe_nutrition.loc[mask, "recipe_id"])

    # Recommend recipes
    def select_candidates(self, pantry, filters=None, nutrition_limits=None, exclude_ingredients=None,
                          top_n: int = 10, min_ings: int = 3, min_share: float = 0.5):  # min_share can be adjusted

        if not pantry:
            raise ValueError("Pantry must have at least one ingredient")

        allowed = None
        if filters:
            allowed = self.filter_by_labels(filters)
        if nutrition_limits:
            passed = self.filter_by_nutrition(nutrition_limits)
            allowed = passed if allowed is None else allowed & passed

        exclude = {e.lower() for e in (exclude_ingredients or [])}
        candidates = []
        for recipe_id, ingredients in self.recipe_sets.items():
            if allowed is not None and recipe_id not in allowed:
                continue
            if any(e in ing for ing in ingredients for e in exclude):
                continue

            matched_ingredients = ingredients & pantry  # pantry ingredients used in this recipe
            scored_ingredients = ingredients - STAPLES
            scored_matched = scored_ingredients & matched_ingredients

            if len(scored_matched) < min_ings:
                continue  # nothing in common or too few real ingredients, skip

            total_weight = sum(self.ingredient_weights.get(ingredient) for ingredient in scored_ingredients)
            matched_weight = sum(self.ingredient_weights.get(ingredient) for ingredient in scored_matched)
            match_ratio = matched_weight / total_weight

            if match_ratio >= min_share:
                candidates.append({
                    "recipe_id": recipe_id,
                    "recipe_data": self.recipes[self.recipes['recipe_id'] == recipe_id],
                    "match_ratio": round(match_ratio, 2),
                    "recipe_score": round(match_ratio * 100, 2),
                    "matched_ingredients": sorted(matched_ingredients),  # list
                    "missing_ingredients": sorted(ingredients - pantry - STAPLES),
                    "included_staples": self.staples & ingredients,
                })

        sorted_candidates = sorted(candidates, key=lambda c: c["recipe_score"], reverse=True)

        return sorted_candidates[:top_n]






def main():
    rec = RecipeRecommender(matched = True)

    # example formatting
    pantry = {"chicken", "rice", "broccoli", "garlic", "soy sauce"}
    filters = {"cuisine": ["asian"]}
    nutrition_limits = {"calories_kcal": (None, 1500)}
    exclude_ingredients = ["shellfish"]

    candidates = rec.select_candidates(pantry)
    for can in candidates:
        print(can['recipe_id'], can['recipe_score'])

if __name__ == "__main__":
    main()
