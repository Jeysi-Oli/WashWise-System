document.addEventListener("DOMContentLoaded", () => {
    
    // --- FLIP CARD LOGIC (View Details & Back) ---
    document.querySelectorAll('.flip-btn').forEach(btn => {
        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            btn.closest('.service-card').classList.add('is-flipped');
        });
    });

    document.querySelectorAll('.flip-back-btn').forEach(btn => {
        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            btn.closest('.service-card').classList.remove('is-flipped');
        });
    });

    // --- Add Service Modal (Owner) ---
    const addServiceModal = document.getElementById('addServiceModal');
    const openAddServiceBtn = document.getElementById('openAddServiceModal');
    const closeAddModalBtn = document.getElementById('closeAddModal');

    if (openAddServiceBtn && addServiceModal) {
        openAddServiceBtn.addEventListener('click', () => { addServiceModal.hidden = false; });
        closeAddModalBtn.addEventListener('click', () => { addServiceModal.hidden = true; });
        addServiceModal.addEventListener('click', (e) => { if (e.target === addServiceModal) addServiceModal.hidden = true; });
    }

    // --- Edit Service Modal (Owner) ---
    const editServiceModal = document.getElementById('editServiceModal');
    const editServiceForm = document.getElementById('editServiceForm');
    const editServiceName = document.getElementById('editServiceName');
    const editServicePrice = document.getElementById('editServicePrice');
    const editServiceUnit = document.getElementById('editServiceUnit');
    const editServiceDesc = document.getElementById('editServiceDesc');
    const closeEditServiceModalBtn = document.getElementById('closeEditServiceModal');

    if (editServiceModal) {
        document.querySelectorAll('.edit-service-btn').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.stopPropagation(); // Iwas flip pabalik habang nag-e-edit
                
                const id = btn.dataset.id;
                editServiceName.textContent = btn.dataset.name;
                editServicePrice.value = btn.dataset.price;
                editServiceUnit.value = btn.dataset.unit;
                editServiceDesc.value = btn.dataset.desc || '';
                
                editServiceForm.action = `/services/edit/${id}`;
                editServiceModal.hidden = false;
            });
        });

        closeEditServiceModalBtn.addEventListener('click', () => {
            editServiceModal.hidden = true;
        });
        editServiceModal.addEventListener('click', (e) => {
            if (e.target === editServiceModal) editServiceModal.hidden = true;
        });
    }

        // --- Deactivate Service Modal ---
    const deactivateModal = document.getElementById('deactivateServiceModal');
    const deactivateName = document.getElementById('deactivateServiceName');
    const confirmDeactivateBtn = document.getElementById('confirmDeactivateBtn');
    const closeDeactivateModalBtn = document.getElementById('closeDeactivateModal');
    let currentDeactivateFormId = null;

    if (deactivateModal) {
        document.querySelectorAll('.deactivate-service-btn').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.stopPropagation(); // Iwas flip
                const id = btn.dataset.id;
                deactivateName.textContent = btn.dataset.name;
                currentDeactivateFormId = `deactivateForm-${id}`;
                deactivateModal.hidden = false;
            });
        });

        closeDeactivateModalBtn.addEventListener('click', () => {
            deactivateModal.hidden = true;
        });

        deactivateModal.addEventListener('click', (e) => {
            if (e.target === deactivateModal) deactivateModal.hidden = true;
        });

        confirmDeactivateBtn.addEventListener('click', () => {
            if (currentDeactivateFormId) {
                document.getElementById(currentDeactivateFormId).submit();
            }
        });
    }
});