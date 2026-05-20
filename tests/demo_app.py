"""ShopEasy — a realistic demo e-commerce app seeded with intentional bugs.

This app is used for swarm-tester demos. It covers all major testing dimensions:

BUGS PLANTED (by category):
────────────────────────────
Security:
  S1. Search reflects input directly in page without escaping (XSS risk)
  S2. Admin panel accessible without login at /admin

Form / Validation:
  F1. Login form accepts empty username and password (no validation)
  F2. Contact form accepts any email format (e.g. "notanemail")
  F3. Checkout allows 0-item cart (no guard before payment)
  F4. Registration allows passwords as short as 1 character
  F5. Cart quantity accepts negative numbers

UX / Usability:
  U1. "Remove from Cart" has no confirmation dialog
  U2. After login, page just reloads with no success message
  U3. "Place Order" button can be clicked multiple times (double-submit)
  U4. Broken link in footer → /about-us returns 404
  U5. "Apply Coupon" silently fails with no feedback

Accessibility:
  A1. Search input has no <label> (relies on placeholder only)
  A2. Product images have no alt text
  A3. Cart "Remove" icon-only button has no accessible name
  A4. Error messages are shown in red only — no icon or text prefix

Performance:
  P1. No loading indicator when adding to cart (async gap)
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.routing import Route
from starlette.staticfiles import StaticFiles

# ── In-memory "database" (reset on restart) ──────────────────────────────────

USERS: dict[str, dict] = {
    "alice@example.com": {"password": "password123", "name": "Alice"},
    "bob@example.com":   {"password": "qwerty",      "name": "Bob"},
}

PRODUCTS: list[dict] = [
    {"id": 1, "name": "Wireless Headphones",  "price": 79.99,  "image": "🎧", "stock": 10},
    {"id": 2, "name": "Mechanical Keyboard",  "price": 129.99, "image": "⌨️", "stock": 5},
    {"id": 3, "name": "USB-C Hub",            "price": 39.99,  "image": "🔌", "stock": 20},
    {"id": 4, "name": "Webcam HD 1080p",      "price": 59.99,  "image": "📷", "stock": 8},
    {"id": 5, "name": "Laptop Stand",         "price": 34.99,  "image": "💻", "stock": 15},
    {"id": 6, "name": "Mouse Pad XL",         "price": 19.99,  "image": "🖱️", "stock": 30},
]

# Cart stored as {product_id: quantity}
CART: dict[int, int] = {}

# Fake orders (grows during session)
ORDERS: list[dict] = []

_ORDER_ID_COUNTER = [1000]

# ── HTML shell ────────────────────────────────────────────────────────────────

def _shell(title: str, body: str, active: str = "") -> str:
    nav_links = [
        ("Home",     "/"),
        ("Products", "/products"),
        ("Cart",     "/cart"),
        ("Contact",  "/contact"),
        ("Login",    "/login"),
    ]
    nav_html = ""
    for label, href in nav_links:
        is_active = "nav-active" if label.lower() == active.lower() else ""
        nav_html += f'<a href="{href}" class="{is_active}">{label}</a>'

    cart_count = sum(CART.values())
    badge = f'<span class="cart-badge">{cart_count}</span>' if cart_count else ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>{title} — ShopEasy</title>
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: system-ui, -apple-system, sans-serif; background: #f8f9fa; color: #212529; }}

    /* Nav */
    .navbar {{ background: #1a1a2e; padding: 0 24px; display: flex; align-items: center; gap: 0; height: 56px; }}
    .navbar .brand {{ color: #e94560; font-weight: 800; font-size: 20px; margin-right: 32px; text-decoration: none; }}
    .navbar a {{ color: #ccc; text-decoration: none; padding: 18px 14px; font-size: 14px; transition: color .15s; }}
    .navbar a:hover, .navbar a.nav-active {{ color: #fff; }}
    .navbar .spacer {{ flex: 1; }}
    .cart-link {{ position: relative; }}
    .cart-badge {{
      position: absolute; top: 8px; right: 2px;
      background: #e94560; color: #fff; border-radius: 50%;
      font-size: 10px; width: 16px; height: 16px; display: flex;
      align-items: center; justify-content: center; font-weight: 700;
    }}

    /* Main layout */
    main {{ max-width: 1100px; margin: 0 auto; padding: 32px 20px; }}
    h1 {{ font-size: 28px; font-weight: 700; margin-bottom: 8px; }}
    h2 {{ font-size: 22px; font-weight: 600; margin-bottom: 16px; }}
    p {{ line-height: 1.6; margin-bottom: 12px; color: #555; }}

    /* Cards */
    .card {{ background: #fff; border: 1px solid #e0e0e0; border-radius: 10px; padding: 24px; margin-bottom: 24px; }}

    /* Product grid */
    .product-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 16px; }}
    .product-card {{
      background: #fff; border: 1px solid #e0e0e0; border-radius: 10px;
      padding: 20px; text-align: center; transition: box-shadow .2s;
    }}
    .product-card:hover {{ box-shadow: 0 4px 16px rgba(0,0,0,.1); }}
    .product-emoji {{ font-size: 48px; margin-bottom: 12px; }}
    /* BUG A2: images have no alt — rendered as emoji here but no aria-label */
    .product-name {{ font-weight: 600; margin-bottom: 6px; }}
    .product-price {{ color: #e94560; font-weight: 700; font-size: 18px; margin-bottom: 12px; }}
    .product-stock {{ font-size: 12px; color: #888; margin-bottom: 12px; }}

    /* Buttons */
    .btn {{ display: inline-block; padding: 10px 20px; border-radius: 6px; border: none; cursor: pointer;
            font-size: 14px; font-weight: 600; text-decoration: none; transition: opacity .15s; }}
    .btn:hover {{ opacity: .85; }}
    .btn-primary {{ background: #e94560; color: #fff; }}
    .btn-secondary {{ background: #f0f0f0; color: #333; }}
    .btn-danger {{ background: #dc3545; color: #fff; }}
    .btn-outline {{ background: transparent; border: 2px solid #e94560; color: #e94560; }}
    .btn-sm {{ padding: 6px 12px; font-size: 13px; }}

    /* Forms */
    .form-group {{ margin-bottom: 18px; }}
    .form-group label {{ display: block; font-weight: 600; margin-bottom: 6px; font-size: 14px; }}
    .form-group input, .form-group textarea, .form-group select {{
      width: 100%; padding: 10px 12px; border: 1px solid #ccc; border-radius: 6px;
      font-size: 14px; outline: none; transition: border-color .15s;
    }}
    .form-group input:focus, .form-group textarea:focus {{ border-color: #e94560; }}
    .form-max {{ max-width: 480px; }}

    /* Alerts */
    .alert {{ padding: 12px 16px; border-radius: 6px; margin-bottom: 16px; font-size: 14px; }}
    /* BUG A4: errors shown in red color only, no prefix/icon for colorblind users */
    .alert-error   {{ background: #fef2f2; color: #dc2626; border: 1px solid #fecaca; }}
    .alert-success {{ background: #f0fdf4; color: #16a34a; border: 1px solid #bbf7d0; }}
    .alert-info    {{ background: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; }}

    /* Search */
    .search-bar {{ display: flex; gap: 8px; margin-bottom: 24px; }}
    /* BUG A1: no <label> for this input */
    .search-bar input {{ flex: 1; padding: 10px 14px; border: 1px solid #ccc; border-radius: 6px; font-size: 14px; }}
    .search-result-box {{ background: #fff8e1; border: 1px solid #ffe082; border-radius: 6px; padding: 12px 16px; margin-bottom: 16px; }}

    /* Cart table */
    table {{ width: 100%; border-collapse: collapse; }}
    th, td {{ padding: 12px; text-align: left; border-bottom: 1px solid #eee; }}
    th {{ font-weight: 600; color: #555; font-size: 13px; text-transform: uppercase; }}
    .qty-input {{ width: 70px; padding: 6px; border: 1px solid #ccc; border-radius: 4px; text-align: center; }}
    /* BUG A3: remove button is icon-only with no accessible name */
    .remove-btn {{ background: none; border: none; cursor: pointer; font-size: 18px; color: #dc3545; }}

    /* Order summary */
    .summary-row {{ display: flex; justify-content: space-between; padding: 8px 0;
                    border-bottom: 1px solid #eee; font-size: 14px; }}
    .summary-total {{ font-weight: 700; font-size: 18px; color: #e94560; }}

    /* Hero */
    .hero {{ background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
             color: #fff; border-radius: 12px; padding: 48px 40px; margin-bottom: 32px; }}
    .hero h1 {{ font-size: 36px; color: #fff; margin-bottom: 12px; }}
    .hero p  {{ color: #aaa; font-size: 16px; margin-bottom: 24px; }}

    /* Footer */
    footer {{ background: #1a1a2e; color: #666; padding: 24px; text-align: center; font-size: 13px; margin-top: 48px; }}
    /* BUG U4: /about-us returns 404 */
    footer a {{ color: #888; margin: 0 8px; text-decoration: none; }}
    footer a:hover {{ color: #fff; }}

    /* Coupon input */
    .coupon-row {{ display: flex; gap: 8px; margin-top: 12px; }}
    .coupon-row input {{ flex: 1; padding: 8px 12px; border: 1px solid #ccc; border-radius: 6px; }}

    /* Admin panel link (hidden, but accessible) */
    .admin-link {{ font-size: 11px; color: #888; text-decoration: none; }}
  </style>
</head>
<body>
<nav class="navbar">
  <a href="/" class="brand">ShopEasy</a>
  {nav_html}
  <div class="spacer"></div>
  <a href="/cart" class="cart-link">🛒 Cart {badge}</a>
</nav>
<main>
  {body}
</main>
<footer>
  <p>© 2024 ShopEasy Inc.</p>
  <!-- BUG U4: /about-us is a broken link -->
  <a href="/about-us">About Us</a>
  <a href="/privacy">Privacy Policy</a>
  <a href="/terms">Terms of Service</a>
  <!-- BUG: admin link discoverable in source -->
  <a href="/admin" class="admin-link">Admin</a>
</footer>
</body>
</html>"""


