from dotenv import load_dotenv
load_dotenv()  # Load environment variables from .env file

from datetime import datetime, timedelta, UTC
import os
import random
import secrets
from typing import List, Optional

import asyncio
from fastapi import FastAPI, HTTPException, Request, Security, Depends, BackgroundTasks, APIRouter
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.security import OAuth2PasswordBearer
from fastapi.security.api_key import APIKeyHeader
from fastapi.staticfiles import StaticFiles
import httpx
from jose import jwt
import mysql.connector
from mysql.connector import pooling
from passlib.context import CryptContext
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from bot_utilities import print_notify

# --- Configure App ---

API_KEY = os.getenv("API_KEY")
api_key_header = APIKeyHeader(name="X-API-KEY")

SECRET_KEY = os.getenv("JWT_SECRET_KEY")
ALGORITHM = "HS256"

app = FastAPI()

# Mount static files and configure CORS
app.mount("/images", StaticFiles(directory="images"), name="images")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://mtg.deklenn.dev",   # Frontend origin, 
        "http://localhost:3000"     # Local testing 
        ], 
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Add limiter to prevent registration spam
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Dependency to verify API key for router calls
def verify_api_key(key: str = Security(api_key_header)):

    if key != API_KEY:
        raise HTTPException(status_code=403, detail="Invalid API Key")
    return key

# Define a router for protected routes
api_router = APIRouter(dependencies=[Depends(verify_api_key)])

# --- DB Setup ---

db_pool = pooling.MySQLConnectionPool(
    pool_name="mtg_pool",
    pool_size=5,
    host="localhost",
    user="root",
    password="",
    database="mtg_inventory"
)

def get_db():
    return db_pool.get_connection()

# --- Security ---

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")

# Hashes a password to store to db
def hash_password(password: str):
    return pwd_context.hash(password)

# Cross check password against stored hash
def verify_password(plain_password: str, hashed_password: str):
    return pwd_context.verify(plain_password, hashed_password)

# Creates a JWT access token for saved login sessions
def create_JWT(data: dict):

    to_encode = data.copy()
    expire = datetime.now(UTC) + timedelta(hours=2) # Tokens valid for 2 hours
    to_encode.update({"exp": expire})

    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

# Get user from JWT token
def JWT_get_user(token: str = Depends(oauth2_scheme)):

    try:

        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: int = payload.get("user_id")

        if user_id is None:
            raise HTTPException(status_code=401, detail="Invalid token")
        
        return user_id
    
    except:
        raise HTTPException(status_code=401, detail="Could not validate credentials")

# Gets a user by username
def username_get_user(username: str):

    db = get_db()
    with db.cursor(dictionary=True) as cursor:
        try:

            cursor.execute(
                """
                SELECT * 
                FROM users 
                WHERE username = %s
                """, 
                (username,)
            )
            user = cursor.fetchone()

            return user
        
        except mysql.connector.Error as e:

            print(f"User fetch error: {e}")
            
            raise HTTPException(status_code=500, detail="Database error.")
        
        finally:
            db.close()

# Check if user is a dummy account
def check_is_dummy(id: int | None = None, username: str | None = None) -> bool:

    if id is None: 

        if username is None:
            raise ValueError("You must provide either an id or a username")
        
        id = username_get_user(username)['id']


    db = get_db()
    with db.cursor(dictionary=True) as cursor:
        try:

            cursor.execute(
                """
                SELECT is_dummy 
                FROM users 
                WHERE id = %s
                """, 
                (id,)
            )
            result = cursor.fetchone()

            return bool(result and result.get('is_dummy'))
        
        except mysql.connector.Error as e:

            print(f"Dummy check error: {e}")
            
            raise HTTPException(status_code=500, detail="Database error.")
        
        finally:
            db.close()

