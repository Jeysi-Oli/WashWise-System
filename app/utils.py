"""
==============================================================================
MODULE: app/utils.py
DESCRIPTION: Shared middleware and helper functions (decorators).
==============================================================================
"""

from functools import wraps
from flask import session, flash, redirect, url_for


def login_required(f):
    """Blocks access to unauthenticated users. Redirects to login page."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash("Unauthorized access. Please log in first.", "error")
            return redirect(url_for('auth.login'))
        return f(*args, **kwargs)
    return decorated_function


def role_required(*allowed_roles):
    """
    Restricts a route to specific roles (e.g., Owner-only routes).
    Usage: @role_required('Owner')
    """
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if 'user_id' not in session:
                flash("Unauthorized access. Please log in first.", "error")
                return redirect(url_for('auth.login'))
            if session.get('role') not in allowed_roles:
                flash("You do not have permission to access this page.", "error")
                return redirect(url_for('public.index'))
            return f(*args, **kwargs)
        return decorated_function
    return decorator