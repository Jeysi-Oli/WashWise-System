"""
==============================================================================
MODULE: app.py (Primary Application Runner)
DESCRIPTION: Main executable entry point for the WashWise system.
Runs the development server on http://127.0.0.1:5000 with live debug reloading.
==============================================================================
"""

import os
from app import app

if __name__ == '__main__':
    # Default development port is 5000
    port = int(os.environ.get('PORT', 5000))
    print(f"\n========================================================")
    print(f"  WashWise Laundry Management System is starting up...")
    print(f"  Client: Ma-PaLABA Laundry Shop")
    print(f"  URL   : http://127.0.0.1:{port}")
    print(f"========================================================\n")
    
    app.run(host='127.0.0.1', port=port, debug=True)