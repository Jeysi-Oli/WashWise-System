/* ==========================================================================
   WASHWISE - COMMON SCRIPT (Round 7)
   --------------------------------------------------------------------------
   Round 7 change:
     The desktop sidebar toggle now only manipulates `html.sidebar-is-collapsed`
     (not `.sidebar.collapsed`). This makes the anti-glitch script in base.html
     work correctly, eliminating the page-load layout shift on the "New Order"
     button and any sidebar content.
   ========================================================================== */

// --------------------------------------------------------------------------
// 1. HELPER
// --------------------------------------------------------------------------
const $ = (id) => document.getElementById(id);

// --------------------------------------------------------------------------
// 2. LIVE DATE AND TIME
// --------------------------------------------------------------------------
const headerDate = $('headerDate');
const headerTime = $('headerTime');

function updateClock() {
    const now = new Date();
    if (headerDate) {
        headerDate.textContent = now.toLocaleDateString('en-PH', {
            weekday: 'short', month: 'short', day: 'numeric', year: 'numeric'
        });
    }
    if (headerTime) {
        headerTime.textContent = now.toLocaleTimeString('en-PH', {
            hour: 'numeric', minute: '2-digit', hour12: true
        });
    }
}

if (headerDate || headerTime) {
    updateClock();
    setInterval(updateClock, 1000);
}

// --------------------------------------------------------------------------
// 3. SIDEBAR (dashboard)
// --------------------------------------------------------------------------
const sidebarToggleBtn = $('sidebarToggleBtn');
const mainSidebar = $('mainSidebar');
const hamburgerBtn = $('hamburgerBtn');
const sidebarBackdrop = $('sidebarBackdrop');
const rootElement = document.documentElement;

// 3a. Desktop toggle — sets html.sidebar-is-collapsed
if (sidebarToggleBtn && mainSidebar) {
    sidebarToggleBtn.addEventListener('click', () => {
        const willCollapse = !rootElement.classList.contains('sidebar-is-collapsed');
        rootElement.classList.toggle('sidebar-is-collapsed', willCollapse);
        localStorage.setItem('sidebarCollapsed', String(willCollapse));
    });

    // Re-apply in case the anti-glitch script missed it (it shouldn't, but be safe)
    if (localStorage.getItem('sidebarCollapsed') === 'true') {
        rootElement.classList.add('sidebar-is-collapsed');
    }
}

// 3b. Mobile drawer
function setMobileSidebar(open) {
    if (!mainSidebar) return;
    mainSidebar.classList.toggle('open', open);
    if (sidebarBackdrop) sidebarBackdrop.hidden = !open;
    if (hamburgerBtn) hamburgerBtn.setAttribute('aria-expanded', String(open));
}

if (hamburgerBtn && mainSidebar) {
    hamburgerBtn.addEventListener('click', () => {
        setMobileSidebar(!mainSidebar.classList.contains('open'));
    });

    if (sidebarBackdrop) {
        sidebarBackdrop.addEventListener('click', () => setMobileSidebar(false));
    }

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') setMobileSidebar(false);
    });
}

// --------------------------------------------------------------------------
// 4. DROPDOWNS
// --------------------------------------------------------------------------
function setupDropdown(btnId, dropdownId) {
    const btn = $(btnId);
    const dropdown = $(dropdownId);
    if (!btn || !dropdown) return;

    btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const isOpen = !dropdown.hidden;
        dropdown.hidden = isOpen;
        btn.setAttribute('aria-expanded', String(!isOpen));
    });

    document.addEventListener('click', (e) => {
        if (!dropdown.contains(e.target) && e.target !== btn) {
            dropdown.hidden = true;
            btn.setAttribute('aria-expanded', 'false');
        }
    });

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            dropdown.hidden = true;
            btn.setAttribute('aria-expanded', 'false');
        }
    });
}

setupDropdown('notifBtn', 'notifDropdown');
setupDropdown('profileBtn', 'profileDropdown');

const notifClear = $('notifClear');
const notifList = $('notifList');
const notifBadge = $('notifBadge');

if (notifClear && notifList) {
    notifClear.addEventListener('click', () => {
        notifList.innerHTML = '<p class="notif-empty">No notifications yet.</p>';
        if (notifBadge) {
            notifBadge.textContent = '0';
            notifBadge.hidden = true;
        }
    });
}

// --------------------------------------------------------------------------
// 5. TABLE SEARCH
// --------------------------------------------------------------------------
document.querySelectorAll('[data-filter-table]').forEach((searchInput) => {
    const table = $(searchInput.dataset.filterTable);
    if (!table) return;

    const rows = table.querySelectorAll('tbody tr:not(.table-empty-row):not(.table-no-match)');
    const noMatchRow = table.querySelector('.table-no-match');

    searchInput.addEventListener('input', () => {
        const query = searchInput.value.trim().toLowerCase();
        let visibleCount = 0;

        rows.forEach((row) => {
            const isMatch = row.textContent.toLowerCase().includes(query);
            row.hidden = !isMatch;
            if (isMatch) visibleCount++;
        });

        if (noMatchRow) {
            noMatchRow.hidden = !(rows.length > 0 && visibleCount === 0);
        }
    });
});

// --------------------------------------------------------------------------
// 6. SHOW / HIDE PASSWORD
// --------------------------------------------------------------------------
const togglePass = $('toggleRegPass') || $('togglePass');
const passwordField = $('regPassword') || $('password');

if (togglePass && passwordField) {
    togglePass.addEventListener('click', () => {
        const isPassword = passwordField.type === 'password';
        passwordField.type = isPassword ? 'text' : 'password';
    });
}