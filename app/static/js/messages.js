/**
 * ============================================================================
 * MODULE: app/static/js/messages.js
 * DESCRIPTION: Client-side logic for the SMS Notification Center, including
 *              automatic customer matching from active orders, dynamic SMS
 *              template generation using order_number, and 320-char counter.
 * ============================================================================
 */

document.addEventListener('DOMContentLoaded', function () {
    const customerSelect = document.getElementById('customerSelect');
    const orderSelect = document.getElementById('orderSelect');
    const templateSelect = document.getElementById('templateSelect');
    const messageBody = document.getElementById('messageBody');
    const charCount = document.getElementById('charCount');

    if (!customerSelect || !orderSelect || !templateSelect || !messageBody || !charCount) {
        return;
    }

    function updateCounter() {
        charCount.textContent = `${messageBody.value.length} / 320`;
    }

    function buildTemplateText() {
        const custOpt = customerSelect.options[customerSelect.selectedIndex];
        const ordOpt = orderSelect.options[orderSelect.selectedIndex];

        const name = (custOpt && custOpt.dataset.name) ? custOpt.dataset.name : 'Valued Customer';
        const orderRef = (ordOpt && ordOpt.dataset.orderNumber)
            ? `(${ordOpt.dataset.orderNumber})`
            : (ordOpt && ordOpt.value ? `#${ordOpt.value}` : '');
        const amount = (ordOpt && ordOpt.dataset.amount) ? `₱${ordOpt.dataset.amount}` : '';
        const service = (ordOpt && ordOpt.dataset.service) ? ordOpt.dataset.service : 'Laundry';
        const type = templateSelect.value;

        if (type === 'Pickup Alert') {
            messageBody.value = `WashWise Laundry: Hi ${name}! Your ${service} order ${orderRef} is now READY FOR PICKUP at BM's Laundry Shop. ${amount ? 'Total Amount: ' + amount + '.' : ''} Thank you!`;
        } else if (type === 'Payment Reminder') {
            messageBody.value = `WashWise Laundry: Hi ${name}, friendly reminder regarding your laundry order ${orderRef} ${amount ? 'with a total of ' + amount : ''}. You may settle via Cash, GCash, or Maya upon pickup.`;
        } else if (type === 'Status Update') {
            messageBody.value = `WashWise Laundry: Hi ${name}! Your ${service} order ${orderRef} is currently IN PROCESS. We will text you once it is ready for pickup!`;
        }

        updateCounter();
    }

    orderSelect.addEventListener('change', function () {
        const ordOpt = orderSelect.options[orderSelect.selectedIndex];
        if (ordOpt && ordOpt.dataset.customer) {
            customerSelect.value = ordOpt.dataset.customer;
        }
        buildTemplateText();
    });

    customerSelect.addEventListener('change', buildTemplateText);
    templateSelect.addEventListener('change', buildTemplateText);
    messageBody.addEventListener('input', updateCounter);
});