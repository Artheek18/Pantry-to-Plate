import pandas as pd
import numpy as np
import re

# Files
recipes = pd.read_csv("data/recipes.csv", encoding = 'utf-8-sig')
complete = pd.read_csv(
    "data/complete_recipes.csv",
    usecols = ['title', 'prep_time', 'cook_time', 'total_time', 'instructions', 'recipe_id'],
    encoding = 'utf-8-sig'
)
incomplete = pd.read_csv(
    "data/incomplete_recipes.csv",
    usecols = ['title', 'recipe_id'],
    encoding = 'utf-8-sig'
)

# Keep only valid links from incomplete
incomplete = incomplete[incomplete['title'] == 'No Structured Recipe schema found']

# Join instructions data sets
scraped = pd.concat([complete, incomplete], ignore_index = True)
assert scraped['recipe_id'].is_unique

# Merge with recipes dataset
merged = recipes.merge(scraped, on = 'recipe_id', how = 'inner', validate = '1:1')
merged = merged.rename(columns = {'title': 'has_instructions'})
merged['has_instructions'] = np.where(
    merged['has_instructions'] != 'No Structured Recipe schema found',
    True, False
)

# Clean time columns
ISO_RE = re.compile(
    r"PT(?:(?P<h>\d+(?:\.\d+)?)H)?(?:(?P<m>\d+(?:\.\d+)?)M)?(?:(?P<s>\d+(?:\.\d+)?)S)?",
    re.IGNORECASE,
)
TEXT_RE = re.compile(
    r"(?:(?P<h>\d+(?:\.\d+)?)(?:\s+(?P<num>\d+)/(?P<den>\d+))?\s*(?:hours?|hrs?|h))?"
    r"(?:\s*(?:and\s+)?(?P<m>\d+(?:\.\d+)?)\s*(?:minutes?|mins?|m))?",
    re.IGNORECASE,
)

def to_minutes(value):
    # Converts non-numeric values to minutes or NA
    if pd.isna(value):
        return np.nan

    s = str(value).strip().strip('"').strip("'").strip()
    if not s:
        return np.nan

    try:
        return float(s)
    except ValueError:
        pass

    m = ISO_RE.fullmatch(s)
    if m and any(m.group(g) for g in ("h", "m", "s")):
        return (
            float(m.group("h") or 0) * 60
            + float(m.group("m") or 0)
            + float(m.group("s") or 0) / 60
        )

    m = TEXT_RE.fullmatch(s)
    if m and (m.group('h') or m.group('m')):
        hours = float(m.group('h') or 0)
        if m.group('num'):
            hours += int(m.group('num')) / int(m.group('den'))
        return hours * 60 + float(m.group('m') or 0)

    return np.nan

for col in ['prep_time', 'cook_time', 'total_time']:
    merged[col] = merged[col].map(to_minutes).astype('float64')

# Check
print(f'Shape: {merged.shape}')
print(f'Unique recipe_id: {merged['recipe_id'].is_unique}')
print(f'With Instructions: {merged['has_instructions'].value_counts()}')
print(merged[['prep_time', 'cook_time', 'total_time']].dtypes.to_string())
print(merged[['prep_time', 'cook_time', 'total_time']].isna().sum().to_string())

# Reorder columns
first = ['recipe_id', 'recipe_name', 'has_instructions']
merged = merged[first + [c for c in merged.columns if c not in first]]

# Output
merged.to_csv('clean_recipes.csv', index = False)



