import click
import os
from decimal import Decimal, InvalidOperation
from datetime import datetime, date, timedelta, timezone
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, abort
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError, DataError
from dotenv import load_dotenv
from models import db, User, Category, Product, Customer, Sale, SaleItem, Payment, InventoryTransaction

load_dotenv()
app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "replace-this-local-secret-before-use")
app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DATABASE_URL", "postgresql+psycopg://postgres:CHANGE_ME@localhost:5432/joyo_store_new")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"pool_pre_ping": True}
db.init_app(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "Please log in to access the store system."

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapped(*args, **kwargs):
        if current_user.role != "Admin":
            abort(403)
        return fn(*args, **kwargs)
    return wrapped


MAX_MONEY = Decimal("999999.99")    # products.unitcost / unitprice are NUMERIC(8,2)
MAX_TOTAL = Decimal("99999999.99")  # payments.amount and sales.totalamount are NUMERIC(10,2)
MAX_QTY = 1000000                   # far below the INTEGER limit of ~2.1 billion
PH_TZ = timezone(timedelta(hours=8))   # Philippine time, UTC+8, no daylight saving


def ph_today():
    """Today's date in the Philippines."""
    return datetime.now(PH_TZ).date()


def ph_day_start_utc(d):
    """Midnight of Philippine date d, as a naive UTC datetime (how saledate is stored)."""
    return datetime(d.year, d.month, d.day) - timedelta(hours=8)


def money(value):
    """Safe for display/calculation: never raises, treats bad values as 0.00."""
    try:
        d = Decimal(str(value))
        if not d.is_finite():          # blocks nan, inf, -inf
            return Decimal("0.00")
        return d.quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0.00")


def parse_money(value, label="Amount", maximum=MAX_MONEY):
    """Strict parser for form input. Raises ValueError with a friendly message."""
    try:
        d = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{label} must be a valid number.")
    if not d.is_finite():
        raise ValueError(f"{label} must be a valid number.")
    if d < 0 or d > maximum:
        raise ValueError(f"{label} must be between 0 and {maximum:,.2f}.")
    return d.quantize(Decimal("0.01"))


def parse_qty(value, label="Quantity", minimum=0):
    """Strict whole-number parser with a sensible range."""
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a whole number.")
    if n < minimum or n > MAX_QTY:
        raise ValueError(f"{label} must be between {minimum} and {MAX_QTY:,}.")
    return n

def customer_balance(customer_id):
    credit_total = db.session.query(func.coalesce(func.sum(Sale.totalamount), 0)).filter(
        Sale.customerid == customer_id, Sale.paymenttype == "Credit"
    ).scalar()
    paid_total = db.session.query(func.coalesce(func.sum(Payment.amount), 0)).filter(
        Payment.customerid == customer_id
    ).scalar()
    return money(credit_total) - money(paid_total)


@app.template_filter("currency")
def currency(value):
    return f"₱{money(value):,.2f}"

@app.template_filter("phtime")
def phtime(value):
    """Convert a stored UTC datetime to Philippine time for display."""
    if value is None:
        return ""
    return value.replace(tzinfo=timezone.utc).astimezone(PH_TZ)


@app.cli.command("init-db")
def init_db_command():
    """Create tables and an initial admin only if one doesn't already exist."""
    db.create_all()
    admin = User.query.filter_by(username="admin").first()
    if not admin:
        admin = User(fullname="Store Owner / Administrator", username="admin", role="Admin")
        admin.set_password(os.getenv("INITIAL_ADMIN_PASSWORD", "ChangeMe123!"))
        db.session.add(admin)
        db.session.commit()
        print("Database tables created. Initial admin: admin / ChangeMe123! (change it after login).")
    else:
        print("Database tables checked. Existing admin account was not changed.")


@app.cli.command("seed")
@click.option("--reset", is_flag=True, help="Delete existing store data (keeps the admin account) and seed again.")
def seed_command(reset):
    """Fill the database with realistic sample data for the defense."""
    db.create_all()
    if reset:
        for model in (Payment, SaleItem, Sale, InventoryTransaction, Product, Category, Customer):
            db.session.query(model).delete()
        db.session.query(User).filter(User.username != "admin").delete()
        db.session.commit()
    elif Product.query.count() or Sale.query.count():
        print("The database already has data. Run: flask --app app seed --reset")
        return

    # ---- users (replace the names with the ones in your paper's Users table) ----
    admin = User.query.filter_by(username="admin").first()
    if not admin:
        admin = User(fullname="Store Owner / Administrator", username="admin", role="Admin")
        admin.set_password(os.getenv("INITIAL_ADMIN_PASSWORD", "ChangeMe123!"))
        db.session.add(admin)
    users = {"admin": admin}
    for fullname, username in (("Maria Santos", "maria"), ("Jose Reyes", "jose")):
        u = User.query.filter_by(username=username).first()
        if not u:
            u = User(fullname=fullname, username=username, role="Attendant")
            u.set_password(os.getenv("SEED_PASSWORD", "Attendant123!"))
            db.session.add(u)
        users[username] = u

    # ---- categories (the last one stays empty so it can be deleted in the demo) ----
    cats = {}
    for name in ("Beverages", "Canned Goods", "Noodles & Pasta", "Rice & Staples",
                 "Snacks", "Toiletries & Household", "School Supplies"):
        cats[name] = Category(categoryname=name)
        db.session.add(cats[name])

    # ---- customers ----
    custs = {
        "nena": Customer(customername="Aling Nena", contactno="09171234567", address="Purok 3, Barangay Carmen"),
        "tonyo": Customer(customername="Mang Tonyo", contactno="09281234567", address="Purok 5, Barangay Carmen"),
        "ben": Customer(customername="Ben Cruz", contactno="09391234567", address="Purok 1, Barangay Carmen"),
    }
    db.session.add_all(custs.values())
    db.session.flush()   # assigns category and customer ids before they are used below

    # ---- products: key, name, category, cost, price, FINAL stock, reorder level ----
    P = [
        ("coke", "Coca-Cola 1.5L", "Beverages", "62", "75", 4, 10),                     # low
        ("water", "Bottled Water 500ml", "Beverages", "8", "12", 60, 20),
        ("coffee", "Instant Coffee Sachet", "Beverages", "2.50", "4", 15, 30),          # low
        ("sardines", "Sardines 155g", "Canned Goods", "21", "27", 0, 12),               # zero stock
        ("beef", "Corned Beef 150g", "Canned Goods", "38", "48", 5, 10),                # low
        ("noodles", "Instant Noodles Pack", "Noodles & Pasta", "9", "13", 80, 30),
        ("rice", "Rice 1kg", "Rice & Staples", "48", "56", 40, 25),
        ("oil", "Cooking Oil 1L", "Rice & Staples", "95", "110", 9, 10),                # low
        ("chips", "Potato Chips 60g", "Snacks", "14", "20", 35, 15),
        ("soap", "Bath Soap", "Toiletries & Household", "22", "30", 25, 10),
        ("detergent", "Laundry Powder Sachet", "Toiletries & Household", "8", "11", 50, 20),
    ]
    prod, final = {}, {}
    for key, name, cat, cost, price, stock, reorder in P:
        prod[key] = Product(productname=name, categoryid=cats[cat].categoryid, unitcost=Decimal(cost),
                            unitprice=Decimal(price), stock=0, reorderlevel=reorder)
        final[key] = stock
        db.session.add(prod[key])
    db.session.flush()   # assigns the ids

    # ---- activity: (days ago, ...) ----
    DELIVERIES = [   # Stock In
        (100, "maria", {"coke": 6, "water": 24, "coffee": 12, "sardines": 6, "beef": 6, "noodles": 48,
                        "rice": 24, "oil": 6, "chips": 24, "soap": 12, "detergent": 24}),
        (85, "jose", {"water": 24, "noodles": 24, "rice": 12}),
    ]
    ADJUSTMENTS = [  # (days ago, product, change, remark)
        (20, "water", -2, "Damaged bottles"),
        (15, "chips", -3, "Expired"),
        (10, "noodles", -2, "Damaged packs"),
    ]
    SALES = [        # (days ago, user, payment type, customer, [(product, qty), ...])
        (75, "maria", "Cash", None, [("noodles", 6), ("chips", 3), ("water", 4)]),
        (62, "jose", "Credit", "nena", [("rice", 5), ("oil", 1), ("sardines", 4)]),
        (50, "maria", "Cash", None, [("coke", 2), ("chips", 2)]),
        (40, "jose", "Credit", "tonyo", [("rice", 3), ("noodles", 6), ("soap", 2)]),
        (33, "maria", "Cash", None, [("water", 6), ("coffee", 10), ("detergent", 4)]),
        (25, "jose", "Credit", "nena", [("beef", 3), ("sardines", 4), ("noodles", 8)]),
        (18, "maria", "Cash", None, [("coke", 3), ("chips", 4), ("soap", 2)]),
        (12, "jose", "Credit", "tonyo", [("oil", 2), ("rice", 4), ("beef", 2)]),
        (6, "maria", "Cash", "ben", [("noodles", 10), ("water", 6), ("sardines", 4)]),
        (2, "jose", "Credit", "nena", [("coke", 2), ("oil", 1), ("coffee", 12)]),
        (1, "maria", "Cash", None, [("chips", 5), ("detergent", 6), ("rice", 3)]),
        (0, "jose", "Cash", "ben", [("water", 8), ("soap", 3), ("coke", 1)]),
        (0, "maria", "Credit", "nena", [("noodles", 6), ("rice", 2), ("beef", 2)]),
    ]
    PAYMENTS = [     # (days ago, user, customer, "half" | "all" | fixed amount)
        (30, "maria", "nena", "half"),
        (30, "maria", "tonyo", "all"),
        (8, "jose", "tonyo", "all"),
        (5, "jose", "nena", "150"),
    ]

    # opening stock is worked out so that the stock ends at the FINAL values above
    sold = {k: 0 for k in prod}
    for _, _, _, _, items in SALES:
        for k, q in items:
            sold[k] += q
    received = {k: 0 for k in prod}
    for _, _, d in DELIVERIES:
        for k, q in d.items():
            received[k] += q
    adjusted = {k: 0 for k in prod}
    for _, k, q, _ in ADJUSTMENTS:
        adjusted[k] += q

    events = []
    for k in prod:
        opening = final[k] + sold[k] - received[k] - adjusted[k]
        if opening < 0:
            raise click.ClickException(f"Seed data problem: opening stock for {k} would be negative.")
        if opening:
            events.append((120, "stockin", ("admin", k, opening, "Opening stock")))
    for d, user, items in DELIVERIES:
        for k, q in items.items():
            events.append((d, "stockin", (user, k, q, "Supplier delivery")))
    for d, k, q, remark in ADJUSTMENTS:
        events.append((d, "adjust", (k, q, remark)))
    for d, user, ptype, cust, items in SALES:
        events.append((d, "sale", (user, ptype, cust, items)))
    for d, user, cust, mode in PAYMENTS:
        events.append((d, "pay", (user, cust, mode)))
    events.sort(key=lambda e: -e[0])   # oldest first; same-day events keep their order

    now = datetime.utcnow()
    credit, paid = {}, {}
    for i, (d, kind, data) in enumerate(events):
        when = now - timedelta(days=d, minutes=len(events) - i)
        if kind == "stockin":
            user, k, q, remark = data
            prod[k].stock += q
            db.session.add(InventoryTransaction(productid=prod[k].productid, userid=users[user].userid,
                transactiontype="Stock In", quantitychange=q, transactiondate=when, remarks=remark))
        elif kind == "adjust":
            k, q, remark = data
            prod[k].stock += q
            db.session.add(InventoryTransaction(productid=prod[k].productid, userid=admin.userid,
                transactiontype="Adjustment", quantitychange=q, transactiondate=when, remarks=remark))
        elif kind == "sale":
            user, ptype, cust, items = data
            total = Decimal("0.00")
            for k, q in items:
                if prod[k].stock < q:
                    raise click.ClickException(f"Seed data problem: not enough {k} stock for a sale.")
                total += money(prod[k].unitprice * q)
            cid = custs[cust].customerid if cust else None
            sale = Sale(saledate=when, paymenttype=ptype, totalamount=total, customerid=cid,
                        userid=users[user].userid)
            db.session.add(sale)
            db.session.flush()
            for k, q in items:
                prod[k].stock -= q
                db.session.add(SaleItem(saleid=sale.saleid, productid=prod[k].productid, quantity=q,
                                        unitprice=prod[k].unitprice, unitcost=prod[k].unitcost))
                db.session.add(InventoryTransaction(productid=prod[k].productid, userid=users[user].userid,
                    transactiontype="Sale", quantitychange=-q, transactiondate=when, remarks=f"Sale #{sale.saleid}"))
            if ptype == "Credit":
                credit[cust] = credit.get(cust, Decimal("0.00")) + total
        elif kind == "pay":
            user, cust, mode = data
            balance = credit.get(cust, Decimal("0.00")) - paid.get(cust, Decimal("0.00"))
            amount = balance if mode == "all" else (balance / 2).quantize(Decimal("0.01")) if mode == "half" else Decimal(mode)
            if amount <= 0 or amount > balance:
                raise click.ClickException(f"Seed data problem: payment for {cust} exceeds the balance.")
            db.session.add(Payment(customerid=custs[cust].customerid, paymentdate=when, amount=amount,
                                   userid=users[user].userid))
            paid[cust] = paid.get(cust, Decimal("0.00")) + amount

    for k in prod:
        if prod[k].stock != final[k]:
            raise click.ClickException(f"Seed data problem: {k} ended with stock {prod[k].stock}, expected {final[k]}.")
    db.session.commit()
    print(f"Seeded {len(P)} products, {len(cats)} categories, {len(custs)} customers, "
          f"{len(SALES)} sales and {len(PAYMENTS)} payments.")
    print("Attendant logins: maria / jose, password Attendant123! (set SEED_PASSWORD in .env to change it).")

@app.route("/")
def index():
    return redirect(url_for("dashboard" if current_user.is_authenticated else "login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user)
            return redirect(url_for("dashboard"))
        flash("Invalid username or password.", "error")
    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    day_start = ph_day_start_utc(ph_today())
    today_total = db.session.query(func.coalesce(func.sum(Sale.totalamount), 0)).filter(
        Sale.saledate >= day_start, Sale.saledate < day_start + timedelta(days=1)
    ).scalar()
    products_count = Product.query.count()
    customers_count = Customer.query.count()
    low_stock = Product.query.filter(Product.stock <= Product.reorderlevel, Product.is_active.is_(True)).order_by(Product.stock).limit(8).all()
    recent_sales = Sale.query.order_by(Sale.saledate.desc()).limit(8).all()
    total_credit = db.session.query(func.coalesce(func.sum(Sale.totalamount), 0)).filter(Sale.paymenttype == "Credit").scalar()
    total_payments = db.session.query(func.coalesce(func.sum(Payment.amount), 0)).scalar()
    return render_template("dashboard.html", today_total=today_total, products_count=products_count,
                           customers_count=customers_count, low_stock=low_stock, recent_sales=recent_sales,
                           total_outstanding=money(total_credit)-money(total_payments))


@app.route("/products", methods=["GET", "POST"])
@login_required
def products():
    if request.method == "POST":
        try:
            name = request.form.get("productname", "").strip()
            if not name or len(name) > 80:   # use the real length from models.py
                raise ValueError("Product name must be 1-80 characters.")
            categoryid = parse_qty(request.form.get("categoryid", ""), "Category", minimum=1)
            cost = parse_money(request.form.get("unitcost"), "Unit cost")
            price = parse_money(request.form.get("unitprice"), "Unit price")
            if price <= 0:
                raise ValueError("Unit price must be greater than zero.")
            stock = parse_qty(request.form.get("stock", "0"), "Stock")
            reorder = parse_qty(request.form.get("reorderlevel", "5"), "Reorder level")
            product = Product(productname=name, categoryid=categoryid, unitcost=cost, unitprice=price, stock=stock, reorderlevel=reorder)
            db.session.add(product)
            db.session.flush()
            if stock:
                db.session.add(InventoryTransaction(productid=product.productid, userid=current_user.userid,
                    transactiontype="Stock In", quantitychange=stock, remarks="Opening stock"))
            db.session.commit()
            flash("Product added.", "success")
            return redirect(url_for("products"))
        except ValueError as e:
            db.session.rollback(); flash(str(e), "error")
        except (TypeError, IntegrityError, DataError):
            db.session.rollback(); flash("Could not save product. Check the values and category.", "error")
    category_list = Category.query.order_by(Category.categoryname).all()
    product_list = Product.query.order_by(Product.is_active.desc(), Product.productname).all()
    return render_template("products.html", categories=category_list, products=product_list)


@app.post("/products/<int:product_id>/update")
@login_required
def update_product(product_id):
    p = db.get_or_404(Product, product_id)
    try:
        name = request.form.get("productname", "").strip()
        if not name or len(name) > 80:
            raise ValueError("Product name must be 1-80 characters.")
        p.productname = name
        p.categoryid = parse_qty(request.form.get("categoryid", ""), "Category", minimum=1)
        p.unitcost = parse_money(request.form.get("unitcost"), "Unit cost")
        p.unitprice = parse_money(request.form.get("unitprice"), "Unit price")
        if p.unitprice <= 0:
            raise ValueError("Unit price must be greater than zero.")
        p.reorderlevel = parse_qty(request.form.get("reorderlevel", "5"), "Reorder level")
        db.session.commit(); flash("Product updated.", "success")
    except ValueError as e:
        db.session.rollback(); flash(str(e), "error")
    except (TypeError, IntegrityError, DataError):
        db.session.rollback(); flash("Could not update product. Check the values.", "error")
    return redirect(url_for("products"))


@app.post("/products/<int:product_id>/delete")
@admin_required
def delete_product(product_id):
    p = db.get_or_404(Product, product_id)
    if p.sale_items or p.inventory_transactions:
        p.is_active = False
        db.session.commit()
        flash("This product has transaction history, so it was deactivated and hidden from the POS instead of deleted.", "success")
    else:
        db.session.delete(p); db.session.commit(); flash("Product deleted.", "success")
    return redirect(url_for("products"))


@app.post("/products/<int:product_id>/reactivate")
@admin_required
def reactivate_product(product_id):
    p = db.get_or_404(Product, product_id)
    p.is_active = True
    db.session.commit()
    flash("Product reactivated.", "success")
    return redirect(url_for("products"))


@app.route("/categories", methods=["GET", "POST"])
@admin_required
def categories():
    if request.method == "POST":
        name = request.form.get("categoryname", "").strip()
        if not name or len(name) > 40:
            flash("Category name must be 1-40 characters.", "error")
        else:
            db.session.add(Category(categoryname=name))
            try: db.session.commit(); flash("Category added.", "success")
            except IntegrityError: db.session.rollback(); flash("Category already exists.", "error")
        return redirect(url_for("categories"))
    return render_template("categories.html", categories=Category.query.order_by(Category.categoryname).all())


@app.post("/categories/<int:category_id>/delete")
@admin_required
def delete_category(category_id):
    c = db.get_or_404(Category, category_id)
    if c.products: flash("Cannot delete a category that contains products.", "error")
    else: db.session.delete(c); db.session.commit(); flash("Category deleted.", "success")
    return redirect(url_for("categories"))


@app.route("/customers", methods=["GET", "POST"])
@login_required
def customers():
    if request.method == "POST":
        name = request.form.get("customername", "").strip()
        contact = request.form.get("contactno", "").strip()
        address = request.form.get("address", "").strip()
        error = None
        if not name or len(name) > 80:
            error = "Customer name must be 1-80 characters."
        elif len(contact) > 15:
            error = "Contact number must be at most 15 characters."
        elif len(address) > 150:
            error = "Address must be at most 150 characters."
        if error:
            flash(error, "error")      # no redirect: the error shows on this same page
        else:
            db.session.add(Customer(customername=name, contactno=contact or None, address=address or None))
            db.session.commit(); flash("Customer added.", "success")
            return redirect(url_for("customers"))
    customer_list = Customer.query.order_by(Customer.customername).all()
    balances = {c.customerid: customer_balance(c.customerid) for c in customer_list}
    return render_template("customers.html", customers=customer_list, balances=balances)


@app.route("/customers/<int:customer_id>", methods=["GET", "POST"])
@login_required
def customer_account(customer_id):
    customer = db.get_or_404(Customer, customer_id)
    if request.method == "POST":
        try:
            amount = parse_money(request.form.get("amount"), "Payment", maximum=MAX_TOTAL)
        except ValueError as e:
            flash(str(e), "error")
            return redirect(url_for("customer_account", customer_id=customer_id))
        balance = customer_balance(customer.customerid)
        if amount <= 0 or amount > balance:
            flash(f"Payment must be greater than zero and no more than the outstanding balance ({balance:,.2f}).", "error")
        else:
            db.session.add(Payment(customerid=customer.customerid, amount=amount, userid=current_user.userid))
            db.session.commit(); flash("Customer payment recorded.", "success")
        return redirect(url_for("customer_account", customer_id=customer_id))
    credit_sales = Sale.query.filter_by(customerid=customer_id, paymenttype="Credit").order_by(Sale.saledate.desc()).all()
    payments = Payment.query.filter_by(customerid=customer_id).order_by(Payment.paymentdate.desc()).all()
    return render_template("customer_account.html", customer=customer, balance=customer_balance(customer_id),
                          credit_sales=credit_sales, payments=payments)


@app.route("/sales")
@login_required
def sales():
    sale_list = Sale.query.order_by(Sale.saledate.desc()).limit(300).all()
    return render_template("sales.html", sales=sale_list)


@app.route("/sales/new", methods=["GET", "POST"])
@login_required
def new_sale():
    product_list = Product.query.filter(Product.stock > 0, Product.is_active.is_(True)).order_by(Product.productname).all()
    customer_list = Customer.query.order_by(Customer.customername).all()
    if request.method == "POST":
        paymenttype = request.form.get("paymenttype")
        customerid_raw = request.form.get("customerid", "").strip()
        try:
            customerid = int(customerid_raw) if customerid_raw else None
        except ValueError:
            flash("Choose a valid customer.", "error")
            return render_template("new_sale.html", products=product_list, customers=customer_list)
        if paymenttype not in ("Cash", "Credit") or (paymenttype == "Credit" and not customerid):
            flash("Credit sales require a customer. Choose Cash or Credit.", "error")
            return render_template("new_sale.html", products=product_list, customers=customer_list)
        raw_ids = request.form.getlist("productid")
        raw_qtys = request.form.getlist("quantity")
        grouped = {}
        try:
            for raw_id, raw_qty in zip(raw_ids, raw_qtys):
                if not raw_id or not raw_qty: continue
                pid, qty = int(raw_id), int(raw_qty)
                if qty <= 0 or qty > MAX_QTY: raise ValueError("Quantity must be between 1 and 1,000,000.")
                grouped[pid] = grouped.get(pid, 0) + qty
            if not grouped: raise ValueError
            if customerid and not db.session.get(Customer, customerid): raise ValueError
            items = []
            total = Decimal("0.00")
            for pid, qty in grouped.items():
                product = db.session.get(Product, pid)
                if not product or not product.is_active: raise ValueError("Selected product is not available.")
                if product.stock < qty: raise ValueError(f"Not enough stock for {product.productname}.")
                subtotal = money(product.unitprice * qty); total += subtotal
                items.append((product, qty))
            if total > MAX_TOTAL: raise ValueError("Sale total is too large.")
            sale = Sale(paymenttype=paymenttype, totalamount=money(total), customerid=customerid if paymenttype == "Credit" else customerid,
                        userid=current_user.userid)
            db.session.add(sale); db.session.flush()
            for product, qty in items:
                product.stock -= qty
                db.session.add(SaleItem(saleid=sale.saleid, productid=product.productid, quantity=qty,
                                        unitprice=product.unitprice, unitcost=product.unitcost))
                db.session.add(InventoryTransaction(productid=product.productid, userid=current_user.userid,
                    transactiontype="Sale", quantitychange=-qty, remarks=f"Sale #{sale.saleid}"))
            db.session.commit(); flash(f"Sale #{sale.saleid} recorded.", "success")
            return redirect(url_for("sales"))
        except ValueError as e:
            db.session.rollback(); flash(str(e) or "Enter valid products and quantities.", "error")
        except Exception:
            db.session.rollback(); flash("Sale could not be saved. Check product stock and customer selection.", "error")
    return render_template("new_sale.html", products=product_list, customers=customer_list)


@app.route("/inventory", methods=["GET", "POST"])
@login_required
def inventory():
    if request.method == "POST":
        try:
            productid = parse_qty(request.form.get("productid", ""), "Product", minimum=1)
            quantity = parse_qty(request.form.get("quantity", ""), "Quantity", minimum=1)
            kind = request.form.get("transactiontype")
            product = db.get_or_404(Product, productid)
            if kind not in ("Stock In", "Adjustment"):
                raise ValueError("Choose a valid transaction type.")
            if kind == "Stock In":
                change = quantity
            else:
                direction = request.form.get("direction")
                change = quantity if direction == "increase" else -quantity if direction == "decrease" else 0
            if change == 0:
                raise ValueError("Choose increase or decrease.")
            remarks = request.form.get("remarks", "").strip()
            if len(remarks) > 150:
                raise ValueError("Remarks must be at most 150 characters.")
            if product.stock + change < 0:
                raise ValueError("Stock cannot become negative.")
            if product.stock + change > MAX_QTY:
                raise ValueError(f"Stock cannot exceed {MAX_QTY:,}.")
            product.stock += change
            db.session.add(InventoryTransaction(productid=productid, userid=current_user.userid,
                transactiontype=kind, quantitychange=change, remarks=remarks or None))
            db.session.commit(); flash("Inventory updated.", "success")
        except ValueError as e:
            db.session.rollback(); flash(str(e), "error")
        except (TypeError, DataError):
            db.session.rollback(); flash("Could not update inventory. Check the values.", "error")
        return redirect(url_for("inventory"))
    products_list = Product.query.order_by(Product.productname).all()
    movements = InventoryTransaction.query.order_by(InventoryTransaction.transactiondate.desc()).limit(100).all()
    return render_template("inventory.html", products=products_list, movements=movements)


@app.route("/reports")
@login_required
def reports():
    period = request.args.get("period", "month")
    today = ph_today()
    if period == "today": start = today
    elif period == "year": start = date(today.year, 1, 1)
    else: period = "month"; start = date(today.year, today.month, 1)
    sales_rows = Sale.query.filter(Sale.saledate >= ph_day_start_utc(start)).order_by(Sale.saledate.desc()).all()
    revenue = sum((money(s.totalamount) for s in sales_rows), Decimal("0.00"))
    cogs = sum((money(item.unitcost * item.quantity) for s in sales_rows for item in s.items), Decimal("0.00"))
    return render_template("reports.html", period=period, sales=sales_rows, revenue=revenue, cogs=cogs,
                          gross_profit=revenue-cogs)


@app.route("/users", methods=["GET", "POST"])
@admin_required
def users():
    if request.method == "POST":
        fullname = request.form.get("fullname", "").strip()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        role = request.form.get("role", "Attendant")
        if not fullname or len(fullname) > 80:
            flash("Full name must be 1-80 characters.", "error")
        elif not username or len(username) > 50:
            flash("Username must be 1-50 characters.", "error")
        elif len(password) < 8 or len(password) > 128:
            flash("Password must be 8-128 characters.", "error")
        elif role not in ("Admin", "Attendant"):
            flash("Choose a valid role.", "error")
        else:
            user = User(fullname=fullname, username=username, role=role)
            user.set_password(password)
            db.session.add(user)
            try:
                db.session.commit()
                flash("User account created.", "success")
            except IntegrityError:
                db.session.rollback()
                flash("That username already exists.", "error")
        return redirect(url_for("users"))
    return render_template("users.html", users=User.query.order_by(User.fullname).all())


@app.post("/users/<int:user_id>/reset-password")
@admin_required
def reset_password(user_id):
    user = db.get_or_404(User, user_id)
    password = request.form.get("password", "")
    if len(password) < 8: flash("Password must be at least 8 characters.", "error")
    else: user.set_password(password); db.session.commit(); flash("Password updated.", "success")
    return redirect(url_for("users"))


@app.errorhandler(403)
def forbidden(_):
    return render_template("error.html", code=403, message="You do not have permission to access this page."), 403


@app.errorhandler(404)
def not_found(_):
    return render_template("error.html", code=404, message="The requested page or record was not found."), 404


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