# Sends a verification DM via discord
async def trigger_discord_bot(discord_handle: str, token: str, username: str):

    try:
        async with httpx.AsyncClient() as client:

            response = await client.post(
                "http://localhost:8001/send_verify_dm", 
                json={"discord_handle": discord_handle, "token": token},
                timeout=5.0
            )
            
            data = response.json()
            print_notify(f"Discord verification DM sent to {discord_handle} for user {username}.", severity=3)

            db = get_db()
            with db.cursor() as cursor:

                if data.get("status") == "success":

                    discord_id = data.get("discord_id")

                    cursor.execute(
                        """
                        UPDATE pending_users 
                        SET discord_id = %s 
                        WHERE verify_token = %s
                        """,
                        (discord_id, token)
                    )

                else:

                    cursor.execute(
                        """
                        DELETE FROM pending_users 
                        WHERE verify_token = %s
                        """, 
                        (token,)
                    )
                    print_notify(f"Failed to DM {discord_handle} for user {username}. Pending user deleted.", severity=1)
         
                db.commit()  
            db.close()

        if data.get("status") == "success":
            
            await asyncio.sleep(300)  # Sleep for 5 minutes
            
            db = get_db()
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    DELETE FROM pending_users 
                    WHERE verify_token = %s
                    """, 
                    (token,)
                )
                
                if cursor.rowcount > 0:
                    print_notify(f"Verification for {username} timed out after 5 minutes. Removed from pending.", severity=3)

                db.commit()
            db.close()
                
    except Exception as e:
        print_notify(f"Failed to communicate with Discord bot: {e}", severity=1)
        raise HTTPException(status_code=500, detail="Failed to communicate with Discord bot.")

def reset_dummy_collection(user_id: int):

    if check_is_dummy(id=user_id):

        db = get_db()
        with db.cursor(dictionary=True) as cursor:
            try:

                cursor.execute(
                    """
                    DELETE FROM inventory 
                    WHERE user_id = %s
                    """, 
                    (user_id,)
                    )
                
                default_cards = [
                    {"name": "Arcane Signet", "qty": 3},
                    {"name": "Atraxa, Praetors' Voice", "qty": 1},
                    {"name": "Blood Artist", "qty": 1},
                    {"name": "Command Tower", "qty": 4},
                    {"name": "Curse of the Swine", "qty": 1},
                    {"name": "Fog", "qty": 1},
                    {"name": "Forest", "qty": 8},
                    {"name": "Gnostro, Voice of the Crags", "qty": 1},
                    {"name": "Henzie \"Toolbox\" Torre", "qty": 1},
                    {"name": "Reconnaissance Mission", "qty": 1},
                    {"name": "Shiny Impetus", "qty": 2},
                    {"name": "Sol Ring", "qty": 2},
                    {"name": "Windborn Muse", "qty": 2},
                ]

                names = [card["name"] for card in default_cards]
                placeholders = ', '.join(['%s'] * len(names))
                
                
                card_quantities = {}
                for card in default_cards:
                    card_quantities[card["name"]] = card_quantities.get(card["name"], 0) + card["qty"]
                
                card_names = list(card_quantities.keys())

                if not card_names:
                    return {"status": "success", "message": "No cards provided."}

                placeholders = ', '.join(['%s'] * len(card_names))
                
                cursor.execute(
                    f"""
                    SELECT card_name, oracle_id 
                    FROM ref_cards 
                    WHERE card_name IN ({placeholders})
                    """, 
                    tuple(card_names))
                ref_map = {row['card_name']: row['oracle_id'] for row in cursor.fetchall()}

                missing_cards = [name for name in card_names if name not in ref_map]

                if missing_cards:
                    raise HTTPException(
                        status_code=404, 
                        detail=f"Import aborted. Cards not found in database: {', '.join(missing_cards)}"
                    )

                insert_data = []
                total_cards_added = 0
                
                for name, qty in card_quantities.items():

                    if name in ref_map:

                        insert_data.append((user_id, ref_map[name], qty))
                        total_cards_added += qty

                if not insert_data:
                    return {"status": "success", "message": "No valid cards found to add."}
                
                cursor.executemany(
                    """
                    INSERT INTO inventory (user_id, oracle_id, quantity) 
                    VALUES (%s, %s, %s)
                    ON DUPLICATE KEY UPDATE quantity = quantity + VALUES(quantity)
                    """, 
                    insert_data
                )

                db.commit()

                print_notify(f"Dummy user reset.")

                return {"status": "success", "message": f"Added {total_cards_added} cards."}
            
            except mysql.connector.Error as e:

                db.rollback()

                print(f"Dummy reset error: {e}")
                
                raise HTTPException(status_code=500, detail="Database error.")
        
            finally:
                db.close()

# Give every owned card a ranking row
def ensure_ranking_rows(cursor, user_id: int):
    cursor.execute(
        """
        INSERT IGNORE INTO card_rankings (user_id, oracle_id)
        SELECT user_id, oracle_id
        FROM inventory
        WHERE user_id = %s AND quantity > 0
        """,
        (user_id,)
    )

# Gets a user's card rankings 
def get_ranked_inventory(cursor, user_id: int):
    cursor.execute(
        """
        SELECT
            r.oracle_id,
            r.card_name,
            r.type_line,
            r.mana_cost,
            r.rarity,
            i.quantity,

            cr.rating,
            cr.comparisons,
            cr.wins,
            cr.losses

        FROM (
            SELECT user_id, oracle_id, CAST(SUM(quantity) AS SIGNED) AS quantity
            FROM inventory
            WHERE user_id = %s
            GROUP BY user_id, oracle_id
        ) i

        JOIN ref_cards r
            ON r.oracle_id = i.oracle_id

        JOIN card_rankings cr
            ON cr.user_id = i.user_id
            AND cr.oracle_id = i.oracle_id

        WHERE i.quantity > 0

        ORDER BY
            cr.rating DESC,
            r.card_name ASC
        """,
        (user_id,)
    )

    return cursor.fetchall()

# Get all pairs already ranked
def get_seen_pairs(cursor, user_id: int):
    cursor.execute(
        """
        SELECT card_a_oracle_id, card_b_oracle_id
        FROM card_rank_comparisons
        WHERE user_id = %s
        """,
        (user_id,)
    )

    return {
        (row["card_a_oracle_id"], row["card_b_oracle_id"])
        for row in cursor.fetchall()
    }

# Ensure the pairs are always in same order
def normalize_pair(first_oracle_id: str, second_oracle_id: str):
    return tuple(sorted((
        first_oracle_id,
        second_oracle_id
    )))

# Choose next pair to rank
def choose_ranking_pair(cards: list[dict], seen_pairs: set[tuple[str, str]]):

    if len(cards) < 2:
        return []

    unseen_cards = [
        card
        for card in cards
        if card["comparisons"] == 0
    ]

    if len(unseen_cards) >= 2:
        first, second = random.sample(unseen_cards, 2)

        return [first, second]

    if len(unseen_cards) == 1:
        unseen = unseen_cards[0]

        opponents = [
            card
            for card in cards
            if card["oracle_id"] != unseen["oracle_id"]
            and normalize_pair(
                unseen["oracle_id"],
                card["oracle_id"]
            ) not in seen_pairs
        ]
        if opponents:
            opponent = min(
                opponents,
                key=lambda card: (
                    card["comparisons"],
                    abs(card["rating"] - unseen["rating"])
                )
            )

        return [unseen, opponent]

    ordered_cards = sorted(
        cards,
        key=lambda card: (
            -card["rating"],
            card["card_name"]
        )
    )

    candidates = []

    for first_index, first in enumerate(ordered_cards):

        for second in ordered_cards[first_index + 1:]:

            pair = normalize_pair(first["oracle_id"], second["oracle_id"])

            if pair in seen_pairs:
                continue

            rating_difference = abs(first["rating"] - second["rating"])

            comparison_balance = (first["comparisons"] + second["comparisons"])

            score = (rating_difference + comparison_balance * 3)

            candidates.append((score, first, second))

    if not candidates:
        return []

    _, first, second = min(
        candidates,
        key=lambda candidate: candidate[0]
    )

    return [first, second]


def build_ranking_state(cursor, user_id: int):

    ensure_ranking_rows(cursor, user_id)

    cards = get_ranked_inventory(cursor, user_id)
    seen_pairs = get_seen_pairs(cursor, user_id)

    selected_cards = choose_ranking_pair(cards, seen_pairs)

    seen_cards = sum(1 for card in cards if card["comparisons"] > 0)

    total_comparisons = sum(card["comparisons"] for card in cards) // 2

    phase = ("initial" if seen_cards < len(cards) else "refinement")

    ranking_complete = (len(cards) > 0 and all(card["comparisons"] > 0 for card in cards))

    ranking = []

    for index, card in enumerate(cards):
        ranking.append({
            **card,
            "rank": index + 1
        })

    return {
        "phase": phase,
        "complete": ranking_complete,
        "total_cards": len(cards),
        "seen_cards": seen_cards,
        "total_comparisons": total_comparisons,
        "cards": selected_cards,
        "ranking": ranking
    }

# --- Account Routes ---

class UserCreateRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=20, pattern="^[a-zA-Z0-9_]+$")
    password: str = Field(..., min_length=8, max_length=100)
    discord: str = Field(..., max_length=32)

class UserLoginRequest(BaseModel):
    username: str
    password: str

# Register a user account
@app.post("/register_user")
@limiter.limit("5/hour") # Limit to 5 requests per hour
def register_user(user: UserCreateRequest, request: Request, background_tasks: BackgroundTasks):
    
    if user.username.strip().lower() in ["admin", "root", "system", "api"]:
        raise HTTPException(status_code=400, detail="Invalid username.")

    if username_get_user(user.username):
        raise HTTPException(status_code=409, detail="Username already taken.")

    # Hash the password before it touches the database
    hashed_pass = hash_password(user.password)
    verify_token = secrets.token_hex(8)
    
    db = get_db()
    with db.cursor(dictionary=True) as cursor:
        try:

            cursor.execute(
                """
                INSERT INTO pending_users (verify_token, username, password_hash, discord_handle) 
                VALUES (%s, %s, %s, %s)
                """, 
                (verify_token, user.username, hashed_pass, user.discord)
            )

            db.commit()

            # Send discord verification DM in the background
            background_tasks.add_task(trigger_discord_bot, user.discord, verify_token, user.username)

            return {
                "status": "success", 
                "message": "Account pending, please check Discord for your verification link."
            }
        
        except mysql.connector.Error as e:

            db.rollback()

            print(f"Register error: {e}")

            if e.errno == 1062: # Duplicate entry error
                raise HTTPException(status_code=409, detail="Username already taken.")
            
            raise HTTPException(status_code=500, detail="Database error.")
        
        finally:
            db.close()

# Verify a new account
@app.get("/verify", response_class=HTMLResponse)
def verify(token: str):

    db = get_db()
    with db.cursor(dictionary=True) as cursor:
        try:

            cursor.execute(
                """
                SELECT * 
                FROM pending_users 
                WHERE verify_token = %s
                """, 
                (token,)
            )
            pending_user = cursor.fetchone()

            if not pending_user:
                return """
                <html><body style="background-color: #09090b; color: white; text-align: center; padding-top: 50px;">
                    <h2>Verification Failed</h2>
                    <p>Invalid or expired verification link.</p>
                </body></html>
                """

            cursor.execute(
                """
                INSERT INTO users (username, password_hash, discord_handle, discord_id, is_active)
                VALUES (%s, %s, %s, %s, 1)
                """, 
                (
                pending_user['username'], 
                pending_user['password_hash'], 
                pending_user['discord_handle'], 
                pending_user['discord_id']
            ))

            cursor.execute(
                """
                DELETE FROM pending_users 
                WHERE verify_token = %s
                """,
                (token,)
            )

            db.commit()
            
            print_notify(f"User verified: {pending_user['username']}", severity=0)
            
            return f"""
            <html>
                <head>
                    <meta http-equiv="refresh" content="3;url=https://mtg.deklenn.dev" />
                </head>
                <body style="background-color: #09090b; color: white; font-family: sans-serif; text-align: center; padding-top: 50px;">
                    <h2>Account Verified!</h2>
                    <p>Welcome to MTG Inventory, {pending_user['username']}. Redirecting you to login...</p>
                </body>
            </html>
            """

        except mysql.connector.Error as e:

            db.rollback()

            print(f"Verification error: {e}")

            if e.errno == 1062:
                
                cursor.execute(
                    "DELETE FROM pending_users WHERE verify_token = %s", 
                    (token,)
                )
                
                db.commit()

                return "<html><body style='color: white; background: #09090b'><h2>Error</h2><p>This username was taken while you were pending.</p></body></html>"
            
            return "<html><body style='color: white; background: #09090b'><h2>Error</h2><p>Database error during verification.</p></body></html>"
        
        finally:
            db.close()

# Start a user session
@api_router.post("/login_user")
def login_user(request: UserLoginRequest):

    user = username_get_user(request.username)

    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    if not user.get('is_active'):
        raise HTTPException(status_code=403, detail="Account is suspended or inactive.")

    if not verify_password(request.password, user['password_hash']):
        raise HTTPException(status_code=401, detail="Invalid password.")
    
    if user.get('is_dummy') == 1:
        reset_dummy_collection(user['id'])

    token = create_JWT(data={"user_id": user['id']})

    print_notify(f"User logged in: {request.username}")

    return {"access_token": token, "token_type": "bearer", "user_id": user['id']}

# --- Inventory Routes ---

class CardRequest(BaseModel):
    name: str
    quantity: int = 1
    set_code: Optional[str] = None
    collector_number: Optional[str] = None

class BulkCardRequest(BaseModel):
    cards: List[CardRequest]

def group_card_requests(cards: List[CardRequest]):

    grouped = {}
    for card in cards:

        set_code = (card.set_code or '').strip().lower() or None
        number = (card.collector_number or '').strip() or None

        key = (card.name, set_code, number if set_code else None)
        grouped[key] = grouped.get(key, 0) + card.quantity

    return grouped

def card_label(name: str, set_code: Optional[str], number: Optional[str]):

    label = name
    if set_code:
        label += f" ({set_code.upper()})"
    if number:
        label += f" {number}"

    return label

def resolve_card_requests(cursor, grouped: dict):

    names = list({name for name, _, _ in grouped})
    placeholders = ', '.join(['%s'] * len(names))

    cursor.execute(
        f"""
        SELECT card_name, oracle_id
        FROM ref_cards
        WHERE card_name IN ({placeholders})
        """,
        tuple(names)
    )
    ref_map = {row['card_name']: row['oracle_id'] for row in cursor.fetchall()}

    missing_cards = [name for name in names if name not in ref_map]

    if missing_cards:
        raise HTTPException(
            status_code=404,
            detail=f"Cards not found in database: {', '.join(missing_cards)}"
        )

    set_requests = [(ref_map[name], set_code) for name, set_code, _ in grouped if set_code]
    printings = {}

    if set_requests:

        oracle_ids = list({oracle_id for oracle_id, _ in set_requests})
        set_codes = list({set_code for _, set_code in set_requests})

        cursor.execute(
            f"""
            SELECT scryfall_id, oracle_id, set_code, collector_number
            FROM ref_printings
            WHERE oracle_id IN ({', '.join(['%s'] * len(oracle_ids))})
              AND set_code IN ({', '.join(['%s'] * len(set_codes))})
            ORDER BY lang = 'en' DESC, CAST(collector_number AS UNSIGNED), collector_number
            """,
            tuple(oracle_ids + set_codes)
        )

        for row in cursor.fetchall():
            printings.setdefault((row['oracle_id'], row['set_code']), []).append(row)

    resolved = []
    missing_printings = []

    for (name, set_code, number), qty in grouped.items():

        oracle_id = ref_map[name]
        scryfall_id = None

        if set_code:

            matches = [
                printing for printing in printings.get((oracle_id, set_code), [])
                if number is None or printing['collector_number'] == number
            ]

            if not matches:
                missing_printings.append(card_label(name, set_code, number))
                continue

            # Without a collector number this is the lowest-numbered printing in the set
            scryfall_id = matches[0]['scryfall_id']

        resolved.append((oracle_id, scryfall_id, qty))

    if missing_printings:
        raise HTTPException(
            status_code=404,
            detail=f"Printings not found in database: {', '.join(missing_printings)}"
        )

    return resolved

def add_to_inventory(cursor, user_id: int, resolved):

    cursor.executemany(
        """
        INSERT INTO inventory (user_id, oracle_id, scryfall_id, quantity)
        VALUES (%s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE quantity = quantity + VALUES(quantity)
        """,
        [(user_id, oracle_id, scryfall_id, qty) for oracle_id, scryfall_id, qty in resolved]
    )

def take_from_inventory(cursor, user_id: int, cards: List[CardRequest], partial: bool = True):

    grouped = group_card_requests(cards)
    names = list({name for name, _, _ in grouped})

    if not names:
        return [], []

    placeholders = ', '.join(['%s'] * len(names))

    cursor.execute(
        f"""
        SELECT i.id, r.card_name, i.oracle_id, i.scryfall_id, i.quantity, p.set_code, p.collector_number
        FROM inventory i
        JOIN ref_cards r ON i.oracle_id = r.oracle_id
        LEFT JOIN ref_printings p ON i.scryfall_id = p.scryfall_id
        WHERE i.user_id = %s AND r.card_name IN ({placeholders})
        ORDER BY i.scryfall_id IS NOT NULL, i.id DESC
        FOR UPDATE
        """,
        tuple([user_id] + names)
    )
    rows = cursor.fetchall()
    remaining = {row['id']: row['quantity'] for row in rows}

    taken = {}
    short = []

    for (name, set_code, number), qty in sorted(grouped.items(), key=lambda item: item[0][1] is None):

        if qty <= 0:
            continue

        candidates = [
            row for row in rows
            if row['card_name'] == name
            and (set_code is None or row['set_code'] == set_code)
            and (number is None or row['collector_number'] == number)
        ]

        if sum(remaining[row['id']] for row in candidates) < qty:

            short.append(card_label(name, set_code, number))

            if not partial:
                continue

        for row in candidates:

            amount = min(qty, remaining[row['id']])
            if amount <= 0:
                continue

            remaining[row['id']] -= amount
            key = (row['oracle_id'], row['scryfall_id'])
            taken[key] = taken.get(key, 0) + amount
            qty -= amount

            if qty == 0:
                break

    changed = [row for row in rows if remaining[row['id']] != row['quantity']]

    to_delete = [(row['id'],) for row in changed if remaining[row['id']] == 0]
    to_update = [(remaining[row['id']], row['id']) for row in changed if remaining[row['id']] > 0]

    if to_delete:
        cursor.executemany("DELETE FROM inventory WHERE id = %s", to_delete)

    if to_update:
        cursor.executemany("UPDATE inventory SET quantity = %s WHERE id = %s", to_update)

    return [(oracle_id, scryfall_id, qty) for (oracle_id, scryfall_id), qty in taken.items()], short

# Fetch a user's entire inventory
@api_router.get("/get_inventory")
def get_inventory(user_id: int = Depends(JWT_get_user)):

    db = get_db()
    with db.cursor(dictionary=True) as cursor:
        try:

            cursor.execute(
                """
                SELECT 
                    r.oracle_id, r.card_name, r.type_line, r.mana_cost, 
                    r.rarity, r.text_box, r.power, r.toughness, 
                    r.w, r.u, r.b, r.r, r.g,
                    i.quantity, i.scryfall_id, p.set_code, p.set_name, p.collector_number
                FROM inventory i
                JOIN ref_cards r ON i.oracle_id = r.oracle_id
                LEFT JOIN ref_printings p ON i.scryfall_id = p.scryfall_id
                WHERE i.user_id = %s
                ORDER BY i.scryfall_id IS NOT NULL, p.released_at DESC
                """,
                (user_id,)
            )

            items = {}
            for row in cursor.fetchall():

                printing = {
                    key: row.pop(key)
                    for key in ('scryfall_id', 'set_code', 'set_name', 'collector_number')
                }
                printing['quantity'] = row['quantity']

                item = items.setdefault(row['oracle_id'], {**row, 'quantity': 0, 'printings': []})
                item['quantity'] += printing['quantity']
                item['printings'].append(printing)

            return {"status": "success", "inventory": list(items.values())}
        
        except Exception as e:
            print(f"Inventory fetch failed: {e}")
            raise HTTPException(status_code=500, detail="Database query failed.")
        
        finally:
            db.close()

# Add individual cards
@api_router.post("/add_card")
def add_card(request: CardRequest, user_id: int = Depends(JWT_get_user)):

    if request.quantity < 1:
        raise HTTPException(status_code=400, detail="Quantity must be at least 1.")

    grouped = group_card_requests([request])
    label = card_label(*next(iter(grouped)))

    db = get_db()
    with db.cursor(dictionary=True) as cursor:
        try:

            resolved = resolve_card_requests(cursor, grouped)
            add_to_inventory(cursor, user_id, resolved)

            db.commit()

            print_notify(f"User {user_id} added {request.quantity}x '{label}' to inventory.")

            return {
                "status": "success",
                "message": f"Added {request.quantity}x '{label}' to inventory for user {user_id}."
            }

        except HTTPException:
            db.rollback()
            raise

        except Exception as e:

            db.rollback()

            print(f"Add card failed: {e}")

            raise HTTPException(status_code=500, detail="Database update failed.")

        finally:
            db.close()

# Remove individual cards
@api_router.post("/remove_card")
def remove_card(request: CardRequest, user_id: int = Depends(JWT_get_user)):

    label = card_label(*next(iter(group_card_requests([request]))))

    db = get_db()
    with db.cursor(dictionary=True) as cursor:
        try:

            taken, _ = take_from_inventory(cursor, user_id, [request])
            removed = sum(qty for _, _, qty in taken)

            if removed == 0:
                raise HTTPException(status_code=404, detail="Card not found in your inventory.")

            db.commit()

            print_notify(f"User {user_id} removed {removed}x '{label}' from inventory.")

            return {"status": "success", "message": f"Removed {removed}x '{label}' from inventory."}

        except HTTPException:
            db.rollback()
            raise

        except Exception as e:

            db.rollback()

            print(f"Remove card failed: {e}")

            raise HTTPException(status_code=500, detail="Database update failed.")

        finally:
            db.close()

# Add bulk cards
@api_router.post("/add_bulk")
def add_bulk(request: BulkCardRequest, user_id: int = Depends(JWT_get_user)):

    grouped = group_card_requests(request.cards)

    if not grouped:
        return {"status": "success", "message": "No cards provided."}

    db = get_db()
    with db.cursor(dictionary=True) as cursor:
        try:

            resolved = resolve_card_requests(cursor, grouped)
            add_to_inventory(cursor, user_id, resolved)

            db.commit()

            total_cards_added = sum(qty for _, _, qty in resolved)

            print_notify(f"User {user_id} added {total_cards_added} cards in bulk.")

            return {"status": "success", "message": f"Added {total_cards_added} cards."}

        except HTTPException:
            db.rollback()
            raise

        except Exception as e:

            db.rollback()

            print(f"Bulk add failed: {e}")

            raise HTTPException(status_code=500, detail="Database update failed.")

        finally:
            db.close()

# Remove bulk cards
@api_router.post("/remove_bulk")
def remove_bulk(request: BulkCardRequest, user_id: int = Depends(JWT_get_user)):

    if not request.cards:
        return {"status": "success", "message": "No cards provided."}

    db = get_db()
    with db.cursor(dictionary=True) as cursor:
        try:

            taken, _ = take_from_inventory(cursor, user_id, request.cards)

            db.commit()

            removed_count = sum(qty for _, _, qty in taken)

            print_notify(f"User {user_id} removed {removed_count} cards in bulk.")

            return {"status": "success", "message": f"Removed {removed_count} cards."}
        except Exception as e:

            db.rollback()

            print(f"Bulk remove error: {e}")

            raise HTTPException(status_code=500, detail="Database update failed.")

        finally:
            db.close()

# --- Trade Routes ---

class MoveCardRequest(CardRequest):
    to_username: str

class MoveBulkCardRequest(BaseModel):
    to_username: str
    cards: List[CardRequest]

class TradePreferenceRequest(BaseModel):
    oracle_id: str = None   # Specific card
    tag: str = None         # Title for preference
    status: str             # 'for_trade', 'looking_for', 'not_for_trade'
    notes: str = ""

# Move a card between users
@api_router.post("/move_card")
def move_card(request: MoveCardRequest, user_id: int = Depends(JWT_get_user)):

    to_user = username_get_user(request.to_username)
    if not to_user:
        raise HTTPException(status_code=400, detail="Recipient not found.")

    if check_is_dummy(id=user_id) or to_user.get('is_dummy'):
        raise HTTPException(status_code=403, detail="Dummy users cannot move cards.")

    label = card_label(*next(iter(group_card_requests([request]))))

    db = get_db()
    with db.cursor(dictionary=True) as cursor:
        try:

            taken, short = take_from_inventory(cursor, user_id, [request], partial=False)

            if short:
                raise HTTPException(status_code=400, detail="Not enough cards.")

            add_to_inventory(cursor, to_user['id'], taken)

            db.commit()

            print_notify(f"Moved {request.quantity}x '{label}' from {user_id} to {request.to_username}.")

            return {"status": "success", "message": f"Moved {request.quantity}x '{label}' to {request.to_username}."}

        except HTTPException:
            db.rollback()
            raise

        except Exception as e:

            db.rollback()

            print(f"Trade failed: {e}")

            raise HTTPException(status_code=500, detail="Database update failed.")

        finally:
            db.close()

# Move bulk cards between users
@api_router.post("/move_bulk")
def move_bulk(request: MoveBulkCardRequest, user_id: int = Depends(JWT_get_user)):

    to_user = username_get_user(request.to_username)
    if not to_user:
        raise HTTPException(status_code=400, detail="Recipient not found.")

    if check_is_dummy(id=user_id) or to_user.get('is_dummy'):
        raise HTTPException(status_code=403, detail="Dummy users cannot move cards.")

    if not request.cards:
        return {"status": "success", "message": "No cards provided."}

    db = get_db()
    with db.cursor(dictionary=True) as cursor:
        try:

            taken, _ = take_from_inventory(cursor, user_id, request.cards, partial=False)

            if not taken:
                return {"status": "success", "message": "No cards moved (insufficient quantities)."}

            add_to_inventory(cursor, to_user['id'], taken)

            db.commit()

            moved_count = sum(qty for _, _, qty in taken)

            print_notify(f"Moved {moved_count} cards in bulk from {user_id} to {request.to_username}.")

            return {"status": "success", "message": f"Moved {moved_count} cards."}

        except Exception as e:

            db.rollback()

            print(f"Failed bulk move: {e}")

            raise HTTPException(status_code=500, detail="Database update failed.")

        finally:
            db.close()

# Fetches all of a user's trade preferences
@api_router.get("/get_preferences")
def get_preferences(user_id: int = Depends(JWT_get_user)):

    db = get_db()
    with db.cursor(dictionary=True) as cursor:
        try:

            cursor.execute(
                """
                SELECT oracle_id, tag, trade_status as status, notes 
                FROM trade_preferences 
                WHERE user_id = %s
                """, 
                (user_id,)
            )
            preferences = cursor.fetchall()

            return {"status": "success", "preferences": preferences}
        
        except Exception as e:

            print(f"Fetch preferences failed: {e}")

            raise HTTPException(status_code=500, detail="Failed to fetch preferences.")
        
        finally:
            db.close()

# Sets a user's trade preference
@api_router.post("/set_preference")
def set_preference(request: TradePreferenceRequest, user_id: int = Depends(JWT_get_user)):

    db = get_db()
    with db.cursor() as cursor:
        try:

            cursor.execute(
                """
                INSERT INTO trade_preferences (user_id, oracle_id, tag, trade_status, notes)
                VALUES (%s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE oracle_id = VALUES(oracle_id), tag = VALUES(tag), trade_status = VALUES(trade_status), notes = VALUES(notes)
                """, 
                (user_id, request.oracle_id, request.tag, request.status, request.notes)
            )

            db.commit()

            return {"status": "success", "message": "Trade preference updated."}
        
        except Exception as e:

            db.rollback()

            print(f"Preference update failed: {e}")

            raise HTTPException(status_code=500, detail="Database update failed.")
        
        finally:
            db.close()

# Removes a user's trade preference
@api_router.post("/remove_preference")
def remove_preference(request: TradePreferenceRequest, user_id: int = Depends(JWT_get_user)):

    db = get_db()
    with db.cursor() as cursor:
        try:

            cursor.execute(
                """
                DELETE FROM trade_preferences 
                WHERE user_id = %s AND (oracle_id <=> %s) AND (tag <=> %s)
                """, 
                (user_id, request.oracle_id, request.tag)
            )
            
            db.commit()
            
            return {"status": "success", "message": "Trade preference removed."}
        
        except Exception as e:

            db.rollback()

            print(f"Remove preference failed: {e}")

            raise HTTPException(status_code=500, detail="Database update failed.")
        
        finally:
            db.close()

# --- Card Search Route ---

class CardSearchRequest(BaseModel):
    card_name: Optional[str] = None
    text_box: Optional[str] = None
    type_line: Optional[str] = None
    w: Optional[bool] = None
    u: Optional[bool] = None
    b: Optional[bool] = None
    r: Optional[bool] = None
    g: Optional[bool] = None
    commander_identity: Optional[List[str]] = None
    mana_cost: Optional[int] = None
    mana_cost_operator: Optional[str] = None
    power: Optional[str] = None
    power_operator: Optional[str] = None
    toughness: Optional[str] = None
    toughness_operator: Optional[str] = None
    rarity: Optional[str] = None
    set_code: Optional[str] = None  # Cards with any printing in this set, e.g. "c21"
    owned: Optional[bool] = False
    quantity: Optional[int] = None
    quantity_operator: Optional[str] = None

# Search's the db with given params
@api_router.post("/search_cards")
def search_cards(request: CardSearchRequest, user_id: int = Depends(JWT_get_user)):

    db = get_db()
    with db.cursor(dictionary=True) as cursor:
        try:
            
            query = """
                SELECT 
                    r.oracle_id, r.card_name, r.type_line, r.mana_cost, 
                    r.rarity, r.text_box, r.power, r.toughness, 
                    r.w, r.u, r.b, r.r, r.g, 
                    COALESCE(i.quantity, 0) as quantity 
                FROM ref_cards r
                LEFT JOIN (
                    SELECT oracle_id, CAST(SUM(quantity) AS SIGNED) AS quantity
                    FROM inventory
                    WHERE user_id = %s
                    GROUP BY oracle_id
                ) i ON r.oracle_id = i.oracle_id
                WHERE 1=1
                """
            
            params = [user_id]

            # Check if owned
            if request.owned:
                query += " AND i.quantity > 0"

            # Fuzzy search params

            if request.card_name:

                tokens = request.card_name.split()

                for token in tokens:
                    query += " AND r.card_name LIKE %s"
                    params.append(f"%{token}%")
            
            if request.type_line:

                tokens = request.type_line.split()

                for token in tokens:
                    query += " AND r.type_line LIKE %s"
                    params.append(f"%{token}%")

            if request.text_box:

                tokens = request.text_box.split()

                for token in tokens:
                    query += " AND r.text_box LIKE %s"
                    params.append(f"%{token}%")

            # Exact search params

            valid_ops = ['>', '>=', '<', '<=', '=']

            if request.quantity is not None and request.quantity_operator in valid_ops:
                query += f" AND COALESCE(i.quantity, 0) {request.quantity_operator} %s"
                params.append(request.quantity)

            if request.mana_cost is not None and request.mana_cost_operator in valid_ops:
                query += f" AND r.mana_cost {request.mana_cost_operator} %s"
                params.append(request.mana_cost)

            if request.power is not None and request.power_operator in valid_ops:
                query += f" AND CAST(r.power AS SIGNED) {request.power_operator} %s"
                params.append(request.power)

            if request.toughness is not None and request.toughness_operator in valid_ops:
                query += f" AND CAST(r.toughness AS SIGNED) {request.toughness_operator} %s"
                params.append(request.toughness)

            if request.rarity:
                query += " AND r.rarity = %s"
                params.append(request.rarity)

            if request.set_code:
                query += " AND EXISTS (SELECT 1 FROM ref_printings p WHERE p.oracle_id = r.oracle_id AND p.set_code = %s)"
                params.append(request.set_code.strip().lower())
            
            # Color identity

            if request.w is not None:
                query += " AND r.w = %s"
                params.append(request.w)

            if request.u is not None:
                query += " AND r.u = %s"
                params.append(request.u)

            if request.b is not None:
                query += " AND r.b = %s"
                params.append(request.b)

            if request.r is not None:
                query += " AND r.r = %s"
                params.append(request.r)

            if request.g is not None:
                query += " AND r.g = %s"
                params.append(request.g)

            if request.commander_identity is not None:

                allowed_colors = set([c.upper() for c in request.commander_identity])

                for color in ['W', 'U', 'B', 'R', 'G']:
                    if color not in allowed_colors:
                        query += f" AND r.{color.lower()} = 0"

            cursor.execute(query, tuple(params))
            results = cursor.fetchall()

            return {"status": "success", "cards": results}

        except Exception as e:

            print(f"Search failed: {e}")

            raise HTTPException(status_code=500, detail=f"Database query failed.")
        
        finally:
            db.close()

# Lists every printing of a card with how many of each the user owns
@api_router.get("/get_printings")
def get_printings(oracle_id: str, user_id: int = Depends(JWT_get_user)):

    db = get_db()
    with db.cursor(dictionary=True) as cursor:
        try:

            cursor.execute(
                """
                SELECT
                    p.scryfall_id, p.set_code, p.set_name, p.collector_number, p.rarity,
                    p.released_at, p.lang, p.image_uri, p.scryfall_uri,
                    COALESCE(i.quantity, 0) AS quantity
                FROM ref_printings p
                LEFT JOIN inventory i ON i.scryfall_id = p.scryfall_id AND i.user_id = %s
                WHERE p.oracle_id = %s
                ORDER BY p.released_at DESC, p.set_code, CAST(p.collector_number AS UNSIGNED), p.collector_number
                """,
                (user_id, oracle_id)
            )
            printings = cursor.fetchall()

            cursor.execute(
                """
                SELECT quantity
                FROM inventory
                WHERE user_id = %s AND oracle_id = %s AND scryfall_id IS NULL
                """,
                (user_id, oracle_id)
            )
            unspecified = cursor.fetchone()

            return {
                "status": "success",
                "printings": printings,
                "unspecified_quantity": unspecified['quantity'] if unspecified else 0
            }

        except Exception as e:

            print(f"Printings fetch failed: {e}")

            raise HTTPException(status_code=500, detail="Database query failed.")

        finally:
            db.close()

# --- Card Ranking Routes ---

class RankingChoiceRequest(BaseModel):
    winner_oracle_id: str
    loser_oracle_id: str

# Gets a list of cards for a user to rank
@api_router.get("/ranking_session")
def get_ranking_session(user_id: int = Depends(JWT_get_user)):

    db = get_db()
    with db.cursor(dictionary=True) as cursor:
        try:

            state = build_ranking_state(cursor, user_id)

            db.commit()

            return {
                "status": "success",
                **state
            }

        except HTTPException:
            db.rollback()
            raise

        except Exception as error:
            db.rollback()

            print(
                f"Ranking session failed: {error}"
            )

            raise HTTPException(
                status_code=500,
                detail="Failed to load ranking session."
            )

        finally:
            db.close()

# User sends in a ranking
@api_router.post("/compare_ranking")
def compare_ranked_cards(request: RankingChoiceRequest, user_id: int = Depends(JWT_get_user)):
    if (request.winner_oracle_id == request.loser_oracle_id):
        raise HTTPException(
            status_code=400,
            detail="The cards must be different."
        )

    db = get_db()

    with db.cursor(dictionary=True) as cursor:
        try:

            ensure_ranking_rows(cursor, user_id)

            cursor.execute(
                """
                SELECT
                    cr.oracle_id,
                    cr.rating,
                    cr.comparisons,
                    cr.wins,
                    cr.losses
                FROM card_rankings cr
                WHERE cr.user_id = %s AND cr.oracle_id IN (%s, %s)
                  AND EXISTS (
                      SELECT 1 FROM inventory i
                      WHERE i.user_id = cr.user_id AND i.oracle_id = cr.oracle_id AND i.quantity > 0
                  )
                FOR UPDATE
                """,
                (
                    user_id,
                    request.winner_oracle_id,
                    request.loser_oracle_id
                )
            )

            ranking_rows = cursor.fetchall()

            if len(ranking_rows) != 2:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Both cards must currently be in your inventory."
                    )
                )

            ranking_map = {
                row["oracle_id"]: row
                for row in ranking_rows
            }

            winner = ranking_map[
                request.winner_oracle_id
            ]

            loser = ranking_map[
                request.loser_oracle_id
            ]

            winner_rating = float(
                winner["rating"]
            )

            loser_rating = float(
                loser["rating"]
            )

            winner_expected_score = (1 / (1 + 10 ** ((loser_rating - winner_rating) / 400)))

            minimum_comparisons = min(winner["comparisons"], loser["comparisons"])

            if minimum_comparisons < 3:
                k_factor = 64
            elif minimum_comparisons < 10:
                k_factor = 40
            else:
                k_factor = 24

            rating_change = (k_factor * (1 - winner_expected_score))

            new_winner_rating = round(winner_rating + rating_change, 4)

            new_loser_rating = round(loser_rating - rating_change, 4)

            cursor.execute(
                """
                UPDATE card_rankings
                SET rating = %s, comparisons = comparisons + 1, wins = wins + 1
                WHERE user_id = %s AND oracle_id = %s
                """,
                (
                    new_winner_rating,
                    user_id,
                    request.winner_oracle_id
                )
            )

            cursor.execute(
                """
                UPDATE card_rankings
                SET rating = %s, comparisons = comparisons + 1, losses = losses + 1
                WHERE user_id = %s AND oracle_id = %s
                """,
                (
                    new_loser_rating,
                    user_id,
                    request.loser_oracle_id
                )
            )

            card_a, card_b = normalize_pair(
                request.winner_oracle_id,
                request.loser_oracle_id
            )

            cursor.execute(
                """
                INSERT INTO card_rank_comparisons (user_id, card_a_oracle_id, card_b_oracle_id, preferred_oracle_id)
                VALUES (%s, %s, %s, %s)
                """,
                (
                    user_id,
                    card_a,
                    card_b,
                    request.winner_oracle_id
                )
            )

            db.commit()

            state = build_ranking_state(cursor, user_id)

            updated_cards = [
                card for card in state["ranking"]
                if card["oracle_id"] in {
                    request.winner_oracle_id,
                    request.loser_oracle_id
                }
            ]

            return {
                "status": "success",
                "updated": updated_cards,
                "next": {
                    "phase": state["phase"],
                    "complete": state["complete"],
                    "total_cards": state["total_cards"],
                    "seen_cards": state["seen_cards"],
                    "total_comparisons": (
                        state["total_comparisons"]
                    ),
                    "cards": state["cards"]
                }
            }

        except HTTPException:
            db.rollback()
            raise

        except Exception as error:
            db.rollback()

            print(
                f"Ranking comparison failed: {error}"
            )

            raise HTTPException(
                status_code=500,
                detail="Failed to save ranking choice."
            )

        finally:
            db.close()

@api_router.post("/reset_rankings")
def reset_card_rankings(user_id: int = Depends(JWT_get_user)):

    db = get_db()
    with db.cursor() as cursor:
        try:

            cursor.execute(
                """
                DELETE FROM card_rank_comparisons
                WHERE user_id = %s
                """,
                (user_id,)
            )

            cursor.execute(
                """
                DELETE FROM card_rankings
                WHERE user_id = %s
                """,
                (user_id,)
            )

            db.commit()

            return {
                "status": "success",
                "message": "Card rankings reset."
            }

        except Exception as error:
            db.rollback()

            print(
                f"Ranking reset failed: {error}"
            )

            raise HTTPException(
                status_code=500,
                detail="Failed to reset rankings."
            )

        finally:
            db.close()

# Attach protected routes
app.include_router(api_router)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
