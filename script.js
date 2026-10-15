//script

const $ = id => document.getElementById(id);

const load = key =>
    JSON.parse(localStorage.getItem(key)) || [];

let orders = load("washwiseOrders");
let customers = load("washwiseCustomers");

const prices = {
    "Wash": 40,
    "Wash and Dry": 60,
    "Dry Clean": 80,
    "Ironing": 30
};

const statusFlow = [
    "Order Received",
    "Processing",
    "Ready",
    "Completed"
];


//helpers

function onClick(id, handler) {
    const el = $(id);

    if (el) {
        el.addEventListener("click", handler);
    }
}

function setText(id, text) {
    const el = $(id);

    if (el) {
        el.textContent = text;
    }
}

function showMessage(id, text, color = "green") {
    const el = $(id);

    if (!el) return;

    el.textContent = text;
    el.style.color = color;
}

function esc(text) {
    const div = document.createElement("div");

    div.textContent = text;

    return div.innerHTML;
}

function refresh() {

    localStorage.setItem(
        "washwiseOrders",
        JSON.stringify(orders)
    );

    localStorage.setItem(
        "washwiseCustomers",
        JSON.stringify(customers)
    );

    displayOrders();
    displayCustomers();
    updatePaymentOrders();
    updateDashboard();
    displayOrderTracking();
}


//notification

const notifKey = "washwiseNotifications";

let notifications = JSON.parse(localStorage.getItem(notifKey)) || [];

const notifBtn      = $("notifBtn");
const notifDropdown = $("notifDropdown");
const notifList     = $("notifList");
const notifBadge    = $("notifBadge");
const notifClear    = $("notifClear");

function saveNotifications() {
    localStorage.setItem(notifKey, JSON.stringify(notifications));
}

function renderNotifications() {
    if (!notifBtn || !notifList || !notifBadge) return;

    notifBtn.hidden = false;

    if (notifications.length === 0) {
        notifList.innerHTML = `<p class="notif-empty">No notifications yet.</p>`;
        notifBadge.hidden = true;

        if (notifDropdown) notifDropdown.hidden = true;

        return;
    }

    notifList.innerHTML = notifications
        .slice()
        .reverse()
        .map(n => `
            <div class="notif-item">
                <strong>${esc(n.title)}</strong>
                <div>${esc(n.message)}</div>
                <small>${n.time}</small>
            </div>
        `)
        .join("");

    notifBadge.textContent = notifications.length;
    notifBadge.hidden = false;
}

function addNotification(order, message) {
    const time = new Date().toLocaleString();

    notifications.push({
        title: `Order ${order.id}`,
        message: message,
        time: time
    });

    saveNotifications();
    renderNotifications();
}

function toggleNotifDropdown(open) {
    if (!notifDropdown || !notifBtn) return;

    notifDropdown.hidden = !open;
    notifBtn.setAttribute("aria-expanded", open);
}

if (notifBtn && notifDropdown) {

    notifBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        toggleNotifDropdown(notifDropdown.hidden);
    });

    document.addEventListener("click", (e) => {
        if (!notifDropdown.contains(e.target) && e.target !== notifBtn) {
            toggleNotifDropdown(false);
        }
    });

    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") toggleNotifDropdown(false);
    });
}

if (notifClear) {
    notifClear.addEventListener("click", () => {
        notifications = [];
        saveNotifications();
        renderNotifications();
    });
}

renderNotifications();


//customer

onClick("customerBtn", () => {

    const name = $("custName").value.trim();
    const contact = $("custContact").value.trim();
    const address = $("custAddress").value.trim();

    if (!name || !contact || !address) {
        return alert("Please complete all customer information.");
    }

    customers.push({
        name,
        contact,
        address
    });

    ["custName", "custContact", "custAddress"]
        .forEach(id => $(id).value = "");

    refresh();

    showMessage("customerMessage", "Customer saved!");
});


//service

const confirmOverlay = $("confirmOverlay");
const confirmDetail  = $("confirmDetail");

let pendingService = null;

document.querySelectorAll(".select-service").forEach(btn => {

    btn.addEventListener("click", () => {

        pendingService = {
            name: btn.dataset.service,
            price: Number(btn.dataset.price)
        };

        if (confirmDetail) {
            confirmDetail.textContent =
                `${pendingService.name} — ₱${pendingService.price} per kg`;
        }

        if (confirmOverlay) {
            confirmOverlay.hidden = false;
        }
    });
});