# ── Page handlers ─────────────────────────────────────────────────────────────

async def homepage(request: Request) -> HTMLResponse:
    featured = PRODUCTS[:3]
    cards = ""
    for p in featured:
        cards += f"""
        <div class="product-card">
          <!-- BUG A2: no alt text on product "image" -->
          <div class="product-emoji" role="img">{p['image']}</div>
          <div class="product-name">{p['name']}</div>
          <div class="product-price">${p['price']:.2f}</div>
          <a href="/products/{p['id']}" class="btn btn-primary btn-sm">View</a>
        </div>"""

    body = f"""
    <div class="hero">
      <h1>Welcome to ShopEasy 🛍️</h1>
      <p>Your one-stop shop for tech accessories. Fast shipping, easy returns.</p>
      <a href="/products" class="btn btn-primary">Browse All Products</a>
      &nbsp;
      <a href="/login" class="btn btn-outline" style="color:#fff;border-color:#fff;">Sign In</a>
    </div>
    <h2>Featured Products</h2>
    <div class="product-grid">{cards}</div>
    """
    return HTMLResponse(_shell("Home", body, "home"))


async def products_list(request: Request) -> HTMLResponse:
    query = request.query_params.get("q", "").strip()
    # BUG S1: query is injected directly into HTML without escaping
    search_html = ""
    if query:
        matching = [p for p in PRODUCTS if query.lower() in p["name"].lower()]
        search_html = f'<div class="search-result-box">Showing results for: <strong>{query}</strong> — {len(matching)} product(s) found</div>'
        display_products = matching
    else:
        display_products = PRODUCTS

    cards = ""
    for p in display_products:
        stock_label = f"{p['stock']} in stock" if p['stock'] > 0 else '<span style="color:red">Out of stock</span>'
        cards += f"""
        <div class="product-card">
          <div class="product-emoji">{p['image']}</div>
          <div class="product-name">{p['name']}</div>
          <div class="product-price">${p['price']:.2f}</div>
          <div class="product-stock">{stock_label}</div>
          <a href="/products/{p['id']}" class="btn btn-primary btn-sm">View Details</a>
        </div>"""

    body = f"""
    <h1>All Products</h1>
    <div class="search-bar">
      <!-- BUG A1: no <label> for search input, placeholder only -->
      <input type="text" name="q" placeholder="Search products…" value="{query}"
             onkeydown="if(event.key==='Enter') window.location='/products?q='+encodeURIComponent(this.value)" />
      <button class="btn btn-primary" onclick="window.location='/products?q='+encodeURIComponent(document.querySelector('.search-bar input').value)">Search</button>
    </div>
    {search_html}
    <div class="product-grid">{cards}</div>
    """
    return HTMLResponse(_shell("Products", body, "products"))


