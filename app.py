
from flask import Flask, render_template, request, redirect, url_for, session, flash
from database import get_db_connection
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps

app = Flask(__name__)
app.secret_key = "change-this-secret-key"


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session or session.get("role") != "admin":
            flash("Admin access required.")
            return redirect(url_for("index"))
        return f(*args, **kwargs)
    return decorated


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]

        if not name or not email or len(password) < 8:
            flash("Enter valid details. Password must be at least 8 characters.")
            return redirect(url_for("register"))

        db = get_db_connection()
        cursor = db.cursor()

        try:
            hashed_password = generate_password_hash(password)

            cursor.execute(
                "INSERT INTO users (name, email, password) VALUES (%s, %s, %s)",
                (name, email, hashed_password)
            )
            db.commit()
            flash("Registration successful! Please login.")

            return redirect(url_for("login"))

        except Exception:
            db.rollback()
            flash("Email already exists or registration failed.")

        finally:
            cursor.close()
            db.close()

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]

        db = get_db_connection()
        cursor = db.cursor(dictionary=True)

        try:
            cursor.execute(
                "SELECT * FROM users WHERE email = %s", (email,)
            )
            user = cursor.fetchone()

            if user and check_password_hash(user["password"], password):
                session["user_id"] = user["id"]
                session["name"] = user["name"]
                session["role"] = user["role"]

                return redirect(url_for("admin" if user["role"] == "admin" else "products"))

            flash("Invalid email or password.")

        finally:
            cursor.close()
            db.close()

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/products")
def products():
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)

    cursor.execute("SELECT * FROM products ORDER BY id DESC")
    product_list = cursor.fetchall()

    cursor.close()
    db.close()

    return render_template("products.html", products=product_list)


@app.route("/add-to-cart/<int:product_id>")
@login_required
def add_to_cart(product_id):
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)

    cursor.execute(
        "SELECT id, name, price, stock FROM products WHERE id = %s",
        (product_id,)
    )
    product = cursor.fetchone()

    cursor.close()
    db.close()

    if not product or product["stock"] <= 0:
        flash("Product is unavailable.")
        return redirect(url_for("products"))

    cart = session.get("cart", {})
    key = str(product_id)
    current_quantity = cart.get(key, 0)

    if current_quantity >= product["stock"]:
        flash("No more stock available.")
    else:
        cart[key] = current_quantity + 1
        session["cart"] = cart
        flash("Product added to cart.")

    return redirect(url_for("products"))


@app.route("/cart")
@login_required
def cart():
    cart_items = []
    total = 0

    db = get_db_connection()
    cursor = db.cursor(dictionary=True)

    for product_id, quantity in session.get("cart", {}).items():
        cursor.execute(
            "SELECT * FROM products WHERE id = %s",
            (int(product_id),)
        )
        product = cursor.fetchone()

        if product:
            subtotal = float(product["price"]) * quantity
            product["quantity"] = quantity
            product["subtotal"] = subtotal
            cart_items.append(product)
            total += subtotal

    cursor.close()
    db.close()

    return render_template("cart.html", items=cart_items, total=total)


@app.route("/remove-from-cart/<int:product_id>")
@login_required
def remove_from_cart(product_id):
    cart = session.get("cart", {})
    cart.pop(str(product_id), None)
    session["cart"] = cart
    return redirect(url_for("cart"))


@app.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    cart_items = []
    total = 0

    db = get_db_connection()
    cursor = db.cursor(dictionary=True)

    for product_id, quantity in session.get("cart", {}).items():
        cursor.execute(
            "SELECT * FROM products WHERE id = %s",
            (int(product_id),)
        )
        product = cursor.fetchone()

        if not product or product["stock"] < quantity:
            cursor.close()
            db.close()
            flash("A product is unavailable or has insufficient stock.")
            return redirect(url_for("cart"))

        product["quantity"] = quantity
        total += float(product["price"]) * quantity
        cart_items.append(product)

    if not cart_items:
        cursor.close()
        db.close()
        flash("Your cart is empty.")
        return redirect(url_for("cart"))

    if request.method == "POST":
        try:
            cursor.execute(
                "INSERT INTO orders (user_id, total_amount) VALUES (%s, %s)",
                (session["user_id"], total)
            )
            order_id = cursor.lastrowid

            for product in cart_items:
                cursor.execute(
                    """INSERT INTO order_items
                    (order_id, product_id, quantity, price)
                    VALUES (%s, %s, %s, %s)""",
                    (order_id, product["id"], product["quantity"], product["price"])
                )

                cursor.execute(
                    """UPDATE products SET stock = stock - %s
                    WHERE id = %s AND stock >= %s""",
                    (product["quantity"], product["id"], product["quantity"])
                )

                if cursor.rowcount != 1:
                    raise ValueError("Insufficient stock.")

            db.commit()
            session["cart"] = {}
            flash("Order placed successfully!")
            return redirect(url_for("orders"))

        except Exception:
            db.rollback()
            flash("Unable to place order. Please check your cart and try again.")

    cursor.close()
    db.close()

    return render_template("checkout.html", items=cart_items, total=total)


@app.route("/orders")
@login_required
def orders():
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)

    cursor.execute(
        "SELECT * FROM orders WHERE user_id = %s ORDER BY id DESC",
        (session["user_id"],)
    )
    order_list = cursor.fetchall()

    cursor.close()
    db.close()

    return render_template("orders.html", orders=order_list)


@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin():
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)

    if request.method == "POST":
        action = request.form.get("action")

        try:
            if action == "add":
                name = request.form["name"].strip()
                description = request.form["description"]
                price = float(request.form["price"])
                stock = int(request.form["stock"])
                category = request.form["category"]
                image = request.form["image"]

                if not name or price < 0 or stock < 0:
                    raise ValueError("Invalid product details.")

                cursor.execute(
                    """INSERT INTO products
                    (name, description, price, stock, category, image)
                    VALUES (%s, %s, %s, %s, %s, %s)""",
                    (name, description, price, stock, category, image)
                )

            elif action == "delete":
                product_id = int(request.form["product_id"])
                cursor.execute(
                    "DELETE FROM products WHERE id = %s",
                    (product_id,)
                )

            elif action == "status":
                order_id = int(request.form["order_id"])
                status = request.form["status"]

                if status not in (
                    "Pending", "Confirmed", "Shipped",
                    "Delivered", "Cancelled"
                ):
                    raise ValueError("Invalid order status.")

                cursor.execute(
                    "UPDATE orders SET status = %s WHERE id = %s",
                    (status, order_id)
                )

            db.commit()
            flash("Admin action completed.")

        except Exception:
            db.rollback()
            flash("Unable to complete the action.")

        cursor.close()
        db.close()
        return redirect(url_for("admin"))

    cursor.execute("SELECT * FROM products ORDER BY id DESC")
    product_list = cursor.fetchall()

    cursor.execute("""
        SELECT orders.*, users.name AS customer
        FROM orders
        JOIN users ON orders.user_id = users.id
        ORDER BY orders.id DESC
    """)
    order_list = cursor.fetchall()

    cursor.close()
    db.close()

    return render_template(
        "admin.html",
        products=product_list,
        orders=order_list
    )


if __name__ == "__main__":
    app.run(debug=True)
