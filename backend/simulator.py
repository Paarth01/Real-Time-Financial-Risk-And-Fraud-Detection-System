import http.client
import urllib.request
import urllib.error
import json
import random
import time

BASE_URL = "http://localhost:8000/api/v1"

# The velocity rule flags a transaction when the user already has 3 or more
# transactions in the last 60 s. With gaps of at least 22 s, the third most
# recent earlier transaction is always at least 66 s old, so within one run
# ordinary traffic never trips it; an occasional burst trips it on purpose.
# Every run posts as the same user, so restarting less than a minute after the
# last transaction (or burst) can still flag up to the first three. This also
# assumes each request finishes within REQUEST_TIMEOUT_S: a request the
# simulator gives up on can still be saved later, right next to the following one.
NORMAL_GAP_S = (22.0, 30.0)
BURST_CHANCE = 0.05
BURST_SIZE = 4  # the 4th transaction has 3 earlier ones within 60 s
VELOCITY_WINDOW_S = 60
REQUEST_TIMEOUT_S = 60
# Network failures that should skip a transaction rather than end the run:
# URLError, timeouts and resets are OSErrors; a response cut off mid-way raises
# an HTTPException such as IncompleteRead.
NETWORK_ERRORS = (OSError, http.client.HTTPException)

def authenticate_simulator():
    """Registers if necessary, and logs in to get a token."""
    username = "simulator_bot"
    password = "SecurePassword123!"
    
    # Try to register
    try:
        req = urllib.request.Request(
            f"{BASE_URL}/auth/register",
            data=json.dumps({"username": username, "email": "sim@bot.com", "password": password}).encode("utf-8"),
            headers={"Content-Type": "application/json"}
        )
        urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S)
        print("Simulator registered.")
    except urllib.error.HTTPError as e:
        # 400 likely means user already exists
        if e.code != 400:
            print(f"Registration err: {e.code}")

    # Login
    req = urllib.request.Request(
        f"{BASE_URL}/auth/login",
        data=json.dumps({"username": username, "password": password}).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as response:
        data = json.loads(response.read().decode())
        return data["access_token"]

def send_transaction(token, amount, tx_type, location):
    """Post one transaction and return the token to use next.

    Tokens expire after ACCESS_TOKEN_EXPIRE_MINUTES (30 by default). On a 401
    the simulator logs in again and resends the transaction once. Other errors,
    including a failed login or an unreachable API, are logged and the
    transaction is skipped, so a brief outage doesn't end the run.
    """
    tx_payload = {
        "amount": amount,
        "transaction_type": tx_type,
        "location": location
    }

    for attempt in range(2):
        req = urllib.request.Request(
            f"{BASE_URL}/transactions/",
            data=json.dumps(tx_payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}"
            }
        )
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as res:
                res_data = json.loads(res.read().decode())
                print(f"Inserted TX: ${res_data['amount']} ({res_data['status']}) at {res_data['location']}")
        except urllib.error.HTTPError as e:
            if e.code == 401 and attempt == 0:
                print("Token expired, logging in again.")
                try:
                    token = authenticate_simulator()
                    continue
                except NETWORK_ERRORS as login_err:
                    print("Re-login failed, will retry on the next transaction:", login_err)
            print("Failed to insert transaction:", e.read().decode())
        except NETWORK_ERRORS as e:
            print("Could not reach the API:", e)
        return token
    return token

def start_simulation(token):
    print("Starting transaction simulation...")
    locations = ["New York, US", "London, UK", "Tokyo, JP", "Berlin, DE", "Online", "San Francisco, US", "Unknown", "Moscow, RU"]

    while True:
        if random.random() < BURST_CHANCE:
            print(f"Sending a burst of {BURST_SIZE} transactions to trigger the velocity rule...")
            for _ in range(BURST_SIZE):
                token = send_transaction(token, round(random.uniform(5, 400), 2), "debit", random.choice(locations))
                time.sleep(random.uniform(1.0, 2.0))
            # Let the burst leave the velocity window before normal traffic resumes.
            time.sleep(VELOCITY_WINDOW_S + 5)
            continue

        # Determine if suspicious (10% chance)
        is_suspicious = random.random() < 0.10

        amount = round(random.uniform(5000, 15000), 2) if is_suspicious else round(random.uniform(5, 400), 2)
        tx_type = "debit" if random.random() < 0.8 else "credit"
        location = random.choice(locations)
        if is_suspicious and random.random() < 0.5:
            location = "Anonymous Proxy"

        token = send_transaction(token, amount, tx_type, location)
        time.sleep(random.uniform(*NORMAL_GAP_S))

if __name__ == "__main__":
    time.sleep(2)  # Give server time in case it just restarted
    try:
        token = authenticate_simulator()
        start_simulation(token)
    except Exception as e:
        print("Simulation failed:", e)
