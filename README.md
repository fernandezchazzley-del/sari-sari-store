# Design and Development of a Joyo Family Sari-Sari Store Database Management System

A fresh Flask + PostgreSQL application based on the revised Joyo Family Store requirements. This folder is independent of the older project; it does not connect to or modify the old database by default.
## 📄 Project Documentation
Full Research Paper: [Click here to view](https://docs.google.com/document/d/1PL432hTPBe_X_fR_0AzrL9BAyxzszQlk8xmoili8Z6U/edit?usp=drivesdk

## Revised credit-account design

- Every cash and credit sale is saved as a `SALE` with one or more `SALE_ITEM` rows.
- `SALE` has `CustomerID` (optional for cash, required by the app for credit) and `UserID`.
- `SALE` has **no DueDate**.
- `PAYMENT` connects to **CUSTOMER and USER**, not SALE. A customer may have several credit sales and make partial payments against the overall customer balance.
- Customer balance = total credit sales for that customer − all payments for that customer.
- The app prevents a payment greater than the current customer balance.
- Product stock is checked and reduced during sale completion; stock-in/adjustments create inventory transaction records.
- Gross profit is calculated from recorded sale-item price and cost. Operating expenses and net profit are not included.

## Included features

Login, dashboard, category and product catalog, cash/credit sale entry, customer accounts and payments, inventory movements, sales/gross-profit reports, and Admin/Attendant user management. Customers do not log in.

## Install on Windows (VS Code)

### 1. Create a separate PostgreSQL database

In pgAdmin 4, connect to your PostgreSQL server, right-click **Databases → Create → Database**. Name it:

`joyo_store_new`

Do not select or drop your older `joyo_store` database.

### 2. Set up this project folder

Clone the repository and open the folder in VS Code:

```powershell
git clone https://github.com/fernandezchazzley-del/sari-sari-store.git
cd sari-sari-store
code .
```

Then open **Terminal → New Terminal** and run:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Configure PostgreSQL connection

Copy `.env.example` and rename the copy to `.env` in the project root. Open `.env` and replace `CHANGE_ME` with the password for your PostgreSQL `postgres` user. Keep the database name `joyo_store_new`.

Example format (replace the password):

```text
DATABASE_URL=postgresql+psycopg://postgres:YOUR_POSTGRES_PASSWORD@localhost:5432/joyo_store_new
SECRET_KEY=use-a-long-random-secret-string
INITIAL_ADMIN_PASSWORD=ChangeMe123!
```

If your PostgreSQL username is not `postgres`, update that part of the URL too. If the password contains URL-reserved characters, URL-encode them.

Notes:
- Start PostgreSQL and create the database in pgAdmin before running `init-db`.
- The password and database name in `DATABASE_URL` must match your own PostgreSQL setup.
- `.env` is read only when the app starts, so restart the app after editing it.
- Tested with Python 3.13 and psycopg 3.3.9. Package versions are pinned in `requirements.txt`.

### 4. Create tables and initial administrator

With `(venv)` active, run:

```powershell
flask --app app init-db
```

The command creates the tables and, if there is no `admin` account yet, creates:

- Username: `admin`
- Password: the value of `INITIAL_ADMIN_PASSWORD` in `.env`. If it is not set, the password is `ChangeMe123!`.

It will not reset an existing admin password. Change the password after your first login.

### 5. Run the application

For development/testing:

```powershell
python app.py
```

Then open `http://127.0.0.1:5000` in your browser.

For local serving using Waitress, double-click `run_windows.bat` after the virtual environment and database have been configured.

## Install on macOS / Linux

Create the PostgreSQL database first (for example `joyo_store_new`), then run:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` and set your own PostgreSQL password and the exact database name in `DATABASE_URL`. Then run:

```bash
flask --app app init-db
python app.py
```

Open `http://127.0.0.1:5000`. `run_windows.bat` is Windows only.

## Important

- This is a local development project. Keep it on the store computer and do not expose the development server to the public internet.
- Change the initial administrator password after first login and create named family member accounts under **Users**.
- Back up the new database from pgAdmin 4 regularly. This app does not perform automatic cloud backups.
- `schema.sql` is provided as a reference. Prefer `flask --app app init-db` for creating tables in the new empty database.
- The ZIP includes code and setup instructions, not your existing store records or PostgreSQL password.

## Sample data (for demos and the defense)

After `flask --app app init-db`, run:

    flask --app app seed

This fills the database with sample products, customers, sales, payments and inventory movements.
To wipe the store data and seed again, run `flask --app app seed --reset` (the admin account is kept).
Sample attendant logins: `maria` and `jose`, password `Attendant123!`.

## Project Members

| Full Name | Role | GitHub Username | Responsibilities |
|-----------|------|-----------------|------------------|
| Charlyn Caballero | Design Documenter | critique26 | Design documentation and diagrams |
| Justine Melody Belarma | Paper Lead | belarmajustine12 | Research paper and project documentation |
| Angelica Keith Canoy | Database Lead | angelicakeithcanoy123-ux | PostgreSQL schema, 'schema.sql', inventory and balance queries |
| Vincent Elago | Backend Lead | virtualelago08-droid | Flask routes, sale and payment logic, authentication |
| Ashley Fernandez | Frontend Lead | fernandezchazzley-del | Templates, dashboard, sales and customer pages |

## Design decisions

- Attendants may record sales, add products, update inventory, change prices and record
  customer payments, as stated in Table 2 of the paper (Users and Their Access Permissions).
- Section 8.1 describes the Administrator's responsibilities (maintaining product records
  and selling prices). It does not forbid Attendants from doing so. Table 2 defines the
  access permissions, so the system follows Table 2.
- Only the Administrator can delete or reactivate products, manage categories, and manage
  user accounts. These restrictions are enforced on the server with `@admin_required`.
- Sales read the current price from the product record (BR-03) and store the price used in
  `sale_items`, so past sales are not changed when a price is updated.
- Known limitation: the system does not record who last changed a product's price.