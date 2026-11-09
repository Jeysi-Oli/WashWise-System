/* ==========================================================================
   WASHWISE - ORDERS PAGE SCRIPT (Round 5)
   --------------------------------------------------------------------------
   Loaded by:  dashboard/orders.html
   Loaded AFTER common.js.

   Responsibilities:
     1. Searchable customer dropdown (type name or phone number)
     2. Searchable service dropdown (type service name)
     3. Live price computation (service price × weight)
     4. Pre-select a service from the URL (?service_id=...)

   The searchable dropdown is a small inline widget. Each instance has:
     - A visible text input  id="<prefix>_search"
     - A hidden input        id="<prefix>_id"    (carries the DB id)
     - A list container      id="<prefix>_list"  (holds .searchable-item rows)
     - An optional .searchable-empty message for "No matches found"
   ========================================================================== */

(function () {
    'use strict';

    document.addEventListener('DOMContentLoaded', function () {

        // -------------------------------------------------------------------
        // 1. SEARCHABLE DROPDOWN WIDGET
        // -------------------------------------------------------------------
        /**
         * Wire up a searchable dropdown.
         *
         * @param {string}   inputId     Visible text input id
         * @param {string}   listId      Container id holding .searchable-item rows
         * @param {string}   hiddenId    Hidden input id that stores the picked id
         * @param {Function} [onSelect]  Optional callback(item) after a pick
         */
        function setupSearchableDropdown(inputId, listId, hiddenId, onSelect) {
            const input       = document.getElementById(inputId);
            const list        = document.getElementById(listId);
            const hiddenInput = document.getElementById(hiddenId);
            if (!input || !list || !hiddenInput) return;

            const items    = list.querySelectorAll('.searchable-item');
            const emptyMsg = list.querySelector('.searchable-empty');

            // Show the list when the input gets focus
            input.addEventListener('focus', function () {
                list.hidden = false;
            });

            // Filter rows on each keystroke
            input.addEventListener('input', function (e) {
                list.hidden = false;
                const query = e.target.value.toLowerCase();
                let matches = 0;

                items.forEach(function (item) {
                    const text = item.textContent.toLowerCase();
                    if (text.includes(query)) {
                        item.style.display = 'flex';
                        matches++;
                    } else {
                        item.style.display = 'none';
                    }
                });

                if (emptyMsg) emptyMsg.hidden = matches > 0;
            });

            // Pick a row
            items.forEach(function (item) {
                item.addEventListener('click', function () {
                    input.value       = item.dataset.name;
                    hiddenInput.value = item.dataset.id;
                    list.hidden       = true;
                    if (onSelect) onSelect(item);
                });
            });

            // Close on outside click; clear the text if nothing was picked
            document.addEventListener('click', function (e) {
                if (!input.contains(e.target) && !list.contains(e.target)) {
                    list.hidden = true;
                    if (!hiddenInput.value) input.value = '';
                }
            });
        }

        // -------------------------------------------------------------------
        // 2. CUSTOMER DROPDOWN (no computation to update — just fills the id)
        // -------------------------------------------------------------------
        setupSearchableDropdown('customer_search', 'customer_list', 'customer_id', null);

        // -------------------------------------------------------------------
        // 3. SERVICE DROPDOWN + LIVE COMPUTATION
        // -------------------------------------------------------------------
        let currentServicePrice = 0;
        let currentServiceName  = '';
        let currentServiceUnit  = 'kg';

        const weightInput    = document.getElementById('weight_kg');
        const totalInput     = document.getElementById('total_amount');
        const summaryService = document.getElementById('summaryService');
        const summaryRate    = document.getElementById('summaryRate');
        const summaryWeight  = document.getElementById('summaryWeight');

        /**
         * Recompute the total and update the summary tile.
         * Called on weight change and after picking a service.
         */
        function updateTotal() {
            const weight = parseFloat(weightInput && weightInput.value) || 0;
            const total  = (currentServicePrice * weight).toFixed(2);

            if (totalInput)    totalInput.value = total;

            if (summaryService) {
                summaryService.textContent = currentServiceName || '—';
            }

            if (summaryRate) {
                summaryRate.textContent = currentServicePrice
                    ? '\u20B1' + currentServicePrice.toFixed(2) + ' / ' + currentServiceUnit
                    : '—';
            }

            if (summaryWeight) {
                summaryWeight.textContent = weight
                    ? weight + ' ' + currentServiceUnit
                    : '—';
            }
        }

        setupSearchableDropdown('service_search', 'service_list', 'service_id', function (selectedItem) {
            currentServicePrice = parseFloat(selectedItem.dataset.price) || 0;
            currentServiceName  = selectedItem.dataset.name;
            currentServiceUnit  = selectedItem.dataset.unit || 'kg';
            updateTotal();
        });

        if (weightInput) {
            weightInput.addEventListener('input', updateTotal);
        }

        // -------------------------------------------------------------------
        // 4. PRE-SELECT FROM URL  (?service_id=...)
        // Reached via services.html "Yes, Continue" button.
        // Simulates a click on the matching .searchable-item so it takes
        // exactly the same code path as a manual pick (fills hidden input,
        // updates summary, recomputes total).
        // -------------------------------------------------------------------
        const chosenService = new URLSearchParams(window.location.search).get('service_id');
        if (chosenService) {
            const serviceList = document.getElementById('service_list');
            if (serviceList) {
                const targetItem = serviceList.querySelector(
                    '.searchable-item[data-id="' + chosenService + '"]'
                );
                if (targetItem) targetItem.click();
            }
        }
    });
})();