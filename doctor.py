"""Local configuration report. Does not send requests or print tokens."""

from settings import cfg, db, origin


def report():
    print("Cruxhub Connect | OAuth update")
    print("Open", origin)
    for p in cfg.credentials:
        print("\n" + p.upper())
        client_id, _ = cfg.oauth_credentials(p)
        if client_id:
            print("OAuth Client ID" if p == "youtube" else "Meta App ID", client_id)
        if p != "youtube" and (login_config := getattr(cfg, p + "_config")):
            print("Login configuration ID", login_config)
        problems = cfg.issues(p)
        if not problems:
            print("Settings present. Provider access is checked after consent.")
        for problem in problems:
            print(" -", problem)
        if origin.startswith("https://"):
            print("Callback", cfg.callback(p))
    with db() as c:
        print("\nJob counts only")
        for row in c.execute(
            "select platform,status,count(*) from jobs group by platform,status"
        ):
            print(*row)
        if c.execute("select 1 from jobs where status='queued' limit 1").fetchone():
            print("WARNING: queued deliveries resume when the server starts.")


if __name__ == "__main__":
    report()
