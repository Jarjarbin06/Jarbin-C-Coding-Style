"""Non-ASCII names, strings and comments: byte columns differ from character columns."""
é = 1; ü = "ü"; naïve = é + 1  # commentaire é
café = {"clé": "valeur", "日本": "語"}
emoji = "🙂"; after = emoji


def größe(länge: int) -> int:
    """Größe."""
    return länge * 2