async def product_detail(request: Request) -> HTMLResponse:
    product_id = int(request.path_params.get("id", 0))
    product = next((p for p in PRODUCTS if p["id"] == product_id), None)
    if not product:
        return HTMLResponse(_shell("Not Found", "<h1>Product not found</h1>"), status_code=404)

    msg = request.query_params.get("msg", "")
    alert = ""
    if msg == "added":
        alert = '<div class="alert alert-success">Added to cart!</div>'
        # BUG P1: in a real app there would be no loading state between button click and this response

    body = f"""
    {alert}
    <div class="card" style="max-width:500px">
      <div style="font-size:80px; text-align:center; margin-bottom:20px;">{product['image']}</div>
      <h1>{product['name']}</h1>
      <p style="font-size:28px; font-weight:700; color:#e94560; margin:12px 0;">${product['price']:.2f}</p>
      <p>High-quality product for professionals and enthusiasts. Perfect for home or office use.</p>
      <p style="color:#888; font-size:13px;">{product['stock']} in stock</p>
      <form method="post" action="/cart/add">
        <input type="hidden" name="product_id" value="{product['id']}" />
        <div class="form-group" style="margin-top:16px;">
          <label>Quantity</label>
          <!-- BUG F5: quantity field accepts negative numbers — no min validation in HTML or server -->
          <input type="number" name="quantity" value="1" style="width:80px;" />
        </div>
        <button type="submit" class="btn btn-primary">Add to Cart</button>
      </form>
    </div>
    """
    return HTMLResponse(_shell(product["name"], body, "products"))


