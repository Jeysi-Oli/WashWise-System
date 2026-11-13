"""
MODULE: run.py
DESCRIPTION: Main executable entry point. Instantiates the Flask app via
the application factory pattern and starts the development server.
"""

import os
from app import create_app

app = create_app()

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    print("\n" + "=" * 56)
    print("  WashWise Laundry Management System is starting up...")
    print("  Name: BM's Laundry Shop")
    print(f"  URL: http://127.0.0.1:{port}")
    print("=" * 56 + "\n")

    app.run(host='127.0.0.1', port=port, debug=True)