if ($("confirmNo")) {
    $("confirmNo").addEventListener("click", () => {
        if (confirmOverlay) confirmOverlay.hidden = true;
        pendingService = null;
    });
}

if ($("confirmYes")) {
    $("confirmYes").addEventListener("click", () => {

        if (!pendingService) return;

        if (confirmOverlay) confirmOverlay.hidden = true;

        openServiceModal(pendingService.name, pendingService.price);

        pendingService = null;
    });
}

if (confirmOverlay) {
    confirmOverlay.addEventListener("click", (e) => {
        if (e.target === confirmOverlay) {
            confirmOverlay.hidden = true;
            pendingService = null;
        }
    });
}


//service modal

const serviceModalOverlay = $("serviceModalOverlay");
const modalServiceName    = $("modalServiceName");
const modalServiceRate    = $("modalServiceRate");
const modalWeight         = $("modalWeight");
const modalTotal          = $("modalTotal");
const modalMessage        = $("modalMessage");

let activeService = null;

function openServiceModal(service, price) {
    activeService = { name: service, price: Number(price) };

    modalServiceName.textContent = service;
    modalServiceRate.textContent = "₱" + price + " per kg";
    modalWeight.value = "";
    modalTotal.textContent = "₱0";
    modalMessage.textContent = "";

    serviceModalOverlay.hidden = false;
    setTimeout(() => modalWeight.focus(), 50);
}

function closeServiceModal() {
    serviceModalOverlay.hidden = true;
    activeService = null;
}

if (modalWeight) {
    modalWeight.addEventListener("input", () => {
        const w = Number(modalWeight.value);

        if (activeService && w > 0) {
            modalTotal.textContent = "₱" + (activeService.price * w);
        } else {
            modalTotal.textContent = "₱0";
        }
    });
}

if ($("modalClose"))  $("modalClose").addEventListener("click", closeServiceModal);
if ($("modalCancel")) $("modalCancel").addEventListener("click", closeServiceModal);

if (serviceModalOverlay) {
    serviceModalOverlay.addEventListener("click", (e) => {
        if (e.target === serviceModalOverlay) closeServiceModal();
    });
}

document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && serviceModalOverlay && !serviceModalOverlay.hidden) {
        closeServiceModal();
    }
});

if ($("modalConfirm")) {
    $("modalConfirm").addEventListener("click", () => {

        if (!activeService) return;

        const weight = Number(modalWeight.value);

        if (!weight || weight <= 0) {
            modalMessage.style.color = "#ffeb3b";
            modalMessage.textContent = "Please enter a valid weight.";
            return;
        }

        const lastCustomer = customers[customers.length - 1] || {};
        const name = lastCustomer.name    || "Walk-in Customer";
        const contact = lastCustomer.contact || "N/A";
        const address = lastCustomer.address || "N/A";

        const id = "WW-" + Date.now().toString().slice(-6);

        const newOrder = {
            id,
            customer: name,
            contact,
            address,
            service: activeService.name,
            weight,
            pickup: new Date().toISOString().slice(0, 10),
            price: activeService.price * weight,
            status: statusFlow[0],
            payment: "Pending"
        };

        orders.push(newOrder);

        localStorage.setItem("washwiseOrders", JSON.stringify(orders));

        addNotification(
            newOrder,
            "New order created from Services page."
        );

        modalMessage.style.color = "#4caf50";
        modalMessage.textContent = "Order saved! Redirecting...";

        setTimeout(() => {
            closeServiceModal();
            window.location.href = "orders.html";
        }, 800);
    });
}


//order

onClick("calculateBtn", () => {

    const type = $("laundryType").value;
    const weight = Number($("weight").value);

    if (!type || weight <= 0) {
        return alert(
            "Please select a laundry service and enter the weight."
        );
    }

    $("price").value = "₱" + prices[type] * weight;
});

