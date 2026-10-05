import os
from database.db_handler import DBHandler
from sqlalchemy import text

def main():
    db = DBHandler(os.environ.get('DATABASE_URL', 'sqlite:///database/tradingbot.db'))
    session = db.get_session()
    result = session.execute(text("SELECT id, pair, entry_time FROM trades WHERE is_paper=1 ORDER BY entry_time DESC LIMIT 5")).fetchall()
    print("Trades found:", result)

if __name__ == '__main__':
    main()