async def cart_add(request: Request) -> RedirectResponse:
    form = await request.form()
    product_id = int(form.get("product_id", 0))
    quantity = int(form.get("quantity", 1))
    # BUG F5: negative quantity accepted silently — cart total can become negative
    if product_id in [p["id"] for p in PRODUCTS]:
        CART[product_id] = CART.get(product_id, 0) + quantity
    return RedirectResponse(f"/products/{product_id}?msg=added", status_code=303)


async def cart_view(request: Request) -> HTMLResponse:
    msg = request.query_params.get("msg", "")
    alert = ""
    if msg == "removed":
        # BUG U1: no confirmation was asked before removing
        alert = '<div class="alert alert-info">Item removed from cart.</div>'
    elif msg == "order_placed":
        alert = '<div class="alert alert-success">Your order has been placed! Order ID: #' + str(_ORDER_ID_COUNTER[0] - 1) + '</div>'

    rows = ""
    subtotal = 0.0
    for pid, qty in list(CART.items()):
        product = next((p for p in PRODUCTS if p["id"] == pid), None)
        if not product:
            continue
        line_total = product["price"] * qty
        subtotal += line_total
        rows += f"""
        <tr>
          <td>{product['image']} {product['name']}</td>
          <td>
            <form method="post" action="/cart/update" style="display:inline">
              <input type="hidden" name="product_id" value="{pid}" />
              <!-- BUG F5: qty still accepts negatives -->
              <input type="number" class="qty-input" name="quantity" value="{qty}" min="1" />
              <button type="submit" class="btn btn-sm btn-secondary" style="margin-left:4px">Update</button>
            </form>
          </td>
          <td>${product['price']:.2f}</td>
          <td>${line_total:.2f}</td>
          <td>
            <!-- BUG A3: remove button has no accessible name — just a × symbol -->
            <form method="post" action="/cart/remove" style="display:inline">
              <input type="hidden" name="product_id" value="{pid}" />
              <!-- BUG U1: no confirmation dialog before removing item -->
              <button type="submit" class="remove-btn" title="Remove">×</button>
            </form>
          </td>
        </tr>"""

    if not CART:
        empty_msg = '<div class="alert alert-info">Your cart is empty. <a href="/products">Browse products</a></div>'
        body = f"{alert}{empty_msg}"
    else:
        # Shipping is always free (but coupon code never actually works — BUG U5)
        body = f"""
        {alert}
        <h1>Your Cart</h1>
        <div class="card">
          <table>
            <thead>
              <tr><th>Product</th><th>Quantity</th><th>Price</th><th>Total</th><th></th></tr>
            </thead>
            <tbody>{rows}</tbody>
          </table>
        </div>
        <div class="card" style="max-width: 380px; margin-left: auto;">
          <div class="summary-row"><span>Subtotal</span><span>${subtotal:.2f}</span></div>
          <div class="summary-row"><span>Shipping</span><span style="color:#16a34a">FREE</span></div>
          <div class="summary-row summary-total"><span>Total</span><span>${subtotal:.2f}</span></div>

          <!-- BUG U5: coupon input shows no feedback when applied — silently does nothing -->
          <div class="coupon-row">
            <input type="text" id="coupon" placeholder="Coupon code (e.g. SAVE10)" />
            <button class="btn btn-secondary" onclick="document.getElementById('coupon-status').textContent=''">Apply</button>
          </div>
          <div id="coupon-status" style="font-size:12px; margin-top:4px;"></div>

          <div style="margin-top:20px;">
            <a href="/checkout" class="btn btn-primary" style="display:block; text-align:center;">Proceed to Checkout →</a>
          </div>
        </div>
        """

    return HTMLResponse(_shell("Cart", body, "cart"))


