"""
==============================================================================
MODULE: app/routes/public.py
DESCRIPTION: Public routes. Always renders the Landing Page at '/' so both
             guests and signed-in users can view the homepage anytime.
==============================================================================
"""

from flask import Blueprint, render_template, redirect, url_for

bp = Blueprint('public', __name__)


@bp.route('/')
def index():
    """Renders the public landing page for both guests and signed-in users."""
    return render_template('public/landing.html')


@bp.route('/about')
def about():
    """Redirects to the About section of the landing page."""
    return redirect(url_for('public.index') + '#about')


@bp.route('/contact')
def contact():
    """Redirects to the Contact section of the landing page."""
    return redirect(url_for('public.index') + '#contact')