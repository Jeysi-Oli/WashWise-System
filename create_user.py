"""
TEMPORARY SCRIPT: Create or Update Owner Account
Run this script to ensure an Owner account exists with a known password.
"""
from app.db import get_db_cursor
from werkzeug.security import generate_password_hash

# ⚠️ PALITAN ITO NG GUSTO MONG CREDENTIALS
OWNER_USERNAME = "admin"
OWNER_EMAIL = "admin@washwise.ph"
OWNER_PASSWORD = "Admin@WashWise2026"  # Dapat may 8+ characters
FIRST_NAME = "System"
LAST_NAME = "Owner"

def create_or_update_owner():
    print("Generating secure password hash...")
    hashed_pw = generate_password_hash(OWNER_PASSWORD)

    with get_db_cursor(commit=True) as cursor:
        # Check if owner exists by username or email
        cursor.execute(
            "SELECT user_id FROM users WHERE username = %s OR email = %s", 
            (OWNER_USERNAME, OWNER_EMAIL)
        )
        existing = cursor.fetchone()

        if existing:
            print(f"User '{OWNER_USERNAME}' already exists. Updating to Owner and resetting password...")
            cursor.execute("""
                UPDATE users 
                SET role = 'Owner', password = %s, is_active = TRUE 
                WHERE user_id = %s
            """, (hashed_pw, existing['user_id']))
        else:
            print(f"Creating new Owner account '{OWNER_USERNAME}'...")
            cursor.execute("""
                INSERT INTO users 
                (first_name, last_name, email, username, password, role, auth_provider, email_verified, is_active) 
                VALUES (%s, %s, %s, %s, %s, 'Owner', 'local', TRUE, TRUE)
            """, (FIRST_NAME, LAST_NAME, OWNER_EMAIL, OWNER_USERNAME, hashed_pw))

    print("✅ Success! You can now log in with:")
    print(f"   Username: {OWNER_USERNAME}")
    print(f"   Password: {OWNER_PASSWORD}")

if __name__ == '__main__':
    try:
        create_or_update_owner()
    except Exception as e:
        print(f"❌ Error: {e}")