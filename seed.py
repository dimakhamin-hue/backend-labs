from main import execute, query

admin = query("SELECT id FROM users WHERE role = 'admin'")
if not admin:
    print("Нет админа: задай ADMIN_USERNAME и ADMIN_PASSWORD в .env")
elif query("SELECT id FROM categories"):
    print("База не пустая, сиды не нужны")
else:
    owner = admin[0]["id"]
    food = execute("INSERT INTO categories (name, monthly_limit, owner_id) VALUES (?, ?, ?)", ("Продукты", 20000, owner))
    taxi = execute("INSERT INTO categories (name, monthly_limit, owner_id) VALUES (?, ?, ?)", ("Транспорт", 5000, owner))
    execute("INSERT INTO expenses (category_id, amount, date, comment) VALUES (?, ?, ?, ?)", (food, 1500, "2026-10-03", "хлеб, молоко"))
    execute("INSERT INTO expenses (category_id, amount, date, comment) VALUES (?, ?, ?, ?)", (taxi, 400, "2026-10-05", "такси"))
    print("Тестовые данные добавлены")