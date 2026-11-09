"""
==============================================================================
MODULE: app/routes/public.py
DESCRIPTION: Public-facing routes. The landing page is a single-page scroll
experience — all sections (hero, features, workflow, about, contact) live in
landing.html. Legacy /about and /contact URLs redirect to the corresponding
anchors for backward compatibility.
==============================================================================
"""

from flask import Blueprint, render_template, session, redirect, url_for

bp = Blueprint('public', __name__)


@bp.route('/')
def index():
    """
    Root route — dashboard for logged-in users, landing page for guests.
    """
    if 'user_id' in session:
        return render_template('dashboard/index.html')
    return render_template('public/landing.html')


@bp.route('/about')
def about():
    """Legacy URL — redirects to the About section of the landing page."""
    return redirect(url_for('public.index') + '#about')


@bp.route('/contact')
def contact():
    """Legacy URL — redirects to the Contact card within the landing page."""
    return redirect(url_for('public.index') + '#contact')