onClick("orderBtn", () => {

    const customer = $("customerName").value.trim();
    const contact = $("contact").value.trim();
    const address = $("address").value.trim();
    const service = $("laundryType").value;
    const weight = Number($("weight").value);
    const pickup = $("pickup").value;

    if (
        !customer ||
        !contact ||
        !address ||
        !service ||
        weight <= 0
    ) {
        return alert("Please complete all required information.");
    }

    const id = "WW-" + Date.now().toString().slice(-6);

    const newOrder = {
        id,
        customer,
        contact,
        address,
        service,
        weight,
        pickup,
        price: prices[service] * weight,
        status: statusFlow[0],
        payment: "Pending"
    };

    orders.push(newOrder);

    refresh();

    if (typeof clearOrderForm === "function") clearOrderForm();

    showMessage(
        "orderMessage",
        "Order successfully created! Order ID: " + id
    );

    addNotification(
        newOrder,
        "New order created from Orders page."
    );
});


//payment

onClick("paymentBtn", () => {

    const id = $("paymentOrder").value;
    const method = $("paymentMethod").value;

    if (!id || !method) {
        return alert("Please select an order and payment method.");
    }

    const order = orders.find(o => o.id === id);

    if (!order) return;

    order.payment = "Paid";
    order.paymentMethod = method;

    refresh();

    showMessage(
        "paymentMessage",
        "Payment successfully recorded!"
    );

    addNotification(
        order,
        "Payment received through " + method + "."
    );
});


//dashboard

function updateDashboard() {

    const names = new Set([
        ...customers.map(c => c.name),
        ...orders.map(o => o.customer)
    ]);

    setText("orderCount", orders.length);
    setText("customerCount", names.size);
    setText("paidCount", orders.filter(o => o.payment === "Paid").length);

    const totalRevenue = orders.reduce((sum, o) => sum + (o.price || 0), 0);
    setText("totalRevenue", "₱" + totalRevenue.toLocaleString());

    const circle = $("revenueCircle");
    if (circle) {
        const maxGoal = 10000;
        const percent = Math.min(totalRevenue / maxGoal, 1);
        const circumference = 314;
        circle.style.strokeDashoffset = circumference * (1 - percent);
    }

    const serviceCounts = {
        "Wash": 0,
        "Wash and Dry": 0,
        "Dry Clean": 0,
        "Ironing": 0
    };

    orders.forEach(o => {
        if (serviceCounts[o.service] !== undefined) {
            serviceCounts[o.service]++;
        }
    });

    const maxCount = Math.max(...Object.values(serviceCounts), 1);
    const bars = document.querySelectorAll("#serviceChart .bar");

    if (bars.length === 4) {
        const services = ["Wash", "Wash and Dry", "Dry Clean", "Ironing"];
        services.forEach((service, i) => {
            const count = serviceCounts[service];
            const heightPercent = (count / maxCount) * 100;
            bars[i].style.height = Math.max(heightPercent, 5) + "%";
            bars[i].setAttribute("data-value", count);
        });
    }

    const recentList = $("recentOrdersList");
    if (recentList) {
        if (orders.length === 0) {
            recentList.innerHTML = `<p class="empty-text">No orders yet.</p>`;
        } else {
            recentList.innerHTML = orders
                .slice()
                .reverse()
                .slice(0, 5)
                .map(o => `
                    <div class="recent-item">
                        <div>
                            <strong>${esc(o.customer)}</strong>
                            <small>${o.service} • ${o.weight}kg</small>
                        </div>
                        <span class="item-value">₱${o.price}</span>
                    </div>
                `)
                .join("");
        }
    }

    const topList = $("topCustomersList");
    if (topList) {
        const customerTotals = {};

        orders.forEach(o => {
            if (!customerTotals[o.customer]) {
                customerTotals[o.customer] = 0;
            }
            customerTotals[o.customer] += o.price || 0;
        });

        const topCustomers = Object.entries(customerTotals)
            .sort((a, b) => b[1] - a[1])
            .slice(0, 5);

        if (topCustomers.length === 0) {
            topList.innerHTML = `<p class="empty-text">No customers yet.</p>`;
        } else {
            topList.innerHTML = topCustomers
                .map(([name, total]) => `
                    <div class="recent-item">
                        <div>
                            <strong>${esc(name)}</strong>
                            <small>Total spent</small>
                        </div>
                        <span class="item-value">₱${total.toLocaleString()}</span>
                    </div>
                `)
                .join("");
        }
    }
}


//order tracking

