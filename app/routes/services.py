"""
==============================================================================
MODULE: app/routes/services.py
DESCRIPTION: Laundry service catalog view.
==============================================================================
"""

from flask import Blueprint, render_template
from app.db import get_db_cursor
from app.utils import login_required

bp = Blueprint('services', __name__)


@bp.route('/services')
@login_required
def services():
    """Displays all active laundry services and their pricing."""
    with get_db_cursor() as cursor:
        cursor.execute("""
            SELECT * FROM services
            WHERE is_active = TRUE
            ORDER BY service_name
        """)
        laundry_services = cursor.fetchall()

    return render_template(
        'dashboard/services.html',
        services_data=laundry_services
    )