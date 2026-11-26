# /// script
# dependencies = [
#   "numpy",
# ]
# ///
"""Mapa GZM - wersja bez gry: prawdziwe miasta Metropolii GZM i komunikacja według rozkładu.

Uruchomienie:   python app/mapa.py      (to samo co: python app/main.py --mapa)
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import main  # noqa: E402

if __name__ == "__main__":
    asyncio.run(main.main("viewer"))
