import sqlite3

# Create new database file
conn = sqlite3.connect('users.db')
cursor = conn.cursor()

# Create users table
cursor.execute('''
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL
)
''')

# Optional: insert a test user
cursor.execute('''
INSERT INTO users (username, password) VALUES (?, ?)
''', ('admin', 'admin123'))

conn.commit()
conn.close()

print("✅ New 'users.db' created with one test user: admin/admin123")
