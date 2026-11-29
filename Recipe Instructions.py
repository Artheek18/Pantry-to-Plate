import pandas as pd
import json
from bs4 import BeautifulSoup
import concurrent.futures
from curl_cffi import requests
from pathlib import Path
import re

###### GLOBAL ######
DATA = Path(__file__).parent / "clean_data"
RECIPE_FILE = "recipes.csv"

###### FUNCTIONS #######
# import file function per Art's schema
def read(name, cols=None):
    """Read a CSV from clean_data, or return None if it isn't there."""
    if cols is not None:
        path = DATA / name
        return pd.read_csv(path, usecols=cols) if path.exists() else None
    else:
        path = DATA / name
        return pd.read_csv(path) if path.exists() else None

# Extract Recipe - pull recipe schema associated with JSON-LD tags
def recipe_extractor(soup):
    for tag in soup.find_all("script", type="application/ld+json"):
        if not tag.string:
            continue
        try:
            data = json.loads(tag.string)
        except (TypeError, json.JSONDecodeError):
            continue

        # normalize objects into one list
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            items = data.get("@graph", [data])
        else:
            continue

        for item in items:
            if not isinstance(item, dict):
                continue
            item_type = item.get("@type", [])
            if item_type == "Recipe" or (isinstance(item_type, list) and "Recipe" in item_type):
                return item
    return None

# HTML cleaner - strip out HTML tags (like <a href>), entities, and normalize whitespace (like /xa0) in strings
def html_cleaner(text):
    if not isinstance(text, str):
        return ""
    cleaned = BeautifulSoup(text, "html.parser").get_text(" ", strip=True)
    return " ".join(cleaned.split())

# ISO duration parser - inspiration from: https://gist.github.com/spatialtime/c1924a3b178b4fe721fe406e0bf1a1dc
def iso_duration_parser(iso_duration):
    if iso_duration is None:
        return None
    if not isinstance(iso_duration, str):
        return html_cleaner(str(iso_duration))

    m = re.match(r'^P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)D)?T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:.\d+)?)S)?$',
                 iso_duration)
    if m is None:
        return html_cleaner(iso_duration)

    days = 0
    hours = 0
    minutes = 0
    seconds = 0.0

    if m[3]:
        days = int(m[3])
    if m[4]:
        hours = int(m[4])
    if m[5]:
        minutes = int(m[5])
    if m[6]:
        seconds = float(m[6])

    total_mins = (days * 1440) + (hours * 60) + minutes + (seconds / 60)

    return round(total_mins, 1)

# Normalize recipe yield information:
def yield_normalizer(recipe_servings):
    if isinstance(recipe_servings, list):
        cleaned = [html_cleaner(str(y)) for y in recipe_servings if y]
        return max(cleaned, key=len) if cleaned else ""

    if recipe_servings is not None:
        return html_cleaner(str(recipe_servings))
    return ""

# Recipe Getter - function to pull recipe instructions from the recipe URLs
# recipe schemas covered:
#   JSON-LD - https://schema.org/Recipe
#   Mediavine - https://wordpress.org/plugins/mediavine-create/, https://foodiedigital.com/how-to-add-a-recipe-using-the-create-by-mediavine-plugin/
#   WP Recipe Maker - https://wordpress.org/plugins/wp-recipe-maker/

def recipe_getter(url):

    try:
        response = requests.get(url, impersonate="chrome", timeout=15)
        response.raise_for_status()
    except Exception as e:
        return {
            "url": url, "title": f"Request Error: {e}"
        }

    response.encoding = "utf-8"
    soup = BeautifulSoup(response.content, "html.parser")
    recipe_data = recipe_extractor(soup)

    if not recipe_data:
        return  {
            "url": url,
            "title": "No Structured Recipe schema found"
        }

    wprm_steps = soup.select(".wprm-recipe-instruction-text")
    if wprm_steps:
        instructions = [
            step.get_text(" ", strip=True)
            for step in wprm_steps
            if step.get_text(strip=True)
        ]
    else:
        raw_steps = recipe_data.get("recipeInstructions", [])

        if isinstance(raw_steps, str):
            raw_steps = [line.strip() for line in raw_steps.splitlines() if line.strip()]

        instructions = []
        for step in raw_steps:
            if isinstance(step, str):
                instructions.append(html_cleaner(step))
            elif isinstance(step, dict):
                if "text" in step and isinstance(step["text"], str):
                    instructions.append(html_cleaner(step["text"]))
                elif "itemListElement" in step:
                    sub_items = step["itemListElement"]
                    if isinstance(sub_items, str):
                        sub_items = [line.strip() for line in sub_items.splitlines() if line.strip()]
                    for sub_step in sub_items:
                        if isinstance(sub_step, dict) and isinstance(sub_step.get("text"), str):
                            instructions.append(html_cleaner(sub_step["text"]))
                        elif isinstance(sub_step, str):
                            instructions.append(html_cleaner(sub_step))



    return {
        "url": url,
        "title": recipe_data.get("name"),
        "description": html_cleaner(recipe_data.get("description")),
        "prep_time": iso_duration_parser(recipe_data.get("prepTime")),
        "cook_time": iso_duration_parser(recipe_data.get("cookTime")),
        "total_time": iso_duration_parser(recipe_data.get("totalTime")),
        "servings": yield_normalizer(recipe_data.get("recipeYield")),
        "ingredients": recipe_data.get("recipeIngredient"),
        "instructions": instructions,
    }


###### RUN ######

if __name__ == "__main__":

    # Step 1: Process URLs concurrently using ThreadPoolExecutor to process URLs concurrently
    print("Step 1: Process URLs")

    urls = read(RECIPE_FILE, cols=["url","recipe_id"])
    urls_series= pd.Series(urls["url"]).dropna()
    #test
    #urls_series_test = urls_series[:100]

    with concurrent.futures.ThreadPoolExecutor(max_workers = 15) as executor:
        #raw_data = list(executor.map(recipe_getter, urls_series_test))
        raw_data = list(executor.map(recipe_getter, urls_series))

    # Step 2: Split raw_data for recipes with instructions
    print("Step 2: Separate complete from incomplete recipes")
    df = pd.DataFrame(raw_data)
    is_complete = df["ingredients"].notna()

    complete_recipe_df = df[is_complete]
    incomplete_recipe_df = df [~is_complete]

    print(f"{len(complete_recipe_df)} complete recipes")
    print(f"{len(incomplete_recipe_df)} incomplete recipes")

    #Step 3: Output to CSV
    print("Step 3: Output to CSV")

    mapped_complete_df = pd.merge(complete_recipe_df, urls, on="url", how="left")
    mapped_incomplete_df = pd.merge(incomplete_recipe_df, urls, on="url", how="left")

    mapped_complete_df.to_csv(DATA / "complete_recipes.csv", index=False, encoding="utf-8-sig")
    mapped_incomplete_df.to_csv(DATA / "incomplete_recipes.csv", index=False, encoding="utf-8-sig")

    print(f"Done! Files saved in {DATA}")
