import os

import requests

TOKEN = os.environ["HUBSPOT_TOKEN"]


def lists():
    r = requests.get("https://api.hubapi.com/contacts/v1/lists", headers={"Authorization": f"Bearer {TOKEN}"})
    r.raise_for_status()
    return r.json()["lists"]