function displayOrderTracking() {

    const container = $("orderTrackingContainer");

    if (!container) return;

    if (orders.length === 0) {

        container.innerHTML = `
            <div class="dashboard-box">
                <h2>Order Tracking</h2>
                <p class="tracking-placeholder">
                    No orders available yet.
                </p>
            </div>
        `;

        return;
    }

    const order = orders[orders.length - 1];
    const current = statusFlow.indexOf(order.status);

    const steps = statusFlow.map((status, i) => {

        const state =
            i < current
                ? "completed"
                : i === current
                    ? "active"
                    : "";

        const line =
            i < statusFlow.length - 1
                ? `
                    <div class="process-line ${
                        i < current ? "completed" : ""
                    }"></div>
                `
                : "";

        return `
            <div class="process-step ${state}">
                <div class="process-circle">
                    ${i < current ? "✓" : i + 1}
                </div>
                <p>${status}</p>
            </div>
            ${line}
        `;

    }).join("");

    container.innerHTML = `
        <div class="dashboard-box">
            <h2>Order Tracking</h2>

            <div class="tracking-info">
                <p><strong>Order ID:</strong> ${order.id}</p>
                <p><strong>Customer:</strong> ${esc(order.customer)}</p>
                <p><strong>Service:</strong> ${order.service}</p>
                <p><strong>Weight:</strong> ${order.weight} kg</p>
                <p><strong>Total:</strong> ₱${order.price}</p>
                <p><strong>Payment:</strong> ${order.payment}</p>
            </div>

            <div class="order-process">
                ${steps}
            </div>

            <p class="tracking-status">
                Current Status: ${order.status}
            </p>
        </div>
    `;
}


//hamburger

const hamburger = $("hamburgerBtn");
const drawer = $("drawer");
const overlay = $("overlay");

function toggleMenu(open) {

    drawer.classList.toggle("open", open);
    overlay.classList.toggle("show", open);
    hamburger.classList.toggle("open", open);

    hamburger.setAttribute("aria-expanded", open);
    drawer.setAttribute("aria-hidden", !open);
}

if (hamburger && drawer && overlay) {

    hamburger.addEventListener(
        "click",
        () => toggleMenu(!drawer.classList.contains("open"))
    );

    $("closeBtn").addEventListener(
        "click",
        () => toggleMenu(false)
    );

    overlay.addEventListener(
        "click",
        () => toggleMenu(false)
    );

    document.addEventListener(
        "keydown",
        e => {
            if (e.key === "Escape") {
                toggleMenu(false);
            }
        }
    );
}

//show/hide password

const togglePass = $("togglePass");
const loginPass = $("loginPass");

if (togglePass && loginPass) {
    togglePass.addEventListener("click", () => {
        const isPassword = loginPass.type === "password";
        loginPass.type = isPassword ? "text" : "password";
    });
}

//profile dropdown

const profileBtn = $("profileBtn");
const profileDropdown = $("profileDropdown");

function toggleProfileDropdown(open) {
    if (!profileDropdown || !profileBtn) return;
    profileDropdown.hidden = !open;
    profileBtn.setAttribute("aria-expanded", open);
}

if (profileBtn && profileDropdown) {

    profileBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        toggleProfileDropdown(profileDropdown.hidden);
    });

    document.addEventListener("click", (e) => {
        if (!profileDropdown.contains(e.target) && e.target !== profileBtn) {
            toggleProfileDropdown(false);
        }
    });

    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") toggleProfileDropdown(false);
    });
}

//profile info (name + role)

function updateProfileInfo() {
    const profileName = $("profileName");
    const profileRole = $("profileRole");

    if (!profileName) return;

    // Get logged in user from localStorage
    const loggedIn = JSON.parse(localStorage.getItem("maPalabaUser")) || null;

    if (loggedIn && loggedIn.name) {
        profileName.textContent = loggedIn.name;
        profileRole.textContent = loggedIn.role || "Staff";
    } else {
        profileName.textContent = "Guest User";
        profileRole.textContent = "Not Logged In";
    }
}

updateProfileInfo();

//hide login/register buttons on hero if logged in

function updateHeroButtons() {
    const loginBtnHero = $("loginBtnHero");
    const registerBtnHero = $("registerBtnHero");

    const loggedIn = JSON.parse(localStorage.getItem("maPalabaUser")) || null;

    if (loggedIn) {
        if (loginBtnHero) loginBtnHero.style.display = "none";
        if (registerBtnHero) registerBtnHero.style.display = "none";
    }
}

updateHeroButtons();t