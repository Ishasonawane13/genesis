from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import psycopg2
from psycopg2 import pool
from psycopg2.extras import RealDictCursor
import xgboost as xgb
import pandas as pd
import os
import json
import numpy as np
from dotenv import load_dotenv
from fastapi.middleware.cors import CORSMiddleware
from contextlib import contextmanager
from collections import defaultdict
from functools import lru_cache
from datetime import datetime, timedelta

# Load environment variables
load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")

# Initialize PostgreSQL Connection Pool (HUGE Performance Boost)
# This reuses existing connections instead of opening new ones every time.
try:
    db_pool = psycopg2.pool.SimpleConnectionPool(
        1, 10, DATABASE_URL,
        keepalives=1,
        keepalives_idle=30,
        keepalives_interval=10,
        keepalives_count=5
    )
    print("✅ Database Connection Pool initialized (Neon).")
except Exception as e:
    print(f"❌ Error initializing connection pool: {e}")
    db_pool = None

@contextmanager
def get_db_cursor():
    conn = db_pool.getconn()
    try:
        # Test if connection is alive, reconnect if needed
        try:
            conn.cursor().execute("SELECT 1")
        except (psycopg2.InterfaceError, psycopg2.OperationalError):
            # Connection is dead, get a fresh one
            db_pool.putconn(conn, close=True)
            conn = psycopg2.connect(DATABASE_URL)
        
        cur = conn.cursor(cursor_factory=RealDictCursor)
        yield cur
        conn.commit()
    except Exception as e:
        try:
            conn.rollback()
        except:
            pass  # Connection might be closed, ignore
        raise e
    finally:
        try:
            db_pool.putconn(conn)
        except:
            pass  # Pool might reject bad connection

# Initialize FastAPI app
app = FastAPI()

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Load the trained model and item map
model_path = "factory_model.json"
map_path = "factory_item_map.json"

if not os.path.exists(model_path) or not os.path.exists(map_path):
    print(f"⚠️ Warning: {model_path} or {map_path} not found. Please run train_model.py first.")
    model = None
    item_map = {}
else:
    model = xgb.Booster()
    model.load_model(model_path)
    with open(map_path, "r") as f:
        item_map = json.load(f)

item_type_map = {"finished": 1, "raw": 0}

class ProduceRequest(BaseModel):
    shoe_name: str
    qty: int

class SellRequest(BaseModel):
    shoe_name: str
    qty: int

class StockUpRequest(BaseModel):
    item_name: str
    qty: int

def run_predictions(item_name, item_meta, history_df):
    if model is None:
        return [0] * 7
        
    qty_series = history_df['qty']
    lag_7 = qty_series.iloc[-7] if len(qty_series) >= 7 else qty_series.mean()
    rolling_mean_7 = qty_series.tail(7).mean()
    rolling_std_7 = qty_series.tail(7).std()

    last_date = history_df['date'].iloc[-1]
    
    features = {
        "item_code": item_map.get(item_name, 0),
        "day_of_week": (last_date.dayofweek + 1) % 7,
        "month": last_date.month,
        "day_of_year": (last_date.timetuple().tm_yday + 1) % 365,
        "is_weekend": 1 if (last_date.dayofweek + 1) % 7 >= 5 else 0,
        "type_code": item_type_map.get(item_meta['type'] if item_meta else 'finished', 0),
        "lag_7": lag_7,
        "rolling_mean_7": rolling_mean_7,
        "rolling_std_7": rolling_std_7
    }

    predictions = []
    feature_names = ['item_code', 'day_of_week', 'month', 'day_of_year', 'is_weekend', 'type_code', 'lag_7', 'rolling_mean_7', 'rolling_std_7']
    
    for i in range(7):
        input_data = pd.DataFrame([features])[feature_names]
        dtrain = xgb.DMatrix(input_data)
        prediction_log = model.predict(dtrain)[0]
        prediction_real = float(np.expm1(prediction_log))
        predictions.append(round(prediction_real, 2))
        
        features['lag_7'] = prediction_real 
        features['day_of_week'] = (features['day_of_week'] + 1) % 7
        features['day_of_year'] = (features['day_of_year'] + 1) % 365
        features['is_weekend'] = 1 if features['day_of_week'] >= 5 else 0
    return predictions

@app.get("/dashboard")
def get_dashboard(item_name: str):
    with get_db_cursor() as cur:
        cur.execute("SELECT movement_date as date, qty FROM movements WHERE item_name = %s AND movement_type = 'outflow' ORDER BY movement_date", (item_name,))
        history = cur.fetchall()

        if not history:
            raise HTTPException(status_code=404, detail=f"No movements found for item: {item_name}")

        cur.execute("SELECT type FROM items WHERE name = %s", (item_name,))
        item_meta = cur.fetchone()
        
        df = pd.DataFrame(history)
        df['date'] = pd.to_datetime(df['date'])
        
        predictions = run_predictions(item_name, item_meta, df)

        for h in history:
            h['date'] = h['date'].isoformat()

        return {"history": history[-30:], "predictions": predictions}

# Cache for dashboard/all - expires every 5 minutes
_dashboard_cache = {"data": None, "timestamp": None}
CACHE_TTL_SECONDS = 300  # 5 minutes

