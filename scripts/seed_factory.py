import pymongo
import random
import os
from dotenv import load_dotenv
from datetime import datetime, timedelta
import numpy as np

load_dotenv()

MONGO_URI = os.getenv("MONGO_URI")
client = pymongo.MongoClient(MONGO_URI)

db = client["stridex_factory_db"]

# --- CLEAN SLATE (Optional) ---
db.items.drop()
db.recipes.drop()
db.movements.drop()
print("🗑️  Old factory data cleared.")

# ==========================================
# STEP 9: Create 'items' Collection
# (Holds both Finished Goods and Raw Materials)
# ==========================================
items_data = [
    # --- FINISHED GOODS (Shoes) ---
    {"name": "Running Shoe", "type": "finished", "current_stock": 50, "unit_price": 2200},
    {"name": "Casual Sneaker", "type": "finished", "current_stock": 30, "unit_price": 1800},
    {"name": "Formal Shoe",   "type": "finished", "current_stock": 20, "unit_price": 2500},
    
    # --- RAW MATERIALS (Ingredients) ---
    {"name": "Leather", "type": "raw", "current_stock": 500, "unit": "meters", "lead_time": 7},
    {"name": "Rubber",  "type": "raw", "current_stock": 200, "unit": "kg",     "lead_time": 10},
    {"name": "Glue",    "type": "raw", "current_stock": 100, "unit": "liters", "lead_time": 3},
    {"name": "Laces",   "type": "raw", "current_stock": 1000, "unit": "pairs", "lead_time": 5},
]
db.items.insert_many(items_data)
print(f"✅ Step 9 Complete: Created 'items' collection with {len(items_data)} items.")

# ==========================================
# STEP 10: Create 'recipes' Collection
# (The Bill of Materials: What is needed to make 1 Shoe?)
# ==========================================
recipes_data = [
    {
        "product": "Running Shoe",
        "ingredients": [
            {"name": "Leather", "qty": 0.5}, # Uses 0.5 meters
            {"name": "Rubber",  "qty": 0.2}, # Uses 0.2 kg
            {"name": "Laces",   "qty": 1},   # Uses 1 pair
            {"name": "Glue",    "qty": 0.05} # Uses 0.05 liters
        ]
    },
    {
        "product": "Casual Sneaker",
        "ingredients": [
            {"name": "Leather", "qty": 0.3},
            {"name": "Rubber",  "qty": 0.4},
            {"name": "Laces",   "qty": 1},
            {"name": "Glue",    "qty": 0.05}
        ]
    },
    {
        "product": "Formal Shoe",
        "ingredients": [
            {"name": "Leather", "qty": 0.8},
            {"name": "Rubber",  "qty": 0.1},
            {"name": "Glue",    "qty": 0.1}
        ]
    }
]
db.recipes.insert_many(recipes_data)
print(f"✅ Step 10 Complete: Created 'recipes' collection with {len(recipes_data)} recipes.")

# ==========================================
# STEP 11: Create 'movements' Collection (History)
# (Simulating 365 days of Sales AND Ingredient Usage)
# ==========================================
print("⏳ Generating 365 days of factory history (Steps 11 & 13)...")

movements = []
start_date = datetime.now() - timedelta(days=365)
products = ["Running Shoe", "Casual Sneaker", "Formal Shoe"]

# Load recipes into a dictionary for easy lookup
recipe_map = {r["product"]: r["ingredients"] for r in recipes_data}

# Define seasonality and trends
monthly_seasonality = {
    1: 0.8,  # January (low demand after holidays)
    2: 0.9,  # February
    3: 1.0,  # March
    4: 1.1,  # April
    5: 1.2,  # May (higher demand in summer)
    6: 1.3,  # June
    7: 1.4,  # July
    8: 1.3,  # August
    9: 1.2,  # September
    10: 1.1, # October
    11: 1.0, # November
    12: 1.5  # December (holiday season)
}

# Define product-specific base demand
product_base_demand = {
    "Running Shoe": 50,
    "Casual Sneaker": 30,
    "Formal Shoe": 20
}

# Generate synthetic data with seasonality and randomness
for i in range(365):
    current_date = start_date + timedelta(days=i)
    month = current_date.month
    day_of_week = current_date.weekday()
    is_weekend = day_of_week >= 5

    for product_name in products:
        # Base demand with seasonality
        base_demand = product_base_demand[product_name] * monthly_seasonality[month]

        # Add weekend effect
        if is_weekend:
            base_demand *= 1.2

        # Add random noise
        sales_qty = int(base_demand * random.uniform(0.8, 1.2))

        movements.append({
            "date": current_date,
            "item": product_name,
            "type": "outflow",  # Sales = Outflow
            "qty": sales_qty,
            "month": month,
            "day_of_week": day_of_week,
            "is_weekend": is_weekend
        })

        # Simulate ingredient usage
        my_recipe = recipe_map.get(product_name, [])
        for ing in my_recipe:
            usage_qty = sales_qty * ing["qty"]

            movements.append({
                "date": current_date,
                "item": ing["name"],
                "type": "outflow",  # Usage = Outflow
                "qty": round(usage_qty, 2),
                "month": month,
                "day_of_week": day_of_week,
                "is_weekend": is_weekend
            })

# Bulk Insert (Faster)
if movements:
    db.movements.insert_many(movements)

print(f"✅ Step 11 Complete: Created 'movements' collection with {len(movements)} records.")
print("🚀 Factory Database is READY!")