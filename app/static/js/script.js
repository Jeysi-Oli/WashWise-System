/* ==========================================================================
   MODULE: script.js (Frontend Interactivity & UI Logic)
   DESCRIPTION: Handles client-side UI interactions including mobile navigation
   drawers, dropdown menus, password visibility toggles, modal states, and 
   asynchronous contact form submissions.
   ========================================================================== */

// --- 1. DOM UTILITIES ---
const $ = (id) => document.getElementById(id);

// ==========================================================================
// NAVIGATION & DRAWER SYSTEM
// ==========================================================================

const hamburger = $('hamburgerBtn');
const drawer = $('drawer');
const overlay = $('overlay');
const closeBtn = $('closeBtn');

/**
 * Toggles the visibility state of the mobile navigation drawer.
 * @param {boolean} open - Desired state of the drawer.
 */
function toggleMenu(open) {
    if (!drawer || !overlay || !hamburger) return;
    
    drawer.classList.toggle('open', open);
    overlay.classList.toggle('show', open);
    hamburger.classList.toggle('open', open);

    hamburger.setAttribute('aria-expanded', open);
    drawer.setAttribute('aria-hidden', !open);
}

if (hamburger && drawer && overlay && closeBtn) {
    hamburger.addEventListener('click', () => toggleMenu(!drawer.classList.contains('open')));
    closeBtn.addEventListener('click', () => toggleMenu(false));
    overlay.addEventListener('click', () => toggleMenu(false));

    // Accessibility: Close drawer on Escape key press
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') toggleMenu(false);
    });
}


// ==========================================================================
// DROPDOWN MENUS (Notifications & Profile)
// ==========================================================================

// --- NOTIFICATION BELL ---
const notifBtn = $('notifBtn');
const notifDropdown = $('notifDropdown');

/**
 * Toggles the notification panel dropdown.
 */
function toggleNotifDropdown(open) {
    if (!notifDropdown || !notifBtn) return;
    notifDropdown.hidden = !open;
    notifBtn.setAttribute('aria-expanded', open);
}

if (notifBtn && notifDropdown) {
    notifBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        toggleNotifDropdown(notifDropdown.hidden);
    });

    document.addEventListener('click', (e) => {
        if (!notifDropdown.contains(e.target) && e.target !== notifBtn) {
            toggleNotifDropdown(false);
        }
    });

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') toggleNotifDropdown(false);
    });
}

// --- PROFILE MENU ---
const profileBtn = $('profileBtn');
const profileDropdown = $('profileDropdown');

/**
 * Toggles the user profile settings dropdown.
 */
function toggleProfileDropdown(open) {
    if (!profileDropdown || !profileBtn) return;
    profileDropdown.hidden = !open;
    profileBtn.setAttribute('aria-expanded', open);
}

if (profileBtn && profileDropdown) {
    profileBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        toggleProfileDropdown(profileDropdown.hidden);
    });

    document.addEventListener('click', (e) => {
        if (!profileDropdown.contains(e.target) && e.target !== profileBtn) {
            toggleProfileDropdown(false);
        }
    });

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') toggleProfileDropdown(false);
    });
}


// ==========================================================================
// FORM UTILITIES & PASSWORD VISIBILITY
// ==========================================================================

const togglePass = $('toggleRegPass') || $('togglePass');
const passwordField = $('regPassword') || $('password');

if (togglePass && passwordField) {
    togglePass.addEventListener('click', () => {
        const isPassword = passwordField.type === 'password';
        passwordField.type = isPassword ? 'text' : 'password';
    });
}


// ==========================================================================
// CONTACT US FORM ASYNCHRONOUS HANDLER
// ==========================================================================

const contactBtn = $('contactBtn');
const contactFormMessage = $('contactFormMessage');

if (contactBtn) {
    contactBtn.addEventListener('click', () => {
        const name = $('contactName')?.value.trim();
        const email = $('contactEmail')?.value.trim();
        const message = $('contactMessage')?.value.trim();

        if (!name || !email || !message) {
            if (contactFormMessage) {
                contactFormMessage.style.color = '#ef6f6c';
                contactFormMessage.textContent = 'Please complete all fields before sending your message.';
            }
            return;
        }

        // Simulate successful transmission feedback
        if (contactFormMessage) {
            contactFormMessage.style.color = '#10b981';
            contactFormMessage.textContent = 'Thank you! Your message has been successfully sent to Ma-PaLABA Support.';
            $('contactName').value = '';
            $('contactEmail').value = '';
            $('contactMessage').value = '';
        }
    });
}


// ==========================================================================
// MODAL MANAGEMENT (Service Confirmation)
// ==========================================================================

const confirmOverlay = $('confirmOverlay');
const confirmNo = $('confirmNo');
const confirmYes = $('confirmYes');

/**
 * Closes the service confirmation modal.
 */
function closeConfirmModal() {
    if (confirmOverlay) {
        confirmOverlay.hidden = true;
    }
}

// Attach listeners to "Select" buttons in Service Grid
document.querySelectorAll('.select-service').forEach((btn) => {
    btn.addEventListener('click', () => {
        if (confirmOverlay) confirmOverlay.hidden = false;
    });
});

if (confirmNo) {
    confirmNo.addEventListener('click', closeConfirmModal);
}

// Ensure "Yes" button navigates to the Orders page as intended
if (confirmYes) {
    confirmYes.addEventListener('click', () => {
        closeConfirmModal();
        window.location.href = '/orders';
    });
}

// Close modal when clicking outside the box
if (confirmOverlay) {
    confirmOverlay.addEventListener('click', (e) => {
        if (e.target === confirmOverlay) closeConfirmModal();
    });
}