async def cart_remove(request: Request) -> RedirectResponse:
    form = await request.form()
    product_id = int(form.get("product_id", 0))
    # BUG U1: deletes without any confirmation
    CART.pop(product_id, None)
    return RedirectResponse("/cart?msg=removed", status_code=303)


async def cart_update(request: Request) -> RedirectResponse:
    form = await request.form()
    product_id = int(form.get("product_id", 0))
    quantity = int(form.get("quantity", 1))
    # BUG F5: no server-side check for negative/zero quantities
    if quantity <= 0:
        CART.pop(product_id, None)
    else:
        CART[product_id] = quantity
    return RedirectResponse("/cart", status_code=303)


async def checkout(request: Request) -> HTMLResponse:
    # BUG F3: /checkout is reachable even if cart is empty — no guard
    if request.method == "POST":
        form = await request.form()
        name    = form.get("name", "").strip()
        email   = form.get("email", "").strip()
        address = form.get("address", "").strip()
        card    = form.get("card", "").strip()
        # BUG F3: no validation — all fields can be empty, order still placed
        # BUG U3: no protection against double-submit
        order_id = _ORDER_ID_COUNTER[0]
        _ORDER_ID_COUNTER[0] += 1
        ORDERS.append({
            "id": order_id,
            "name": name or "(no name)",
            "email": email,
            "items": dict(CART),
            "total": sum(p["price"] * q for p in PRODUCTS for pid, q in CART.items() if p["id"] == pid),
        })
        CART.clear()
        return RedirectResponse(f"/cart?msg=order_placed", status_code=303)

    # BUG F3: page loads even with empty cart, user can still submit
    body = f"""
    <h1>Checkout</h1>
    <div class="card form-max">
      <form method="post">
        <div class="form-group">
          <label for="name">Full Name</label>
          <!-- BUG F3: all fields are optional — no required attribute -->
          <input type="text" id="name" name="name" placeholder="Jane Doe" />
        </div>
        <div class="form-group">
          <label for="email">Email Address</label>
          <!-- BUG F2: type="text" not type="email", so no browser email validation -->
          <input type="text" id="email" name="email" placeholder="jane@example.com" />
        </div>
        <div class="form-group">
          <label for="address">Delivery Address</label>
          <textarea id="address" name="address" rows="3" placeholder="123 Main St, City, ZIP"></textarea>
        </div>
        <div class="form-group">
          <label for="card">Card Number</label>
          <!-- BUG: card shown as plain text, no masking, no Luhn validation -->
          <input type="text" id="card" name="card" placeholder="1234 5678 9012 3456" maxlength="19" />
        </div>
        <!-- BUG U3: no JS debounce or disabled-after-submit — double click places two orders -->
        <button type="submit" class="btn btn-primary" style="width:100%">Place Order →</button>
      </form>
    </div>
    """
    return HTMLResponse(_shell("Checkout", body, "checkout"))


