import pandas as pd
from pathlib import Path

DATA = Path(__file__).parent / "data"

def read(name):
    """Read a CSV from data, or return None if it isn't there."""
    path = DATA / name
    return pd.read_csv(path) if path.exists() else None

#===================================== Data Prep ==========================================#
nutrients = read("ingredient_nutrients_per100g.csv")
categories = read("food_category.csv")          # id, code, description (SR Legacy / Foundation)
wweia = read("wweia_food_category.csv")         # needed for FNDDS-matched ingredients

# food.csv; only load the columns needed and keep the fdc_ids we use
food = pd.read_csv(DATA / "food.csv",
                   usecols = ["fdc_id", "data_type", "food_category_id"],
                   dtype = {"fdc_id": "Int64", "food_category_id": "string"})
food = food[food["fdc_id"].isin(nutrients["fdc_id"].dropna().astype("Int64"))]

df = nutrients.assign(fdc_id = nutrients["fdc_id"].astype("Int64")).merge(food, on = "fdc_id", how = "left")

# SR Legacy, Foundation, sample foods: food_category_id is the id column of food_category.csv
df["cat_id"] = pd.to_numeric(df["food_category_id"], errors = "coerce")
is_fndds = df["data_type"].eq("survey_fndds_food")

usda = categories.rename(columns = {"id": "cat_id", "code": "category_code",
                                  "description": "category"})
df = df.merge(usda, on = "cat_id", how = "left")
df.loc[is_fndds, ["category_code", "category"]] = pd.NA     # FNDDS ids are a different scheme
df["category_source"] = df["category"].notna().map({True: "usda_food_category", False: None})

# FNDDS-matched ingredients use WWEIA category codes, which are not in food_category.csv
w = wweia.iloc[:, :2]
w.columns = ["category_code", "category"]
w = w.assign(category_code = pd.to_numeric(w["category_code"], errors = "coerce"))
fndds_cat = df.loc[is_fndds, "cat_id"].map(w.set_index("category_code")["category"])
df.loc[is_fndds, "category_code"] = df.loc[is_fndds, "cat_id"]
df.loc[is_fndds, "category"] = fndds_cat
df.loc[is_fndds & fndds_cat.notna(), "category_source"] = "wweia_food_category"

df["category_code"] = df["category_code"].astype("Int64")
df = df.drop(columns=["cat_id", "food_category_id", "data_type"])

ingredient_nutrients = df   # same as original nutrients file plus category information
ingredient_nutrients.to_csv(DATA / "ingredient_nutrients_per100g_categorized.csv", index = False)