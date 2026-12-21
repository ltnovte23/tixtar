import os
from http.client import HTTPConnection

connection = HTTPConnection("localhost", int(os.getenv("PORT", "8000")), timeout=4)
connection.request("GET", "/", headers={"X-Forwarded-Proto": "https"})
response = connection.getresponse()
if response.status != 200 or b"Tixtar" not in response.read():
    raise SystemExit(1)
