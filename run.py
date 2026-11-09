"""
==============================================================================
MODULE: run.py
DESCRIPTION: Main executable entry point. Instantiates the Flask app via
the application factory pattern and starts the development server.
==============================================================================
"""

import os
from app import create_app

# Instantiate the Flask app using the factory
app = create_app()

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    print("\n" + "=" * 56)
    print("  WashWise Laundry Management System is starting up...")
    print("  Client: Ma-PaLABA Laundry Shop")
    print(f"  URL   : http://127.0.0.1:{port}")
    print("=" * 56 + "\n")

    # debug=True enables auto-reload during development.
    # Set to False when deploying to production.
    app.run(host='127.0.0.1', port=port, debug=True)