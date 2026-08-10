import os

import pyodbc

# ---------------------------------------------------------------------------
# DB CONFIG - set these as environment variables before running, e.g.:
#   set DB_SERVER=your_server_name
#   set DB_DATABASE=RUNO
#   set DB_USERNAME=your_user
#   set DB_PASSWORD=your_password
#
# If your server uses Windows Authentication instead of SQL login, set
# DB_TRUSTED_CONNECTION=yes and you can leave DB_USERNAME/DB_PASSWORD blank.
#
# Note: the waterfall/unlock queries hit the `mis` database, while the
# disposition query hits `RUNO`. Both are queried over the same connection -
# only the database name in the query differs - so one login is enough as
# long as that SQL login has access to both databases.
# ---------------------------------------------------------------------------
DB_SERVER = os.environ.get("DB_SERVER", "localhost")
DB_DATABASE = os.environ.get("DB_DATABASE", "RUNO")
DB_USERNAME = os.environ.get("DB_USERNAME", "")
DB_PASSWORD = os.environ.get("DB_PASSWORD", "")
DB_TRUSTED_CONNECTION = os.environ.get("DB_TRUSTED_CONNECTION", "no")
DB_DRIVER = os.environ.get("DB_DRIVER", "{ODBC Driver 17 for SQL Server}")


def get_connection():
    if DB_TRUSTED_CONNECTION.lower() == "yes":
        conn_str = (
            f"DRIVER={DB_DRIVER};"
            f"SERVER={DB_SERVER};"
            f"DATABASE={DB_DATABASE};"
            "Trusted_Connection=yes;"
        )
    else:
        conn_str = (
            f"DRIVER={DB_DRIVER};"
            f"SERVER={DB_SERVER};"
            f"DATABASE={DB_DATABASE};"
            f"UID={DB_USERNAME};"
            f"PWD={DB_PASSWORD};"
        )

    return pyodbc.connect(conn_str)

def run_query_get_rows(sql, params=None):
    """
    Runs a (possibly multi-statement) batch of SQL and returns the FIRST
    result set that actually contains rows (columns + data). Needed because
    scripts that use temp tables / SELECT INTO produce several statements
    that return no result set before the final SELECT does.

    This is the ONLY place that talks to SQL Server. It is now called
    exclusively from reports.py, and only during a scheduled or manual
    refresh - never on a normal page view.
    """
    conn = get_connection()
    try:
        cursor = conn.cursor()
        if params:
            cursor.execute(sql, params)
        else:
            cursor.execute(sql)

        while cursor.description is None:
            if not cursor.nextset():
                return [], []

        columns = [col[0] for col in cursor.description]
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
        return columns, rows
    finally:
        conn.close()
