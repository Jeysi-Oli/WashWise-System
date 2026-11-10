"""
==============================================================================
MODULE: app/routes/services.py
DESCRIPTION: Laundry service catalog view and Owner-only management (CRUD).
==============================================================================
"""

import os
import uuid
from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app
from werkzeug.utils import secure_filename
from app.db import get_db_cursor
from app.utils import login_required, role_required

bp = Blueprint('services', __name__)

# Helper function to save uploaded image
def save_image(file):
    if not file or file.filename == '':
        return None
    
    # Make sure the file has a valid extension
    ext = os.path.splitext(secure_filename(file.filename))[1].lower()
    if ext not in ['.jpg', '.jpeg', '.png', '.webp']:
        return None # Invalid format
        
    filename = f"{uuid.uuid4().hex}{ext}"
    
    # Save the file to the static/images/services directory
    upload_folder = os.path.join(current_app.root_path, 'static', 'images', 'services')
    os.makedirs(upload_folder, exist_ok=True)
    file.save(os.path.join(upload_folder, filename))
    
    return filename

@bp.route('/services')
@login_required
def services():
    with get_db_cursor() as cursor:
        cursor.execute("SELECT * FROM services WHERE is_active = TRUE ORDER BY service_name")
        laundry_services = cursor.fetchall()
    return render_template('dashboard/services.html', services_data=laundry_services)

@bp.route('/services/add', methods=['POST'])
@login_required
@role_required('Owner')
def add_service():
    service_name = request.form['service_name'].strip()
    service_type = request.form['service_type']
    unit_label = request.form['unit_label'].strip()
    description = request.form.get('description', '').strip() or None
    image_file = request.files.get('service_image')
    
    image_path = save_image(image_file) # Save the image
    
    try:
        price = float(request.form['price'])
        if price < 0: raise ValueError
    except ValueError:
        flash("Invalid price format.", "error")
        return redirect(url_for('services.services'))

    with get_db_cursor(commit=True) as cursor:
        cursor.execute("""
            INSERT INTO services (service_name, service_type, price, unit_label, description, image_path, is_active)
            VALUES (%s, %s, %s, %s, %s, %s, TRUE)
        """, (service_name, service_type, price, unit_label, description, image_path))

    flash(f"Service '{service_name}' added successfully.", "success")
    return redirect(url_for('services.services'))

@bp.route('/services/edit/<int:service_id>', methods=['POST'])
@login_required
@role_required('Owner')
def edit_service(service_id):
    unit_label = request.form['unit_label'].strip()
    description = request.form.get('description', '').strip() or None
    image_file = request.files.get('service_image')
    
    try:
        price = float(request.form['price'])
        if price < 0: raise ValueError
    except ValueError:
        flash("Invalid price format.", "error")
        return redirect(url_for('services.services'))

    with get_db_cursor(commit=True) as cursor:
        # Fetch the old image path to retain it if no new image is uploaded
        cursor.execute("SELECT image_path FROM services WHERE service_id = %s", (service_id,))
        old_image = cursor.fetchone()['image_path']
        
        new_image_path = save_image(image_file)
        final_image_path = new_image_path if new_image_path else old_image

        cursor.execute("""
            UPDATE services SET price = %s, unit_label = %s, description = %s, image_path = %s WHERE service_id = %s
        """, (price, unit_label, description, final_image_path, service_id))

    flash("Service updated successfully.", "success")
    return redirect(url_for('services.services'))

@bp.route('/services/deactivate/<int:service_id>', methods=['POST'])
@login_required
@role_required('Owner')
def deactivate_service(service_id):
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("UPDATE services SET is_active = FALSE WHERE service_id = %s", (service_id,))
    flash("Service deactivated.", "success")
    return redirect(url_for('services.services'))