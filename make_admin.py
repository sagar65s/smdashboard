from settings import db

email = input("Existing phone with country code or linked legacy email: ").strip().lower()
with db() as c:
    print(
        "Updated:",
        c.execute("update users set admin=1 where email=?", (email,)).rowcount,
    )
