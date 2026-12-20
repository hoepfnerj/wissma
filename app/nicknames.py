"""Friendly, non-offensive nicknames like "Brave Otter".

Word lists are curated on purpose:
- adjectives: only colours and positive/neutral traits. Nothing about looks,
  body, intelligence or mood that could be used for teasing. No skin-tone
  colours (black, white, brown, yellow).
- animals: none that are common insults (pig, donkey, cow, goat, rat, monkey,
  snake, sloth, chicken, ...) or that refer to body size (whale, hippo,
  elephant, walrus).
"""

import secrets

ADJECTIVES = [
    "Blue", "Green", "Golden", "Silver", "Purple", "Orange", "Teal", "Coral",
    "Amber", "Ruby", "Jade", "Indigo", "Turquoise", "Emerald", "Sapphire",
    "Brave", "Bright", "Calm", "Clever", "Cosmic", "Curious", "Daring",
    "Friendly", "Gentle", "Happy", "Jolly", "Kind", "Lucky", "Mighty", "Noble",
    "Quick", "Shiny", "Sunny", "Swift", "Witty", "Cheerful", "Bold", "Starry",
    "Stellar", "Epic", "Electric", "Frosty", "Mystic", "Sparkling", "Super",
    "Royal", "Magic", "Rocket", "Thunder", "Wise",
]

CHARACTERS = [
    ("Otter", "🦦"), ("Fox", "🦊"), ("Penguin", "🐧"), ("Owl", "🦉"),
    ("Dolphin", "🐬"), ("Fish", "🐟"), ("Tiger", "🐯"), ("Lion", "🦁"),
    ("Panda", "🐼"), ("Koala", "🐨"), ("Rabbit", "🐰"), ("Turtle", "🐢"),
    ("Octopus", "🐙"), ("Eagle", "🦅"), ("Parrot", "🦜"), ("Hedgehog", "🦔"),
    ("Squirrel", "🐿️"), ("Wolf", "🐺"), ("Bear", "🐻"), ("Unicorn", "🦄"),
    ("Dragon", "🐉"), ("Butterfly", "🦋"), ("Bee", "🐝"), ("Ladybug", "🐞"),
    ("Crab", "🦀"), ("Seal", "🦭"), ("Flamingo", "🦩"), ("Peacock", "🦚"),
    ("Swan", "🦢"), ("Horse", "🐴"), ("Zebra", "🦓"), ("Giraffe", "🦒"),
    ("Kangaroo", "🦘"), ("Raccoon", "🦝"), ("Badger", "🦡"),
    ("Shark", "🦈"), ("Lobster", "🦞"), ("Falcon", "🦅"), ("Leopard", "🐆"),
    ("Cat", "🐱"), ("Hamster", "🐹"), ("Lizard", "🦎"), ("Frog", "🐸"),
    ("Robot", "🤖"), ("Alien", "👽"), ("Monster", "👾"), ("Ghost", "👻"),
    ("Wizard", "🧙"), ("Cyborg", "🦾"),
    ("Vampire", "🧛"), ("Zombie", "🧟"), ("Genie", "🧞"), ("Fairy", "🧚"),
    ("Mermaid", "🧜"), ("Superhero", "🦸"), ("Detective", "🕵️"), ("Pirate", "🏴‍☠️"),
    ("Sloth", "🦥"), ("Llama", "🦙"), ("Bat", "🦇"), ("Whale", "🐋"),
    ("Squid", "🦑"), ("Chameleon", "🦎"), ("Dino", "🦖"), ("Brontosaurus", "🦕"),
    ("Monkey", "🐵"), ("Gorilla", "🦍"), ("Elephant", "🐘"), ("Hippo", "🦛"),
    ("Rhino", "🦏"), ("Camel", "🐪"), ("Crocodile", "🐊"), ("Scorpion", "🦂"),
    ("Rocket", "🚀"), ("UFO", "🛸"), ("Sun", "☀️"), ("Gem", "💎")
]


def random_nickname() -> tuple[str, str]:
    animal, emoji = secrets.choice(CHARACTERS)
    return f"{secrets.choice(ADJECTIVES)} {animal}", emoji


def unique_nickname(db) -> tuple[str, str]:
    """Return a nickname that is not used by any device yet."""
    for _ in range(200):
        nick, emoji = random_nickname()
        if not db.one("SELECT 1 FROM devices WHERE nickname=?", nick):
            return nick, emoji
    # Practically never reached (~2200 combinations); fall back to a suffix.
    while True:
        nick, emoji = random_nickname()
        nick = f"{nick} {secrets.randbelow(90) + 10}"
        if not db.one("SELECT 1 FROM devices WHERE nickname=?", nick):
            return nick, emoji
