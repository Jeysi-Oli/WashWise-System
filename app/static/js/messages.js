/**
 * ============================================================================
 * MODULE: app/static/js/messages.js
 * DESCRIPTION: Client-side logic for the SMS Notification Center. Handles
 *              order-to-customer synchronization, dynamic SMS templates,
 *              live 320-character counting, and double-submit protection.
 * ============================================================================
 */

(() => {
    "use strict";

    const MAX_SMS_CHARS = 320;
    const NEAR_LIMIT_THRESHOLD = Math.floor(MAX_SMS_CHARS * 0.85);

    document.addEventListener("DOMContentLoaded", () => {
        const smsForm = document.getElementById("smsForm");
        const customerSelect = document.getElementById("customerSelect");
        const orderSelect = document.getElementById("orderSelect");
        const templateSelect = document.getElementById("templateSelect");
        const messageBody = document.getElementById("messageBody");
        const charCount = document.getElementById("charCount");
        const sendSmsBtn = document.getElementById("sendSmsBtn");
        const sendSmsBtnLabel = document.getElementById("sendSmsBtnLabel");

        if (!customerSelect || !orderSelect || !templateSelect || !messageBody || !charCount) {
            return;
        }

        let isSubmitting = false;

        function updateCounter() {
            const len = messageBody.value.length;
            charCount.textContent = `${len} / ${MAX_SMS_CHARS}`;
            charCount.classList.toggle("is-near-limit", len >= NEAR_LIMIT_THRESHOLD);
        }

        function buildTemplateText() {
            const type = templateSelect.value;
            // Preserve manually typed custom messages when switching customer or order
            if (type === "Custom SMS") {
                updateCounter();
                return;
            }

            const custOpt = customerSelect.options[customerSelect.selectedIndex];
            const ordOpt = orderSelect.options[orderSelect.selectedIndex];

            const name = custOpt && custOpt.dataset.name ? custOpt.dataset.name : "Valued Customer";
            const orderRef =
                ordOpt && ordOpt.dataset.orderNumber
                    ? `(${ordOpt.dataset.orderNumber})`
                    : ordOpt && ordOpt.value
                        ? `#${ordOpt.value}`
                        : "";
            const amount = ordOpt && ordOpt.dataset.amount ? `₱${ordOpt.dataset.amount}` : "";
            const service = ordOpt && ordOpt.dataset.service ? ordOpt.dataset.service : "Laundry";

            let generated = "";
            if (type === "Pickup Alert") {
                generated = `WashWise Laundry: Hi ${name}! Your ${service} order ${orderRef} is now READY FOR PICKUP at BM's Laundry Shop. ${amount ? "Total Amount: " + amount + "." : ""} Thank you!`;
            } else if (type === "Payment Reminder") {
                generated = `WashWise Laundry: Hi ${name}, friendly reminder regarding your laundry order ${orderRef} ${amount ? "with a total of " + amount : ""}. You may settle via Cash or GCash upon pickup.`;
            } else if (type === "Status Update") {
                generated = `WashWise Laundry: Hi ${name}! Your ${service} order ${orderRef} is currently IN PROCESS. We will text you once it is ready for pickup!`;
            }

            // Collapse extra spaces and clamp safely to the 320-char SMS ceiling
            messageBody.value = generated.replace(/\s+/g, " ").trim().slice(0, MAX_SMS_CHARS);
            updateCounter();
        }

        orderSelect.addEventListener("change", () => {
            const ordOpt = orderSelect.options[orderSelect.selectedIndex];
            if (ordOpt && ordOpt.dataset.customer) {
                customerSelect.value = ordOpt.dataset.customer;
            }
            buildTemplateText();
        });

        customerSelect.addEventListener("change", () => {
            // Clear linked order if the staff switched to a different customer
            const ordOpt = orderSelect.options[orderSelect.selectedIndex];
            if (
                ordOpt &&
                ordOpt.value &&
                ordOpt.dataset.customer &&
                ordOpt.dataset.customer !== customerSelect.value
            ) {
                orderSelect.value = "";
            }
            buildTemplateText();
        });

        templateSelect.addEventListener("change", buildTemplateText);
        messageBody.addEventListener("input", updateCounter);

        if (smsForm) {
            smsForm.addEventListener("submit", (e) => {
                if (isSubmitting) {
                    e.preventDefault();
                    return;
                }
                if (!messageBody.value.trim()) {
                    e.preventDefault();
                    messageBody.focus();
                    return;
                }

                isSubmitting = true;
                if (sendSmsBtn) {
                    sendSmsBtn.disabled = true;
                    sendSmsBtn.classList.add("is-busy");
                }
                if (sendSmsBtnLabel) {
                    sendSmsBtnLabel.textContent = "Sending SMS...";
                }
            });
        }

        // Restore submit button if the page is loaded from browser back/forward cache
        window.addEventListener("pageshow", () => {
            isSubmitting = false;
            if (sendSmsBtn) {
                sendSmsBtn.disabled = false;
                sendSmsBtn.classList.remove("is-busy");
            }
            if (sendSmsBtnLabel) {
                sendSmsBtnLabel.textContent = "Send SMS Notification";
            }
        });

        updateCounter();
    });
})();