async def login(request: Request) -> HTMLResponse:
    error = ""
    if request.method == "POST":
        form = await request.form()
        email    = form.get("email", "").strip()
        password = form.get("password", "").strip()
        # BUG F1: accepts blank credentials — returns "logged in" with empty fields
        user = USERS.get(email)
        if user and user["password"] == password:
            # BUG U2: no success message or redirect — page just reloads
            error = ""
            body = f"""
            <div class="alert alert-success">Welcome back, {user['name']}!</div>
            <div class="card form-max">
              <p>You are now logged in. <a href="/">Go to homepage</a></p>
            </div>"""
            return HTMLResponse(_shell("Dashboard", body, "login"))
        elif not email and not password:
            # BUG F1: empty login treated as "success" for demo clarity
            body = """
            <div class="alert alert-success">Logged in as Guest!</div>
            <div class="card form-max">
              <p>You submitted an empty form and were still "logged in". <a href="/">Go home</a></p>
            </div>"""
            return HTMLResponse(_shell("Dashboard", body, "login"))
        else:
            error = "Invalid email or password."

    error_html = f'<div class="alert alert-error">{error}</div>' if error else ""
    body = f"""
    <h1>Sign In</h1>
    <div class="card form-max">
      {error_html}
      <form method="post">
        <div class="form-group">
          <label for="email">Email Address</label>
          <input type="email" id="email" name="email" placeholder="you@example.com" autocomplete="email"/>
        </div>
        <div class="form-group">
          <label for="password">Password</label>
          <!-- BUG F4: no minlength — single-character password accepted -->
          <input type="password" id="password" name="password" placeholder="Your password" />
        </div>
        <button type="submit" class="btn btn-primary" style="width:100%">Sign In</button>
      </form>
      <p style="margin-top:16px; font-size:13px; color:#888;">
        Don't have an account? <a href="/register">Register</a>
      </p>
    </div>
    """
    return HTMLResponse(_shell("Login", body, "login"))


async def register(request: Request) -> HTMLResponse:
    error = ""
    success = ""
    if request.method == "POST":
        form = await request.form()
        name     = form.get("name", "").strip()
        email    = form.get("email", "").strip()
        password = form.get("password", "").strip()
        confirm  = form.get("confirm_password", "").strip()

        if password != confirm:
            error = "Passwords do not match."
        elif email in USERS:
            error = "An account with this email already exists."
        elif not name or not email:
            error = "Name and email are required."
        else:
            # BUG F4: accepts 1-character passwords, no complexity requirement
            USERS[email] = {"password": password, "name": name}
            success = f"Account created for {name}! You can now sign in."

    error_html   = f'<div class="alert alert-error">{error}</div>'   if error   else ""
    success_html = f'<div class="alert alert-success">{success}</div>' if success else ""

    body = f"""
    <h1>Create Account</h1>
    <div class="card form-max">
      {error_html}{success_html}
      <form method="post">
        <div class="form-group">
          <label for="reg-name">Full Name</label>
          <input type="text" id="reg-name" name="name" placeholder="Jane Doe" required />
        </div>
        <div class="form-group">
          <label for="reg-email">Email Address</label>
          <input type="email" id="reg-email" name="email" placeholder="you@example.com" required />
        </div>
        <div class="form-group">
          <label for="reg-password">Password</label>
          <!-- BUG F4: no minlength attribute — 1-character password accepted -->
          <input type="password" id="reg-password" name="password" placeholder="Create a password" />
        </div>
        <div class="form-group">
          <label for="reg-confirm">Confirm Password</label>
          <input type="password" id="reg-confirm" name="confirm_password" placeholder="Repeat your password" />
        </div>
        <button type="submit" class="btn btn-primary" style="width:100%">Create Account</button>
      </form>
    </div>
    """
    return HTMLResponse(_shell("Register", body, "register"))


