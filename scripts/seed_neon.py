import os
import random
import psycopg2
from psycopg2.extras import execute_values
from datetime import datetime, timedelta
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# GET NEON CONNECTION STRING
# Ensure you add DATABASE_URL to your .env file!
DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    print("❌ ERROR: DATABASE_URL not found in .env file.")
    print("Please add your Neon connection string as DATABASE_URL=postgresql://user:pass@host/dbname")
    exit(1)

def seed_neon():
    try:
        # Connect to Neon
        conn = psycopg2.connect(DATABASE_URL)
        cur = conn.cursor()
        print("🔌 Connected to Neon PostgreSQL.")

        # ==========================================
        # STEP 1: DROP TABLES (CLEAN SLATE)
        # ==========================================
        cur.execute("DROP TABLE IF EXISTS movements CASCADE;")
        cur.execute("DROP TABLE IF EXISTS recipes CASCADE;")
        cur.execute("DROP TABLE IF EXISTS items CASCADE;")
        print("🗑️  Old tables dropped.")

        # ==========================================
        # STEP 2: CREATE TABLES (Matching Core App Schema)
        # ==========================================
        cur.execute("""
            CREATE TABLE items (
                id SERIAL PRIMARY KEY,
                name TEXT UNIQUE NOT NULL,
                type VARCHAR(20) NOT NULL,
                current_stock FLOAT DEFAULT 0,
                unit TEXT,
                unit_price NUMERIC(10, 2),
                lead_time_days INT DEFAULT 7,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        cur.execute("""
            CREATE TABLE recipes (
                id SERIAL PRIMARY KEY,
                product_name TEXT REFERENCES items(name) ON DELETE CASCADE,
                ingredient_name TEXT REFERENCES items(name) ON DELETE CASCADE,
                quantity_required FLOAT NOT NULL,
                UNIQUE(product_name, ingredient_name)
            );
        """)

        cur.execute("""
            CREATE TABLE movements (
                id SERIAL PRIMARY KEY,
                item_name TEXT REFERENCES items(name) ON DELETE CASCADE,
                movement_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                movement_type VARCHAR(10) NOT NULL,
                qty FLOAT NOT NULL,
                month INT,
                day_of_week INT,
                is_weekend BOOLEAN
            );
        """)

        # Add Indexes for AI performance
        cur.execute("CREATE INDEX idx_movements_item_date ON movements(item_name, movement_date);")
        cur.execute("CREATE INDEX idx_items_type ON items(type);")
        
        print("🏗️  Tables and Indexes created successfully.")

        # ==========================================
        # STEP 3: INSERT ITEMS
        # ==========================================
        items_data = [
            ("Running Shoe", "finished", 50, "pairs", 2200, 7),
            ("Casual Sneaker", "finished", 30, "pairs", 1800, 7),
            ("Formal Shoe", "finished", 20, "pairs", 2500, 7),
            ("Leather", "raw", 500, "meters", 0, 7),
            ("Rubber", "raw", 200, "kg", 0, 10),
            ("Glue", "raw", 100, "liters", 0, 3),
            ("Laces", "raw", 1000, "pairs", 0, 5),
        ]
        execute_values(cur, """
            INSERT INTO items (name, type, current_stock, unit, unit_price, lead_time_days)
            VALUES %s
        """, items_data)
        print(f"✅ Created {len(items_data)} items.")

        # ==========================================
        # STEP 4: INSERT RECIPES
        # ==========================================
        recipes_data = [
            ("Running Shoe", "Leather", 0.5),
            ("Running Shoe", "Rubber", 0.2),
            ("Running Shoe", "Laces", 1.0),
            ("Running Shoe", "Glue", 0.05),
            ("Casual Sneaker", "Leather", 0.3),
            ("Casual Sneaker", "Rubber", 0.4),
            ("Casual Sneaker", "Laces", 1.0),
            ("Casual Sneaker", "Glue", 0.05),
            ("Formal Shoe", "Leather", 0.8),
            ("Formal Shoe", "Rubber", 0.1),
            ("Formal Shoe", "Glue", 0.1),
        ]
        execute_values(cur, """
            INSERT INTO recipes (product_name, ingredient_name, quantity_required)
            VALUES %s
        """, recipes_data)
        print(f"✅ Created {len(recipes_data)} recipes.")

        # ==========================================
        # STEP 5: GENERATE MOVEMENTS (HISTORY)
        # ==========================================
        print("⏳ Generating 365 days of factory history...")
        
        movements = []
        start_date = datetime.now() - timedelta(days=365)
        
        monthly_seasonality = {
            1: 0.8, 2: 0.9, 3: 1.0, 4: 1.1, 5: 1.2, 6: 1.3,
            7: 1.4, 8: 1.3, 9: 1.2, 10: 1.1, 11: 1.0, 12: 1.5
        }
        product_base_demand = {
            "Running Shoe": 50,
            "Casual Sneaker": 30,
            "Formal Shoe": 20
        }

        # --- NATIONAL HOLIDAYS & TRENDS ---
        # (Month, Day) -> Demand Multiplier
        national_holidays = {
            (1, 1): 2.5,   # New Year 
            (1, 26): 1.8,  # Republic Day
            (8, 15): 1.8,  # Independence Day
            (10, 2): 1.5,  # Gandhi Jayanti
            (10, 24): 3.0, # Diwali Peak (Estimated)
            (12, 25): 2.8, # Christmas
            (12, 31): 2.2, # New Year Eve
        }
        
        # Recipe map for ingredients
        recipe_map = {}
        for p, i, q in recipes_data:
            if p not in recipe_map: recipe_map[p] = []
            recipe_map[p].append((i, q))

        for i in range(365):
            current_date = start_date + timedelta(days=i)
            month = current_date.month
            day = current_date.day
            day_of_week = current_date.weekday() # 0=Mon, 6=Sun
            is_weekend = day_of_week >= 5

            daily_raw_usage = {} # {ing_name: total_qty}

            for product_name, base_qty in product_base_demand.items():
                seasonal_demand = base_qty * monthly_seasonality[month]
                
                # Apply Holiday Trend
                holiday_multiplier = national_holidays.get((month, day), 1.0)
                
                # Special Case: Pre-holiday surge (3 days before holiday)
                is_pre_holiday = False
                for h_month, h_day in national_holidays.keys():
                    h_date = datetime(current_date.year, h_month, h_day)
                    if 0 < (h_date - current_date).days <= 3:
                        is_pre_holiday = True
                        break
                
                if holiday_multiplier > 1.0:
                    seasonal_demand *= holiday_multiplier
                elif is_pre_holiday:
                    seasonal_demand *= 1.5 # 50% bump before holidays

                if is_weekend: seasonal_demand *= 1.2
                
                sales_qty = int(seasonal_demand * random.uniform(0.8, 1.2))

                # Shoe sale (outflow) - Kept separate as they are different products
                movements.append((
                    product_name, current_date, 'outflow', float(sales_qty),
                    month, day_of_week, is_weekend
                ))

                # Ingredient usage calculation (summing them up for the day)
                for ing_name, ing_qty in recipe_map[product_name]:
                    usage = sales_qty * ing_qty
                    daily_raw_usage[ing_name] = daily_raw_usage.get(ing_name, 0) + usage

            # Store aggregated raw material usage for the day
            for ing_name, total_usage in daily_raw_usage.items():
                movements.append((
                    ing_name, current_date, 'outflow', float(round(total_usage, 2)),
                    month, day_of_week, is_weekend
                ))

        # BULK INSERT MOVEMENTS
        execute_values(cur, """
            INSERT INTO movements (item_name, movement_date, movement_type, qty, month, day_of_week, is_weekend)
            VALUES %s
        """, movements)

        conn.commit()
        print(f"✅ Created {len(movements)} movement records in Neon.")
        print("🚀 Neon Database is READY for AI Training!")

    except Exception as e:
        print(f"❌ ERROR: {e}")
        if conn: conn.rollback()
    finally:
        if cur: cur.close()
        if conn: conn.close()

if __name__ == "__main__":
    seed_neon()
