document.addEventListener("DOMContentLoaded", () => {
    const editBtns = document.querySelectorAll('.edit-cust-btn');
    const editModal = document.getElementById('editCustomerModal');
    const editForm = document.getElementById('editCustomerForm');
    const closeBtn = document.getElementById('closeEditModal');

    const fnameInput = document.getElementById('editCustFname');
    const lnameInput = document.getElementById('editCustLname');
    const contactInput = document.getElementById('editCustContact');
    const addressInput = document.getElementById('editCustAddress');

    if (editBtns.length > 0) {
        editBtns.forEach(btn => {
            btn.addEventListener('click', () => {
                const id = btn.dataset.id;
                
                fnameInput.value = btn.dataset.fname;
                lnameInput.value = btn.dataset.lname;
                contactInput.value = btn.dataset.contact;
                addressInput.value = btn.dataset.address;
                
                // Gagamit tayo ng relative URL kung magagawa, pero okay na itong hardcoded kung iisa lang naman
                editForm.action = `/customer/edit/${id}`;
                editModal.hidden = false;
            });
        });

        closeBtn.addEventListener('click', () => editModal.hidden = true);
        editModal.addEventListener('click', (e) => {
            if (e.target === editModal) editModal.hidden = true;
        });
    }
});