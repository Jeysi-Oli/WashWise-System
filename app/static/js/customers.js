/* ==========================================================================
   MODULE: app/static/js/customers.js
   DESCRIPTION: Controls the Edit Customer Modal and the Deactivate Customer
                Confirmation Modal on the Customers page.
   ========================================================================== */

document.addEventListener("DOMContentLoaded", () => {
    // 1. Edit Customer Modal Controller
    const editBtns = document.querySelectorAll('.edit-cust-btn');
    const editModal = document.getElementById('editCustomerModal');
    const editForm = document.getElementById('editCustomerForm');
    const closeBtn = document.getElementById('closeEditModal');

    const fnameInput = document.getElementById('editCustFname');
    const lnameInput = document.getElementById('editCustLname');
    const contactInput = document.getElementById('editCustContact');
    const addressInput = document.getElementById('editCustAddress');

    if (editBtns.length > 0 && editModal) {
        editBtns.forEach(btn => {
            btn.addEventListener('click', () => {
                const id = btn.dataset.id;
                fnameInput.value = btn.dataset.fname || '';
                lnameInput.value = btn.dataset.lname || '';
                contactInput.value = btn.dataset.contact || '';
                addressInput.value = btn.dataset.address || '';

                editForm.action = `/customer/edit/${id}`;
                editModal.hidden = false;
            });
        });

        if (closeBtn) {
            closeBtn.addEventListener('click', () => {
                editModal.hidden = true;
            });
        }
        editModal.addEventListener('click', (e) => {
            if (e.target === editModal) editModal.hidden = true;
        });
    }

    // 2. Deactivate Customer Confirmation Modal Controller
    const deactivateModal = document.getElementById('deactivateCustomerModal');
    const deactivateNameEl = document.getElementById('deactivateCustomerName');
    const confirmDeactivateBtn = document.getElementById('confirmDeactivateCustBtn');
    const closeDeactivateBtn = document.getElementById('closeDeactivateCustModal');
    let targetDeactivateFormId = null;

    if (deactivateModal) {
        document.querySelectorAll('.deactivate-cust-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                const id = btn.dataset.id;
                if (deactivateNameEl) deactivateNameEl.textContent = btn.dataset.name;
                targetDeactivateFormId = `deactivateCustForm-${id}`;
                deactivateModal.hidden = false;
            });
        });

        if (closeDeactivateBtn) {
            closeDeactivateBtn.addEventListener('click', () => {
                deactivateModal.hidden = true;
            });
        }

        deactivateModal.addEventListener('click', (e) => {
            if (e.target === deactivateModal) deactivateModal.hidden = true;
        });

        if (confirmDeactivateBtn) {
            confirmDeactivateBtn.addEventListener('click', () => {
                if (targetDeactivateFormId) {
                    const formEl = document.getElementById(targetDeactivateFormId);
                    if (formEl) formEl.submit();
                }
            });
        }
    }
});