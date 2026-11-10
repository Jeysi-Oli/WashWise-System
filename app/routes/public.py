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