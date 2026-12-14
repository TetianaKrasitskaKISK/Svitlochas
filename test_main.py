import unittest
import tempfile
from pathlib import Path
from fastapi.testclient import TestClient
import main as m

class Checks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        m.database = Path(tmp.name)/"test.db"
        m.keys = {m.fingerprint(k) for k in ("one","two")}
        m.hits.clear()
        m.limit = 60
        self.c = TestClient(m.app,base_url="http://testserver/light/")
        self.c.headers["X-API-Key"]="one"

    def test_keys(self):
        for headers in ({},{"X-API-Key":"bad"}):
            self.assertEqual(TestClient(m.app).get("/light/cities",headers=headers).status_code,401)
        self.assertEqual(self.c.get("cities").status_code,200)

    def test_limit(self):
        m.limit=1
        self.c.get("cities")
        self.assertEqual(self.c.get("cities").status_code,429)
        self.assertEqual(self.c.get("cities",headers={"X-API-Key":"two"}).status_code,200)
