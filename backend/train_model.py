import pandas as pd
import numpy as np
import psycopg2
import xgboost as xgb
from sklearn.metrics import mean_absolute_percentage_error
from sklearn.model_selection import train_test_split
import json
import os
import joblib
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Use DATABASE_URL from .env
DATABASE_URL = os.getenv("DATABASE_URL")

print("⏳ Fetching data from Neon PostgreSQL...")

# Debugging: Verify DATABASE_URL
print("🔍 Verifying DATABASE_URL...")
# (Hidden for security)

try:
    conn = psycopg2.connect(DATABASE_URL)
    print("✅ Connected to Neon.")
    
    # Fetch only 'outflow' movements (Sales & Usage) 
    # Use item_name instead of item to match Neon schema
    query = "SELECT * FROM movements WHERE movement_type = 'outflow'"
    df = pd.read_sql(query, conn)
    
    # Fetch item types for features
    items_query = "SELECT name, type FROM items"
    items_df = pd.read_sql(items_query, conn)
    
    conn.close()
except Exception as e:
    print(f"❌ Error connecting to Neon: {e}")
    exit()

if df.empty:
    print("❌ Error: No data found in Neon! Did you run scripts/seed_neon.py?")
    exit()

# Harmonize column names to match what the logic below expects
df = df.rename(columns={'item_name': 'item', 'movement_date': 'date'})

print(f"✅ Loaded {len(df)} rows of history.")

# 2. FEATURE ENGINEERING (The Secret Sauce)
# ==========================================
print("🧠 Engineering AI Features...")

# A. Date Parsing
df['date'] = pd.to_datetime(df['date'])
df = df.sort_values(['item', 'date']) # CRITICAL: Sort for lag creation

# B. Encode Items (Text -> Numbers)
# We need to save this map to use it in the API later
unique_items = df['item'].unique()
item_map = {str(name): int(i) for i, name in enumerate(unique_items)}

# Save the map immediately
with open("factory_item_map.json", "w") as f:
    json.dump(item_map, f, indent=4)
print("🗺️  Item Map saved to 'factory_item_map.json'")

df['item_code'] = df['item'].map(item_map)

# C. Time Features (Postgres might already provide some, but we calculate here for consistency)
df['day_of_week'] = df['date'].dt.dayofweek
df['month'] = df['date'].dt.month
df['day_of_year'] = df['date'].dt.dayofyear
df['is_weekend'] = (df['day_of_week'] >= 5).astype(int)

# D. Lag Features
lags = [1, 7, 14, 28]
for lag in lags:
    df[f'lag_{lag}'] = df.groupby('item')['qty'].shift(lag)

# E. Rolling Features
df['rolling_mean_7'] = df.groupby('item')['qty'].shift(1).rolling(7).mean()
df['rolling_std_7']  = df.groupby('item')['qty'].shift(1).rolling(7).std()

# F. Type Code
item_type_map = {"finished": 1, "raw": 0}
items_df['type_code'] = items_df['type'].map(item_type_map)

# Merge type_code into the main dataframe
df = df.merge(items_df[['name', 'type_code']], left_on='item', right_on='name', how='left')
df = df.drop(columns=['name'])

# G. Clean NAs (Created by shifting)
df = df.dropna()

# Update Features List
features = [
    'item_code', 'day_of_week', 'month', 'day_of_year', 'is_weekend',
    'type_code', 'lag_7', 'rolling_mean_7', 'rolling_std_7'
]
target = 'qty'

# Log Transform the Target
df['qty_log'] = np.log1p(df['qty'])

X = df[features]
y = df['qty_log']

# Time-Based Split (Train on Past, Test on Future)
# We take the last 30 days as the Test set
split_point = int(len(df) * 0.9) 
X_train, X_test = X.iloc[:split_point], X.iloc[split_point:]
y_train, y_test = y.iloc[:split_point], y.iloc[split_point:]

print(f"🏋️  Training on {len(X_train)} rows, Testing on {len(X_test)} rows...")

# 4. TRAIN XGBOOST
# ==========================================
model = xgb.XGBRegressor(
    n_estimators=1000,      # Lots of trees
    learning_rate=0.05,     # Slow and steady learning
    max_depth=6,            # Depth of decisions
    early_stopping_rounds=50, # Stop if it stops improving
    n_jobs=-1               # Use all CPU cores
)

# We need a validation set for early stopping
model.fit(
    X_train, y_train, 
    eval_set=[(X_test, y_test)], 
    verbose=False
)

print("✅ Model Trained!")

# Save Model
model.save_model("factory_model.json")
print("💾 Model saved to 'factory_model.json'")

# 5. EVALUATE (Check Accuracy)
# ==========================================
# Predict on Test Set
preds_log = model.predict(X_test)

# Convert Log predictions back to Real numbers
preds_real = np.expm1(preds_log) 
y_test_real = np.expm1(y_test)

# Calculate Accuracy (MAPE)
mape = mean_absolute_percentage_error(y_test_real, preds_real)
accuracy = 100 - (mape * 100)

print("------------------------------------------------")
print(f"🎯 GLOBAL MODEL ACCURACY: {accuracy:.2f}%")
print("------------------------------------------------")

# Show a few examples
result_df = X_test.copy()
result_df['Actual'] = y_test_real
result_df['Predicted'] = preds_real
result_df['Item_Code'] = result_df['item_code']

# Inverse map to see names
inv_map = {v: k for k, v in item_map.items()}
result_df['Item_Name'] = result_df['Item_Code'].map(inv_map)

print("\n🔍 Sample Predictions:")
print(result_df[['Item_Name', 'Actual', 'Predicted']].head(5))