@app.get("/dashboard/all")
def get_all_dashboards():
    """Returns predictions for all finished goods in a single request."""
    global _dashboard_cache
    
    # Return cached data if fresh
    now = datetime.now()
    if _dashboard_cache["data"] and _dashboard_cache["timestamp"]:
        age = (now - _dashboard_cache["timestamp"]).total_seconds()
        if age < CACHE_TTL_SECONDS:
            return _dashboard_cache["data"]
    
    with get_db_cursor() as cur:
        # Only fetch last 30 days of data (we only need 7 for predictions)
        cutoff_date = now - timedelta(days=30)
        
        cur.execute("""
            SELECT 
                i.name, i.type, i.current_stock,
                m.movement_date as date, m.qty
            FROM items i
            LEFT JOIN movements m ON i.name = m.item_name 
                AND m.movement_type = 'outflow'
                AND m.movement_date >= %s
            WHERE i.type = 'finished'
            ORDER BY i.name, m.movement_date
        """, (cutoff_date,))
        all_data = cur.fetchall()
        
        items_data = defaultdict(lambda: {"history": [], "current_stock": 0, "type": "finished"})
        
        for row in all_data:
            item_name = row['name']
            items_data[item_name]['current_stock'] = row['current_stock']
            items_data[item_name]['type'] = row['type']
            if row['date'] is not None:
                items_data[item_name]['history'].append({'date': row['date'], 'qty': row['qty']})
        
        results = {}
        for item_name, data in items_data.items():
            if data['history']:
                df = pd.DataFrame(data['history'])
                df['date'] = pd.to_datetime(df['date'])
                predictions = run_predictions(item_name, data, df)
                results[item_name] = {
                    "predictions": predictions,
                    "current_stock": data['current_stock']
                }
        
        # Cache the result
        _dashboard_cache = {"data": results, "timestamp": now}
        
        return results

@app.get("/inventory")
def get_inventory():
    with get_db_cursor() as cur:
        cur.execute("SELECT name, type, current_stock, unit, unit_price, lead_time_days FROM items")
        items = cur.fetchall()
        return {"inventory": items}

@app.post("/produce")
def produce_item(request: ProduceRequest):
    shoe_name = request.shoe_name
    qty = request.qty
    
    global _dashboard_cache
    _dashboard_cache = {"data": None, "timestamp": None}  # Invalidate cache

    with get_db_cursor() as cur:
        cur.execute("SELECT ingredient_name, quantity_required FROM recipes WHERE product_name = %s", (shoe_name,))
        ingredients = cur.fetchall()
        if not ingredients:
            raise HTTPException(status_code=404, detail="Shoe recipe not found")

        for ing in ingredients:
            cur.execute("SELECT current_stock FROM items WHERE name = %s", (ing['ingredient_name'],))
            item = cur.fetchone()
            needed = ing['quantity_required'] * qty
            if not item or item['current_stock'] < needed:
                raise HTTPException(status_code=400, detail=f"Not enough stock for {ing['ingredient_name']}")
        
        # Deduct raw materials according to recipe
        materials_used = []
        for ing in ingredients:
            used_qty = ing['quantity_required'] * qty
            cur.execute("UPDATE items SET current_stock = current_stock - %s WHERE name = %s", (used_qty, ing['ingredient_name']))
            cur.execute("INSERT INTO movements (item_name, movement_type, qty, movement_date) VALUES (%s, 'outflow', %s, NOW())", (ing['ingredient_name'], used_qty))
            materials_used.append(f"{ing['ingredient_name']}: -{used_qty}")

        cur.execute("UPDATE items SET current_stock = current_stock + %s WHERE name = %s", (qty, shoe_name))
        cur.execute("INSERT INTO movements (item_name, movement_type, qty, movement_date) VALUES (%s, 'inflow', %s, NOW())", (shoe_name, qty))
        
        return {
            "message": f"Successfully produced {qty} units of {shoe_name}",
            "materials_consumed": materials_used
        }

@app.post("/sell")
def sell_item(request: SellRequest):
    shoe_name = request.shoe_name
    qty = request.qty
    
    global _dashboard_cache
    _dashboard_cache = {"data": None, "timestamp": None}  # Invalidate cache

    with get_db_cursor() as cur:
        cur.execute("SELECT current_stock FROM items WHERE name = %s", (shoe_name,))
        item = cur.fetchone()
        if not item or item['current_stock'] < qty:
            raise HTTPException(status_code=400, detail=f"Not enough stock for {shoe_name}")

        cur.execute("UPDATE items SET current_stock = current_stock - %s WHERE name = %s", (qty, shoe_name))
        cur.execute("INSERT INTO movements (item_name, movement_type, qty, movement_date) VALUES (%s, 'outflow', %s, NOW())", (shoe_name, qty))
        
        return {"message": f"Successfully sold {qty} units of {shoe_name}"}

@app.post("/stock-up")
def stock_up_item(request: StockUpRequest):
    """Add stock to raw materials only (buying from vendor)."""
    item_name = request.item_name
    qty = request.qty
    
    global _dashboard_cache
    _dashboard_cache = {"data": None, "timestamp": None}  # Invalidate cache

    with get_db_cursor() as cur:
        cur.execute("SELECT name, type FROM items WHERE name = %s", (item_name,))
        item = cur.fetchone()
        if not item:
            raise HTTPException(status_code=404, detail=f"Item {item_name} not found")
        
        if item['type'] != 'raw':
            raise HTTPException(status_code=400, detail=f"Stock-up is only for raw materials. Use 'produce' for finished goods.")

        cur.execute("UPDATE items SET current_stock = current_stock + %s WHERE name = %s", (qty, item_name))
        cur.execute("INSERT INTO movements (item_name, movement_type, qty, movement_date) VALUES (%s, 'inflow', %s, NOW())", (item_name, qty))
        
        return {"message": f"Successfully purchased {qty} units of {item_name} from vendor"}