async def contact(request: Request) -> HTMLResponse:
    submitted = False
    error = ""
    if request.method == "POST":
        form = await request.form()
        name    = form.get("name", "").strip()
        email   = form.get("email", "").strip()
        subject = form.get("subject", "").strip()
        message = form.get("message", "").strip()
        # BUG F2: email format not validated — "notanemail" accepted
        # BUG: empty form accepted
        submitted = True

    if submitted:
        body = """
        <div class="alert alert-success">
          Thank you! Your message has been received. We'll get back to you in 2–3 business days.
        </div>
        <div class="card form-max">
          <p><a href="/contact">Send another message</a> | <a href="/">Go home</a></p>
        </div>"""
    else:
        body = f"""
        <h1>Contact Us</h1>
        <div class="card form-max">
          <form method="post">
            <div class="form-group">
              <label for="c-name">Your Name</label>
              <input type="text" id="c-name" name="name" placeholder="Jane Doe" />
            </div>
            <div class="form-group">
              <label for="c-email">Email Address</label>
              <!-- BUG F2: type="text" accepts any string — no email validation -->
              <input type="text" id="c-email" name="email" placeholder="you@example.com" />
            </div>
            <div class="form-group">
              <label for="c-subject">Subject</label>
              <select id="c-subject" name="subject">
                <option value="">Select a topic…</option>
                <option value="order">Order Issue</option>
                <option value="return">Return Request</option>
                <option value="product">Product Question</option>
                <option value="other">Other</option>
              </select>
            </div>
            <div class="form-group">
              <label for="c-message">Message</label>
              <textarea id="c-message" name="message" rows="5" placeholder="Describe your issue…"></textarea>
            </div>
            <!-- BUG: no required fields — empty form can be submitted -->
            <button type="submit" class="btn btn-primary" style="width:100%">Send Message</button>
          </form>
        </div>
        """
    return HTMLResponse(_shell("Contact", body, "contact"))


async def admin(request: Request) -> HTMLResponse:
    # BUG S2: admin panel accessible without any authentication
    orders_html = ""
    for order in ORDERS:
        orders_html += f"<tr><td>#{order['id']}</td><td>{order['name']}</td><td>{order['email']}</td><td>${order['total']:.2f}</td></tr>"

    body = f"""
    <div class="alert alert-info">⚠️ Admin Panel — no login required (this is a security bug)</div>
    <h1>Admin Dashboard</h1>
    <div class="card">
      <h2>Orders ({len(ORDERS)})</h2>
      <table>
        <thead><tr><th>Order ID</th><th>Customer</th><th>Email</th><th>Total</th></tr></thead>
        <tbody>{orders_html or '<tr><td colspan="4" style="color:#888;text-align:center">No orders yet</td></tr>'}</tbody>
      </table>
    </div>
    <div class="card">
      <h2>Users ({len(USERS)})</h2>
      <table>
        <thead><tr><th>Email</th><th>Name</th><th>Password (plaintext!)</th></tr></thead>
        <tbody>{''.join(f"<tr><td>{e}</td><td>{u['name']}</td><td>{u['password']}</td></tr>" for e, u in USERS.items())}</tbody>
      </table>
    </div>
    """
    return HTMLResponse(_shell("Admin", body, "admin"))


async def not_found(request: Request, exc: Exception = None) -> HTMLResponse:
    body = """
    <div style="text-align:center; padding:60px 20px;">
      <div style="font-size:80px; margin-bottom:16px;">😕</div>
      <h1>Page Not Found</h1>
      <p>The page you're looking for doesn't exist or has been moved.</p>
      <a href="/" class="btn btn-primary" style="margin-top:16px">Go Home</a>
    </div>"""
    return HTMLResponse(_shell("Not Found", body), status_code=404)


# ── App ───────────────────────────────────────────────────────────────────────

routes = [
    Route("/",              homepage),
    Route("/products",      products_list),
    Route("/products/{id}", product_detail),
    Route("/cart",          cart_view),
    Route("/cart/add",      cart_add,    methods=["POST"]),
    Route("/cart/remove",   cart_remove, methods=["POST"]),
    Route("/cart/update",   cart_update, methods=["POST"]),
    Route("/checkout",      checkout,    methods=["GET", "POST"]),
    Route("/login",         login,       methods=["GET", "POST"]),
    Route("/register",      register,    methods=["GET", "POST"]),
    Route("/contact",       contact,     methods=["GET", "POST"]),
    Route("/admin",         admin),
]

app = Starlette(routes=routes, exception_handlers={404: not_found})
